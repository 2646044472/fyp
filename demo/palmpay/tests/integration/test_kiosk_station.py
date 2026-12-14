"""Real FPN + C HTTP handlers. Test feed and models, no saved human images."""
from concurrent.futures import ThreadPoolExecutor
import sys
import time
from uuid import uuid4

import httpx
import pytest

from station_fixture import real_stack

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Station uses POSIX locks.")


def enroll_synthetic(stack):
    """Accelerate only the test feed's capture clock after checking the gate."""
    email, prefix = stack.make_customer("Synthetic tablet check")
    path = prefix + "/station/api/"

    def capture(action, body=None, expected=200):
        return stack.post(stack.operator, path + action, body or {}, expected)

    capture("demo/enroll/start")
    holder = stack.holder
    capture("station/enroll-select", expected=400)
    with holder.app.demo.lock:
        state = holder.app.demo.enrollment_session
        state["station_preview_until"] = time.monotonic() - 1
        state["station_window"].started_s = time.monotonic()
    for _ in range(stack.station.CAPTURE_COUNT * 2):
        time.sleep(.27)
        capture("demo/enroll/step")
        review = capture("station/enroll-review")
        if review["eligible_count"] == 10:
            break
    assert review["eligible_count"] == 10 and not review["minimumComplete"]
    capture("station/enroll-select", expected=400)
    with holder.app.demo.lock:
        state["station_window"].absolute_timeout_s = time.monotonic() - state["station_window"].started_s
    assert capture("station/enroll-select")["kept"] == 10
    capture("demo/enroll/commit", {"confirm_hand": "left"})
    assert stack.operator.get(prefix).json()["enrolled"]
    stack.post(stack.wallet, "/api/auth/login", {"email": email, "password": "synthetic-password"})


def test_tablet_real_http_one_receipt_cancel_and_offline(tmp_path, monkeypatch):
    secret = uuid4().hex
    monkeypatch.setenv("PALMPAY_KIOSK_KEY", secret)
    with real_stack(tmp_path, tls=True, intent_ttl=30) as stack, httpx.Client(
            trust_env=False, base_url=stack.origin, verify=stack.verify, timeout=35) as kiosk:
        enroll_synthetic(stack)
        post = stack.post
        post(kiosk, "/api/kiosk/session", {"key": secret})
        assert not kiosk.cookies.get("palm_merchant")
        assert kiosk.get("/api/merchant/orders").status_code == 401
        assert kiosk.get("/api/wallet").status_code == 401
        cart = {"items": [{"product_id": "iced-latte", "quantity": 1}]}

        def order():
            response = post(kiosk, "/api/kiosk/orders", cart)
            assert response["status"] == "awaiting_authorization" and response["amount"] == 2500
            assert not {"identity", "user_id", "hand", "score", "balance", "email"} & response.keys()
            return "/api/kiosk/payments/" + response["id"]

        path = order()
        receipt = post(kiosk, path + "/authorize")
        assert receipt["status"] == "paid" and receipt["reference"]
        assert post(kiosk, path + "/authorize") == receipt == kiosk.get(path).json()
        wallet = stack.wallet
        assert wallet.get("/api/wallet").json()["balance"] == 47500
        assert wallet.get("/api/wallet/activity").json()[0]["payment"]["reference"] == receipt["reference"]
        assert stack.holder.app.camera is None

        stack.scene.marker = 20
        path = order()
        with ThreadPoolExecutor(max_workers=1) as pool:
            attempt = pool.submit(post, kiosk, path + "/authorize")
            for _ in range(100):
                if stack.holder.app.camera is not None:
                    break
                time.sleep(.025)
            assert stack.holder.app.camera is not None
            assert post(kiosk, path + "/cancel")["status"] == "cancelled"
            assert attempt.result()["status"] == "cancelled"
        assert stack.holder.app.camera is None

        stack.stop_station()
        try:
            path = order()
            post(kiosk, path + "/authorize", expected=503)
            assert kiosk.get(path).json()["status"] == "awaiting_authorization"
        finally:
            stack.start_station()
        assert wallet.get("/api/wallet").json()["balance"] == 47500
        assert post(kiosk, path + "/cancel")["status"] == "cancelled"
