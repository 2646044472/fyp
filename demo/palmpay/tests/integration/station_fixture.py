"""Real station and wallet HTTP integration with synthetic pixels and substitute models."""
import io
from contextlib import contextmanager
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

def free_port():
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        return listener.getsockname()[1]


@contextmanager
def real_stack(tmp_path, *, port=None, intent_ttl=5, tls=False, tablet_only=False):
    import cv2
    import numpy as np
    from PIL import Image
    from http.server import ThreadingHTTPServer

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root.parents[1] / 'code/rasp'))
    import fpn_c_e10_station as station
    from palm_app import debug_ui as camera_contract
    import demo_flow

    # station_stack installs request-scoped hooks on DemoFlow. Restore these
    # globals after each test; wrapping an earlier fixture breaks capture #2.
    original_quality = demo_flow.enrollment_quality_issue
    original_flow = {name: getattr(demo_flow.DemoFlow, name) for name in
                     ("enrollment_start", "enrollment_status", "enrollment_step")}

    class Scene:
        marker = 240

    scene = Scene()

    class Feed:
        capture_profile = 'synthetic-integration-only'
        camera_backend = 'generated-pixels'

        def __init__(self, last_frame=0):
            self.running = True
            self.lock = threading.Lock()
            self.frame_condition = threading.Condition(self.lock)
            self._jpeg_lock = threading.Lock()
            self._next_frame_id = last_frame
            self.latest = self.pending_frame = self.latest_processed = None
            self.latest_roi_status = {}
            self.processing_thread = threading.Thread(target=self._processing_loop, daemon=True)
            self.processing_thread.start()
            self.producer = threading.Thread(target=self.stream, daemon=True)
            self.producer.start()

        def stream(self):
            while self.running:
                with self.frame_condition:
                    self._next_frame_id += 1
                    pixels = np.random.default_rng(388 + self._next_frame_id).integers(0,256,(160,192,3),dtype=np.uint8)
                    pixels[0,0,0] = scene.marker
                    frame = camera_contract.CapturedFrame(self._next_frame_id, Image.fromarray(pixels), time.monotonic())
                    self.latest = self.pending_frame = frame
                    self.frame_condition.notify_all()
                time.sleep(.05)

        def _encode_preview(self, image, quad, status):
            buffer = io.BytesIO()
            image.save(buffer, 'JPEG', quality=87)
            return buffer.getvalue()

        def status(self):
            return dict(self.latest_roi_status, camera_ready=self.latest is not None,
                        processing_thread_alive=self.processing_thread.is_alive(), roi_status_fresh=True)

        def _camera_frame_state(self):
            return {'camera_ready':self.latest is not None}

        def capture_ready_processed_frame(self):
            raise AssertionError('Legacy capture must not be used')

        capture_highres = capture_ready_processed_frame

        def close(self):
            with self.frame_condition:
                self.running = False
                self.frame_condition.notify_all()
            self.processing_thread.join(timeout=2)
            self.producer.join(timeout=2)

    def encode(_model, arrays, *, device):
        if getattr(scene, "verify_delay", 0) and holder.app.power.owner and holder.app.power.owner[0] == "verify":
            time.sleep(scene.verify_delay)
        result = np.zeros((len(arrays),512), dtype=np.float32)
        for index, array in enumerate(arrays):
            result[index, 0 if array[0,0] > 128 else 1] = 1
        return result

    model = SimpleNamespace(crop_gray=lambda _m, array, *, device: (
        array[:128,:128,0].copy(), 'valid', np.array(((0,0),(128,0),(128,128),(0,128)),dtype=float)), encode_c=encode)
    base = SimpleNamespace(CameraFeed=Feed, App=object, ProcessedFrame=camera_contract.ProcessedFrame,
        CaptureProcessingFailure=camera_contract.CaptureProcessingFailure,
        _capture_readiness_gate_failure=camera_contract._capture_readiness_gate_failure)
    runtime = tmp_path / 'private-station'
    runtime_identity = 'synthetic-pipeline-integration-assets'

    class Server(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

    with station.open_workspace(runtime, runtime_identity):
        Camera, App = station.station_stack(base, model, object(), object(), runtime, runtime_identity, np, cv2)
        station_port = free_port()
        holder = SimpleNamespace(app=None, server=None, thread=None, drop_commit=False)

        def start_station():
            app = App(create_feed=lambda last:Camera(last))
            original = station.build_handler(app, station.render_enrollment())
            class Handler(original):
                def respond(self, value, status=200):
                    if status == 200 and self.path == '/api/demo/enroll/commit' and holder.drop_commit:
                        holder.drop_commit = False
                        self.close_connection = True
                        self.connection.shutdown(socket.SHUT_RDWR)
                        self.connection.close()
                        return
                    return super().respond(value, status)
            server = Server(('127.0.0.1',station_port), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            holder.app, holder.server, holder.thread = app, server, thread
            thread.start()

        def stop_station():
            holder.server.shutdown()
            holder.server.server_close()
            holder.thread.join(timeout=2)
            holder.app.power.close()

        start_station()
        app_port = port if port is not None else free_port()
        scheme = 'https' if tls else 'http'
        origin = f'{scheme}://127.0.0.1:{app_port}'
        tls_args, verify = [], True
        if tls:
            cert, key = tmp_path / 'test-local.crt', tmp_path / 'test-local.key'
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                            '-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1',
                            '-keyout',str(key),'-out',str(cert)], check=True, capture_output=True)
            tls_args = ['--ssl-certfile',str(cert),'--ssl-keyfile',str(key)]
            verify = ssl.create_default_context(cafile=str(cert))
        database = tmp_path / 'wallet.db'
        operator_key = uuid4().hex
        environment = dict(os.environ, PALMPAY_DATABASE_URL='sqlite:///' + database.as_posix(),
            PALMPAY_OPERATOR_KEY=operator_key, PALMPAY_AUTH_PROVIDER='fpn', PALMPAY_DEMO='0',
            PALMPAY_FPN_URL=f'http://127.0.0.1:{station_port}', PALMPAY_FPN_THRESHOLD='0.8',
            PALMPAY_FUNDS_MODE='simulated', PALMPAY_PUBLIC_ORIGIN=origin, PALMPAY_INTENT_TTL=str(intent_ttl))
        if tls:
            environment['PALMPAY_SECURE_COOKIES'] = '1'
        subprocess.run([sys.executable,'-m','alembic','upgrade','head'],cwd=root,env=environment,check=True,capture_output=True)
        log = (tmp_path/'backend.log').open('w')
        if tablet_only:
            assert tls
            environment.update(PI_LAN_ADDRESS="127.0.0.1", TLS_CERT=str(cert), TLS_KEY=str(key),
                               PALMPAY_TABLET_PORT=str(app_port), PALMPAY_TABLET_PYTHON=sys.executable)
            args = ["sh", "scripts/start-tablet.sh"]
        else:
            args = [sys.executable,'-m','uvicorn','backend.main:app','--host','127.0.0.1',
                    '--port',str(app_port),*tls_args]
        backend = None
        operator = httpx.Client(trust_env=False, base_url=origin,verify=verify,timeout=50)
        wallet = httpx.Client(trust_env=False, base_url=origin,verify=verify,timeout=10)
        direct = httpx.Client(trust_env=False, base_url=f'http://127.0.0.1:{station_port}',timeout=10)

        def post(client,path,data=None,expected=200):
            response = client.post(path,json=data,headers={'Origin':origin,'Idempotency-Key':uuid4().hex})
            assert response.status_code == expected,(path,response.status_code,response.text)
            return response.json()

        def make_customer(label):
            email = uuid4().hex+'@example.test'
            record = post(operator,'/api/merchant/enrollments/customers',{
                'name':label,'email':email,'password':'synthetic-password','consent':True},201)
            prepared = post(operator,'/api/merchant/enrollments',{
                'email':email,'password':'synthetic-password','hand':'left','capture_consent':True})
            assert record['id'] == prepared['id']
            return email,'/api/merchant/enrollments/'+prepared['id']

        def stop_backend():
            nonlocal backend
            if backend is None:
                return
            backend.terminate()
            try:
                backend.wait(timeout=10)
            except subprocess.TimeoutExpired:
                backend.kill()
                backend.wait(timeout=10)
            backend = None

        def start_backend():
            nonlocal backend
            assert backend is None
            backend = subprocess.Popen(args, cwd=root, env=environment, stdout=log, stderr=log)
            path, expected = ('/api/pad/session', 401) if tablet_only else ('/api/ready', 200)
            with httpx.Client(trust_env=False, base_url=origin, verify=verify, timeout=1) as probe:
                for _ in range(100):
                    if backend.poll() is not None:
                        pytest.fail('Backend exited: '+(tmp_path/'backend.log').read_text())
                    try:
                        if probe.get(path).status_code == expected:
                            return backend.pid
                    except httpx.HTTPError:
                        pass
                    time.sleep(.1)
            pytest.fail('Backend did not become ready')

        def restart_backend():
            old = backend.pid
            stop_backend()
            new = start_backend()
            assert old != new, 'Expected a new process'
            return old, new

        try:
            start_backend()
            if not tablet_only:
                post(operator,'/api/merchant/session',{'key':operator_key})
            yield SimpleNamespace(origin=origin, operator_key=operator_key, holder=holder,
                operator=operator, wallet=wallet, direct=direct, post=post, make_customer=make_customer,
                start_station=start_station, stop_station=stop_station, runtime=runtime,
                scene=scene, station=station, database=database, verify=verify,
                restart_backend=restart_backend)
        finally:
            operator.close(); wallet.close(); direct.close()
            stop_backend()
            log.close()
            stop_station()
            demo_flow.enrollment_quality_issue = original_quality
            for name, method in original_flow.items():
                setattr(demo_flow.DemoFlow, name, method)
            sys.path.remove(str(root.parents[1] / 'code/rasp'))
