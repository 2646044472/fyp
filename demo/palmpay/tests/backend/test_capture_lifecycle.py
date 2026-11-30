import time

import pytest

from backend import main
from backend.authorization.station import StationProvider, StationUnavailable
from backend.models import PalmEnrollment
from test_payments import setup


def prepare_capture(operator, monkeypatch):
    station = StationProvider('http://127.0.0.1:8080', 0.80)
    monkeypatch.setattr(main, 'provider', station)
    monkeypatch.setattr(station, 'enrolled', lambda identity: False)
    monkeypatch.setattr(station, 'health', lambda: {'backend':'fpn-c-e10-frozen', 'mode':'scores_only'})
    monkeypatch.setattr(station, 'request', lambda path, payload=None, **kwargs: {'status':'LOST'})
    response = operator.post('/api/merchant/enrollments', json={
        'email':'lena@example.test', 'password':'testing-password', 'hand':'left', 'capture_consent':True})
    assert response.status_code == 200
    return station, response.json()['id']


def test_expired_capture_is_explicit_and_does_not_render_as_live(setup, monkeypatch):
    operator, _, sessions = setup
    station, uid = prepare_capture(operator, monkeypatch)
    with sessions.begin() as db:
        db.get(PalmEnrollment, uid).expires_at = int(time.time()) - 1
    response = operator.get('/api/merchant/enrollments/' + uid)
    assert response.json() == {'enrolled':False, 'state':'expired'}
    station.client.close()


def test_counter_cancel_releases_bound_station_session_and_is_idempotent(setup, monkeypatch):
    operator, _, sessions = setup
    station, uid = prepare_capture(operator, monkeypatch)
    with sessions() as db:
        token = db.get(PalmEnrollment, uid).pairing_code
    requests = []
    def request(path, payload=None, **kwargs):
        requests.append((path, payload))
        return {'status':'CANCELLED'}
    monkeypatch.setattr(station, 'request', request)
    route = '/api/merchant/enrollments/' + uid + '/cancel'
    assert operator.post(route).json() == {'enrolled':False, 'state':'cancelled'}
    assert requests == [('/api/demo/enroll/cancel', {'token':token})]
    assert operator.post(route).json() == {'enrolled':False, 'state':'cancelled'}
    assert len(requests) == 1
    with sessions() as db:
        assert db.get(PalmEnrollment, uid).pending_identity is None
    station.client.close()


def test_failed_station_cancel_retains_bound_session_for_retry(setup, monkeypatch):
    operator, _, sessions = setup
    station, uid = prepare_capture(operator, monkeypatch)
    def unavailable(*args, **kwargs):
        raise StationUnavailable('Unavailable')
    monkeypatch.setattr(station, 'request', unavailable)
    assert operator.post('/api/merchant/enrollments/' + uid + '/cancel').status_code == 503
    with sessions() as db:
        palm = db.get(PalmEnrollment, uid)
        assert palm.pending_identity and palm.pairing_code
    station.client.close()


def test_saved_template_is_recovered_even_after_pending_deadline(setup, monkeypatch):
    operator, _, sessions = setup
    station, uid = prepare_capture(operator, monkeypatch)
    with sessions.begin() as db:
        palm = db.get(PalmEnrollment, uid)
        identity = palm.pending_identity
        palm.expires_at = int(time.time()) - 1
    monkeypatch.setattr(station, 'enrolled', lambda wanted: wanted == identity)
    response = operator.get('/api/merchant/enrollments/' + uid)
    assert response.json() == {'enrolled':True, 'state':'enrolled'}
    assert operator.post('/api/merchant/enrollments/' + uid + '/cancel').json() == {'enrolled':True, 'state':'enrolled'}
    with sessions() as db:
        assert db.get(PalmEnrollment, uid).identity == identity
    station.client.close()


def test_station_terminal_capture_state_is_exposed_to_counter(setup, monkeypatch):
    operator, _, _ = setup
    station, uid = prepare_capture(operator, monkeypatch)
    monkeypatch.setattr(station, 'request', lambda *args, **kwargs: {'status':'EXPIRED'})
    assert operator.get('/api/merchant/enrollments/' + uid).json() == {'enrolled':False, 'state':'expired'}
    station.client.close()


def test_reprepare_expired_capture_cancels_old_station_token_before_replacing(setup, monkeypatch):
    operator, _, sessions = setup
    station, uid = prepare_capture(operator, monkeypatch)
    with sessions.begin() as db:
        palm = db.get(PalmEnrollment, uid)
        old_token = palm.pairing_code
        palm.expires_at = int(time.time()) - 1
    requests = []
    def request(path, payload=None, **kwargs):
        requests.append((path,payload))
        return {'status':'CANCELLED'}
    monkeypatch.setattr(station, 'request', request)
    response = operator.post('/api/merchant/enrollments', json={
        'email':'lena@example.test','password':'testing-password','hand':'left','capture_consent':True})
    assert response.status_code == 200
    assert requests == [('/api/demo/enroll/cancel', {'token':old_token})]
    with sessions() as db:
        assert db.get(PalmEnrollment, uid).pairing_code != old_token
    station.client.close()


def test_concurrent_saved_status_checks_reconcile_once_without_false_conflict(setup, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    operator, _, _ = setup
    station, uid = prepare_capture(operator, monkeypatch)
    barrier = threading.Barrier(2)
    def saved(identity):
        barrier.wait(timeout=5)
        return True
    monkeypatch.setattr(station, 'enrolled', saved)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _:operator.get('/api/merchant/enrollments/'+uid), range(2)))
    assert [r.status_code for r in responses] == [200,200]
    assert all(r.json() == {'enrolled':True,'state':'enrolled'} for r in responses)
    station.client.close()


def test_consent_withdrawal_stops_pending_capture_before_unlinking(setup, monkeypatch):
    operator, customer, sessions = setup
    station, uid = prepare_capture(operator, monkeypatch)
    requests = []
    monkeypatch.setattr(station, 'request', lambda path,payload=None,**kwargs: requests.append(path) or {'status':'CANCELLED'})
    response = customer.patch('/api/wallet/preferences',json={'locale':'en','consent':False})
    assert response.status_code == 200
    assert requests == ['/api/demo/enroll/cancel']
    with sessions() as db:
        assert db.get(PalmEnrollment, uid) is None
        assert not db.get(main.User, uid).consent
    station.client.close()


def test_failed_capture_stop_keeps_consent_withdrawal_unconfirmed_and_recoverable(setup, monkeypatch):
    operator, customer, sessions = setup
    station, uid = prepare_capture(operator, monkeypatch)
    def unavailable(*args, **kwargs):
        raise StationUnavailable('Unavailable')
    monkeypatch.setattr(station, 'request', unavailable)
    response = customer.patch('/api/wallet/preferences',json={'locale':'en','consent':False})
    assert response.status_code == 503
    with sessions() as db:
        assert db.get(PalmEnrollment,uid).pending_identity
        assert db.get(main.User,uid).consent
    station.client.close()


def test_embedded_cancel_preserves_native_station_terminal_status(setup, monkeypatch):
    operator, _, _ = setup
    station, uid = prepare_capture(operator, monkeypatch)
    monkeypatch.setattr(station, 'request', lambda *args,**kwargs: {'status':'CANCELLED'})
    response = operator.post('/api/merchant/enrollments/'+uid+'/station/api/demo/enroll/cancel',json={})
    assert response.status_code == 200
    assert response.json()['status'] == 'CANCELLED'
    assert response.json()['state'] == 'cancelled'
    station.client.close()
