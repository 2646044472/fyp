import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

import httpx

root = Path(__file__).resolve().parents[1]
python = Path(sys.executable)
run = root / 'test-results' / 'recovery' / ('release-' + uuid4().hex[:10])
run.mkdir(parents=True)
database = run / 'source.db'
origin = 'http://127.0.0.1:8767'
key = uuid4().hex
env = dict(os.environ, PALMPAY_DATABASE_URL='sqlite:///' + database.as_posix(),
           PALMPAY_DEMO='1', PALMPAY_AUTH_PROVIDER='mock',
           PALMPAY_OPERATOR_KEY=key, PALMPAY_PUBLIC_ORIGIN=origin,
           PALMPAY_FUNDS_MODE='simulated')


def command(*args):
    return subprocess.run([str(python), *args], cwd=root, env=env,
                          text=True, capture_output=True, check=True)


def start(db):
    active_env = dict(env, PALMPAY_DATABASE_URL='sqlite:///' + db.as_posix())
    log = (run / (db.stem + '-server.log')).open('a', encoding='utf-8')
    process = subprocess.Popen([str(python), '-m', 'uvicorn', 'backend.main:app',
                                '--host', '127.0.0.1', '--port', '8767'],
                               cwd=root, env=active_env, stdout=log, stderr=log)
    for _ in range(100):
        if process.poll() is not None:
            log.close()
            raise RuntimeError('Server exited before readiness')
        try:
            if httpx.get(origin + '/api/ready', timeout=.5).status_code == 200:
                return process, log
        except httpx.HTTPError:
            pass
        time.sleep(.1)
    process.terminate()
    process.wait(timeout=10)
    log.close()
    raise RuntimeError('Server did not become ready')


def stop(handle):
    process, log = handle
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)
    log.close()


def post(client, path, body=None, idempotency=None):
    headers = {'Origin': origin}
    if idempotency:
        headers['Idempotency-Key'] = idempotency
    response = client.post('/api' + path, json=body, headers=headers)
    assert response.is_success, (path, response.status_code, response.text)
    assert response.headers.get('cache-control') == 'no-store'
    return response.json()


command('-m', 'alembic', 'upgrade', 'head')
command('-m', 'alembic', 'upgrade', 'head')
operator = httpx.Client(base_url=origin)
wallet = httpx.Client(base_url=origin)
email = uuid4().hex + '@example.test'
handle = start(database)
try:
    capabilities = wallet.get('/api/capabilities').json()
    assert capabilities['funds_mode'] == 'simulated'
    post(operator, '/merchant/session', {'key': key})
    customer = post(operator, '/merchant/enrollments/customers', {
        'name': 'Pilot acceptance', 'email': email,
        'password': 'synthetic-password', 'consent': True})
    post(operator, '/merchant/enrollments', {
        'email': email, 'password': 'synthetic-password', 'hand': 'left',
        'capture_consent': True})
    post(operator, '/merchant/enrollments/' + customer['id'] + '/simulate')
    post(wallet, '/auth/login', {'email': email, 'password': 'synthetic-password'})
    order = post(operator, '/merchant/orders', {
        'items': [{'product_id': 'iced-latte', 'quantity': 1}]}, uuid4().hex)
    intent = post(operator, '/payments', {'order_id': order['id']}, uuid4().hex)
    receipt = post(operator, '/dev/payments/' + intent['id'] + '/simulate', {'email': email})
    duplicate = post(operator, '/dev/payments/' + intent['id'] + '/simulate', {'email': email})
    assert receipt['reference'] == duplicate['reference']
    topup_key = uuid4().hex
    post(wallet, '/wallet/demo-topup', idempotency=topup_key)
    post(wallet, '/wallet/demo-topup', idempotency=topup_key)
    assert wallet.get('/api/wallet').json()['balance'] == 57500
    activity = wallet.get('/api/wallet/activity').json()
    assert sum(entry['amount'] for entry in activity) == 57500
    assert {entry['kind'] for entry in activity} == {'opening_credit', 'purchase', 'demo_topup'}
    denied = wallet.post('/api/wallet/demo-topup', headers={
        'Origin': 'https://untrusted.example', 'Idempotency-Key': uuid4().hex})
    assert denied.status_code == 403
    assert wallet.get('/api/wallet').json()['balance'] == 57500
finally:
    stop(handle)

handle = start(database)
try:
    assert wallet.get('/api/wallet').json()['balance'] == 57500
    assert wallet.get('/api/wallet/activity').json() == activity
    recovered = operator.get('/api/payments/' + intent['id']).json()
    assert recovered['reference'] == receipt['reference']
    assert wallet.get('/api/palm/status').json()['status'] == 'enrolled'
    command('-m', 'scripts.database', 'check', '--database', str(database))
    backup = run / 'backup.db'
    command('-m', 'scripts.database', 'backup', '--database', str(database), '--output', str(backup))
finally:
    stop(handle)

restored = run / 'restored.db'
command('-m', 'scripts.database', 'restore', '--database', str(backup), '--output', str(restored))
command('-m', 'scripts.database', 'check', '--database', str(restored))
handle = start(restored)
try:
    assert wallet.get('/api/wallet').json()['balance'] == 57500
    assert wallet.get('/api/wallet/activity').json() == activity
    assert operator.get('/api/payments/' + intent['id']).json()['reference'] == receipt['reference']
finally:
    stop(handle)
    operator.close()
    wallet.close()

result = {'passed': True, 'balance': 57500, 'activity_count': len(activity),
          'restart_persists_session_and_receipt': True,
          'online_backup_and_restore': True, 'cross_origin_credit_rejected': True}
(run / 'result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
print(json.dumps(result))
print('Evidence: ' + str(run))
