import pytest
from fastapi.testclient import TestClient

from backend import main
from test_payments import setup, key


def test_cross_origin_writes_rejected_before_state_changes(setup):
    _, customer, _ = setup
    before = customer.get('/api/wallet').json()['balance']
    for origin in ['https://other.example', 'null', 'http://testserver.evil.example']:
        response = customer.post('/api/wallet/demo-topup', headers={**key(), 'Origin':origin})
        assert response.status_code == 403
        assert response.headers['Cache-Control'] == 'no-store'
    assert customer.get('/api/wallet').json()['balance'] == before
    assert customer.post('/api/wallet/demo-topup', headers={**key(), 'Origin':'http://testserver'}).status_code == 200


def test_fetch_metadata_and_forwarded_host_do_not_bypass_origin_policy(setup):
    _, customer, _ = setup
    assert customer.post('/api/wallet/demo-topup', headers={**key(), 'Sec-Fetch-Site':'cross-site'}).status_code == 403
    assert customer.post('/api/wallet/demo-topup', headers={**key(), 'Origin':'https://spoof.example',
                         'X-Forwarded-Host':'spoof.example'}).status_code == 403
    assert customer.post('/api/wallet/demo-topup', headers={**key(), 'Sec-Fetch-Site':'same-origin'}).status_code == 200


def test_api_success_errors_and_auth_failures_are_not_cached(setup):
    operator, customer, _ = setup
    for response in [customer.get('/api/wallet'), customer.get('/api/wallet/activity'),
                     operator.get('/api/wallet'), customer.get('/api/not-a-route'),
                     customer.post('/api/auth/login', json={'email':'lena@example.test','password':'wrong-pass'})]:
        assert response.headers.get('Cache-Control') == 'no-store'
        assert response.headers.get('X-Content-Type-Options') == 'nosniff'
        assert response.headers.get('Referrer-Policy') == 'same-origin'


def test_login_attempts_are_bounded_and_recover_after_window(setup, monkeypatch):
    from backend.security import LoginLimiter
    _, customer, _ = setup
    clock = [100.0]
    limiter = LoginLimiter(limit=2, window_seconds=60, clock=lambda:clock[0])
    monkeypatch.setattr(main, 'login_limiter', limiter)
    data = {'email':'lena@example.test','password':'wrong-pass'}
    assert customer.post('/api/auth/login', json=data).status_code == 401
    assert customer.post('/api/auth/login', json=data).status_code == 401
    blocked = customer.post('/api/auth/login', json=data)
    assert blocked.status_code == 429 and int(blocked.headers['Retry-After']) > 0
    clock[0] += 61
    data['password'] = 'testing-password'
    assert customer.post('/api/auth/login', json=data).status_code == 200


def test_operator_and_enrollment_credentials_share_rate_limit_policy(setup, monkeypatch):
    from backend.security import LoginLimiter
    operator, _, _ = setup
    monkeypatch.setattr(main, 'login_limiter', LoginLimiter(limit=1, window_seconds=60))
    bad_key = {'key':'incorrect-key'}
    assert operator.post('/api/merchant/session', json=bad_key).status_code == 401
    assert operator.post('/api/merchant/session', json=bad_key).status_code == 429
    data = {'email':'lena@example.test','password':'wrong-pass','hand':'left','capture_consent':True}
    assert operator.post('/api/merchant/enrollments', json=data).status_code == 401
    assert operator.post('/api/merchant/enrollments', json=data).status_code == 429


def test_explicit_public_origin_is_used_for_proxy_access(setup, monkeypatch):
    from backend.settings import PilotSettings
    _, customer, _ = setup
    monkeypatch.setattr(main, 'pilot_settings', PilotSettings(public_origin='https://palm.example'))
    assert customer.post('/api/wallet/demo-topup', headers={**key(), 'Origin':'https://palm.example'}).status_code == 200
    assert customer.post('/api/wallet/demo-topup', headers={**key(), 'Origin':'http://testserver'}).status_code == 403


def test_live_funds_settings_are_rejected(monkeypatch):
    from backend.settings import PilotSettings
    monkeypatch.setenv('PALMPAY_FUNDS_MODE', 'live')
    with pytest.raises(ValueError, match='simulated'):
        PilotSettings.from_env()


def test_websocket_and_wallet_qr_ignore_spoofed_forwarded_host(setup):
    from starlette.websockets import WebSocketDisconnect
    operator, customer, _ = setup
    with pytest.raises(WebSocketDisconnect):
        with customer.websocket_connect('/ws/events?role=wallet', headers={
                'Origin':'https://spoof.example', 'X-Forwarded-Host':'spoof.example'}):
            pass
    response = operator.get('/api/wallet-qr', params={'url':'https://spoof.example/wallet'},
                            headers={'X-Forwarded-Host':'spoof.example'})
    assert response.status_code == 422


def test_public_origin_setting_rejects_credentials_and_paths():
    from backend.settings import PilotSettings
    for value in ['https://example.test/path', 'https://name:secret@example.test', 'ftp://example.test']:
        with pytest.raises(ValueError):
            PilotSettings(public_origin=value)
    assert PilotSettings(public_origin='https://EXAMPLE.test:443/').public_origin == 'https://example.test'
