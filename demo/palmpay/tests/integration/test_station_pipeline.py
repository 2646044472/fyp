"""Real HTTP capture-to-wallet acceptance; generated pixels and substitute models only."""
import io
import sys
import time

import pytest

from station_fixture import real_stack

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='The actual station uses POSIX locks; run on Linux or WSL.')


def test_actual_station_capture_binding_payment_and_recovery(tmp_path):
    from PIL import Image
    with real_stack(tmp_path) as stack:
        operator, wallet, direct = stack.operator, stack.wallet, stack.direct
        holder, station, scene = stack.holder, stack.station, stack.scene
        runtime, origin = stack.runtime, stack.origin
        post, make_customer = stack.post, stack.make_customer
        stop_station, start_station = stack.stop_station, stack.start_station
        email,path = make_customer('Synthetic pipeline customer')
        assert operator.get(path).json() == {'enrolled':False,'state':'pending'}
        page = operator.get(path+'/station/')
        assert page.status_code == 200 and path+'/station/api/' in page.text
        assert operator.post(path+'/station/api/library/delete',json={}).status_code == 404
        post(operator,path+'/station/api/demo/enroll/start',{'user_id':'forged','hand':'right','token':'forged'})
        with holder.app.demo.lock:
            capture = holder.app.demo.enrollment_session
            token, identity = capture['token'],capture['user_id']
            assert identity.startswith('pp_') and capture['hand'] == 'left'
            assert capture['station_capture_seconds'] == 60 and capture['station_preview_seconds'] == 5
        for _ in range(40):
            response = operator.get(path+'/station/frame.jpg')
            if response.status_code == 200:
                assert Image.open(io.BytesIO(response.content)).format == 'JPEG'
                break
            time.sleep(.1)
        else:
            pytest.fail('Managed capture never produced preview')
        post(operator,path+'/station/api/demo/enroll/status',{})
        post(operator,path+'/station/api/station/enroll-select',{},400)
        with holder.app.demo.lock:
            capture['station_preview_until'] = time.monotonic()-1
            capture['station_window'].started_s = time.monotonic()
        for _ in range(2*station.CAPTURE_COUNT):
            time.sleep(.27)
            post(operator,path+'/station/api/demo/enroll/step',{})
            review = post(operator,path+'/station/api/station/enroll-review',{})
            if review['eligible_count'] == station.CAPTURE_COUNT:
                break
        assert review['eligible_count'] == 10 and not review['minimumComplete']
        post(operator,path+'/station/api/station/enroll-select',{},400)
        with holder.app.demo.lock:
            capture['station_window'].absolute_timeout_s = time.monotonic()-capture['station_window'].started_s
        selection = post(operator,path+'/station/api/station/enroll-select',{})
        assert selection['kept'] == 10
        assert not list((runtime/'templates').glob('*'))
        wrong = direct.post('/api/demo/enroll/commit',json={'token':token,'confirm_hand':'right'})
        assert wrong.status_code == 400
        assert not list((runtime/'templates').glob('*'))
        holder.drop_commit = True
        post(operator,path+'/station/api/demo/enroll/commit',{'confirm_hand':'right'},503)
        assert operator.get(path).json() == {'enrolled':True,'state':'enrolled'}
        assert operator.post(path+'/cancel').json() == {'enrolled':True,'state':'enrolled'}
        assert holder.app.camera is None
        post(wallet,'/api/auth/login',{'email':email,'password':'synthetic-password'})
        assert wallet.get('/api/palm/status').json()['status'] == 'enrolled'
        stop_station()
        start_station()
        assert direct.get('/api/demo/users').json()['users'][0]['user_id'] == identity
        order = post(operator,'/api/merchant/orders',{'items':[{'product_id':'iced-latte','quantity':1}]})
        intent = post(operator,'/api/payments',{'order_id':order['id']})
        receipt = post(operator,'/api/station/payments/'+intent['id']+'/authorize',{})
        assert receipt['status'] == 'paid' and receipt['reference']
        retry = post(operator,'/api/station/payments/'+intent['id']+'/authorize',{})
        assert retry['reference'] == receipt['reference']
        assert wallet.get('/api/wallet').json()['balance'] == 47500
        activity = wallet.get('/api/wallet/activity').json()
        assert activity[0]['payment']['reference'] == receipt['reference']
        assert holder.app.camera is None

        scene.marker = 20
        unmatched_order = post(operator,'/api/merchant/orders',{'items':[{'product_id':'americano','quantity':1}]})
        unmatched_intent = post(operator,'/api/payments',{'order_id':unmatched_order['id']})
        rejected = post(operator,'/api/station/payments/'+unmatched_intent['id']+'/authorize',{})
        assert rejected['status'] in {'expired','failed'} and rejected['reference'] is None
        assert wallet.get('/api/wallet').json()['balance'] == 47500
        assert holder.app.camera is None
        scene.marker = 240

        _,pending_path = make_customer('Synthetic cancelled capture')
        post(operator,pending_path+'/station/api/demo/enroll/start',{})
        assert holder.app.camera is not None
        terminal = post(operator,pending_path+'/station/api/demo/enroll/cancel',{})
        assert terminal['status'] == 'CANCELLED'
        assert holder.app.camera is None
        assert operator.get(pending_path).json() == {'enrolled':False,'state':'cancelled'}
        post(operator,pending_path+'/cancel',{})

        _,offline_path = make_customer('Synthetic disconnected capture')
        post(operator,offline_path+'/station/api/demo/enroll/start',{})
        stop_station()
        assert operator.get(offline_path).status_code == 503
        post(operator,offline_path+'/cancel',{},503)
        start_station()
        assert operator.get(offline_path).json() == {'enrolled':False,'state':'pending'}
        post(operator,offline_path+'/cancel',{})
        assert operator.get(offline_path).json()['state'] == 'cancelled'

        consent_email,consent_path = make_customer('Synthetic consent withdrawal')
        post(operator,consent_path+'/station/api/demo/enroll/start',{})
        post(wallet,'/api/auth/login',{'email':consent_email,'password':'synthetic-password'})
        assert holder.app.camera is not None
        withdrawn = wallet.patch('/api/wallet/preferences',json={'locale':'en','consent':False},headers={'Origin':origin})
        assert withdrawn.status_code == 200
        assert holder.app.camera is None
        assert wallet.get('/api/wallet').json()['consent'] is False
