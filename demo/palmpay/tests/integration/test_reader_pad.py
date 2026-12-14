"""Synthetic-only regression checks: tablet session, scoped Pi camera and records."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
import sqlite3
import sys
import time
from uuid import uuid4

import httpx
from PIL import Image
import pytest

from station_fixture import real_stack

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Station uses POSIX locks.")
P = "/api/pad"


def login(stack):
    client = httpx.Client(trust_env=False, base_url=stack.origin, verify=stack.verify, timeout=40)
    stack.post(client, P + "/session", {"key": stack.operator_key})
    return client


def new_wallet():
    return {"email": uuid4().hex + "@example.test", "password": "test-only-123", "name": "Synthetic visitor",
            "action": "create", "accept_simulated": True}


def new_capture():
    return {"hand": "left", "capture_consent": True}


def test_reader_role_preview_handoff_and_no_charge(tmp_path, monkeypatch):
    key = uuid4().hex
    monkeypatch.setenv("PALMPAY_KIOSK_KEY", key)
    with real_stack(tmp_path, tls=True) as stack, closing(login(stack)) as pad, closing(login(stack)) as other:
        post = stack.post
        for route in ("/api/merchant/orders", "/api/wallet", "/api/station/status"):
            assert pad.get(route).status_code == 401
        post(pad, "/api/kiosk/session", {"key": key}, 403)
        assert pad.get(P + "/records", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        post(pad, P + "/capture", new_capture(), 409)
        post(pad, P + "/capture", dict(new_capture(), capture_consent=False), 422)
        post(pad, P + "/capture", dict(new_capture(), token="no"), 422)
        info = new_wallet()
        post(pad, P + "/wallet", dict(info, name=" "), 422)
        post(pad, P + "/wallet", dict(info, accept_simulated=False), 422)
        wallet = post(pad, P + "/wallet", info)["wallet"]
        assert wallet["balance"] == 50000 and wallet["palm"] == "unregistered"
        assert wallet["activity"][0]["label"] == "Opening credit"
        assert info["email"] not in str(wallet) and info["password"] not in str(wallet)
        assert other.get(P + "/wallet").json()["wallet"] is None
        post(other, P + "/wallet", dict(info, action="open", password="incorrect-1234"), 401)
        assert stack.holder.app.camera is None
        with sqlite3.connect(stack.database) as db:
            assert db.execute("SELECT COUNT(*) FROM users WHERE consent=1").fetchone() == (0,)
        item = post(pad, P + "/capture", new_capture())
        assert item["state"] == "collecting" and item["required"] == 10
        capture = P + "/capture/" + item["run"] + "/"
        image = P + "/preview/" + item["run"]
        assert set(item) == {"state", "hand", "run", "selected", "required", "eligible", "preview_ms",
                             "warming", "remaining_ms", "can_select"}
        post(other, P + "/wallet", dict(info, action="open"))
        post(other, P + "/capture", new_capture(), 409)
        assert pad.delete(P + "/wallet", headers={"Origin":stack.origin}).status_code == 409
        post(other, capture + "cancel", expected=409)
        assert other.get(image).status_code == 409
        assert stack.direct.post("/api/station/pad-preview", json={"token": "0"*32}).status_code == 400
        assert pad.get(P + "/capture").json()["run"] == item["run"]
        preview = pad.get(image)
        assert preview.headers["cache-control"] == "no-store"
        assert preview.status_code == 200 and Image.open(BytesIO(preview.content)).width <= 640
        assert pad.get(image + "?frame=-1").status_code == 409
        assert pad.get(P + "/station/api/demo/users").status_code == 404
        post(pad, capture + "select", expected=409)
        assert post(pad, capture + "pause")["state"] == "partial"
        assert pad.get(image).status_code == 409
        assert post(pad, capture + "resume")["state"] == "collecting"
        app = stack.holder.app
        with app.demo.lock:
            state = app.demo.enrollment_session
            state["station_preview_until"] = time.monotonic() - 1
            state["station_window"].started_s = time.monotonic()
        for _ in range(20):
            time.sleep(.28)
            item = post(pad, capture + "step")
            if item["eligible"] == 10:
                break
        assert not item["can_select"] and item["eligible"] == 10
        with app.demo.lock:
            state["station_window"].absolute_timeout_s = time.monotonic() - state["station_window"].started_s
        result = post(pad, capture + "select")
        assert len(result["selected"]) == 10
        assert pad.get(image).status_code == 409
        small = pad.get(image + "?frame=" + str(result["selected"][0]))
        assert Image.open(BytesIO(small.content)).width <= 224
        post(pad, capture + "commit?hand=right", expected=409)
        stack.holder.drop_commit = True
        post(pad, capture + "commit?hand=left", expected=503)
        assert pad.get(P + "/capture").json()["state"] == "enrolled"
        assert pad.get(P + "/wallet").json()["wallet"]["palm"] == "installed"
        assert pad.get(image).status_code == 409
        post(pad, capture + "commit?hand=left", expected=409)
        assert post(pad, P + "/verify") == {"state":"matched"}
        assert stack.direct.get("/api/fpn/customer").json() == {"state": "matched"}
        assert stack.direct.get("/api/fpn/customer", headers={"Sec-Fetch-Site":"cross-site"}).status_code == 403
        records = pad.get(P + "/records").json()
        assert records["installed"] == records["linked"] == 1 and not records["orders"]
        assert info["email"] not in str(records)
        assert app.camera is None
        stack.scene.marker = 20
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(post, pad, P + "/verify")
            for _ in range(100):
                if app.camera is not None:
                    break
                time.sleep(.03)
            assert app.camera is not None
            assert pad.get(P + "/session").json()["verify"]["state"] == "scanning"
            post(pad, P + "/verify/cancel")
            assert pending.result()["state"] == "cancelled"
        assert app.camera is None
        with sqlite3.connect(stack.database) as db:
            assert db.execute("SELECT count(*) FROM payment_intents").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM orders").fetchone() == (0,)
        assert pad.delete(P + "/wallet", headers={"Origin":stack.origin}).status_code == 200
        assert pad.get(P + "/wallet").json()["wallet"] is None
        assert pad.get(P + "/capture").json()["state"] == "idle"
        assert pad.delete(P + "/session", headers={"Origin":stack.origin}).status_code == 200
        assert pad.get(P + "/records").status_code == 401
        post(pad, "/api/kiosk/session", {"key": key})
        assert pad.get(P + "/records").status_code == 403
        post(pad, P + "/session", {"key": stack.operator_key}, 403)


def test_reader_pause_cancel_revoke_and_offline(tmp_path):
    with real_stack(tmp_path, tls=True) as stack, closing(login(stack)) as pad:
        stack.post(pad, P + "/wallet", new_wallet())
        current = stack.post(pad, P + "/capture", new_capture())
        path = P + "/capture/" + current["run"]
        assert stack.post(pad, path + "/cancel")["state"] == "cancelled"
        assert stack.holder.app.camera is None
        stack.post(pad, P + "/wallet", new_wallet())
        newer = stack.post(pad, P + "/capture", new_capture())
        stack.post(pad, path + "/step", expected=409)
        image = P + "/preview/" + newer["run"]
        with sqlite3.connect(stack.database) as db:
            db.execute("UPDATE users SET consent=0")
        assert pad.get(image).status_code == 409
        assert pad.get(P + "/capture").json()["state"] == "expired"
        stack.post(pad, P + "/capture/" + newer["run"] + "/step", expected=409)
        stack.stop_station()
        try:
            assert pad.get(P + "/records").json()["installed"] is None
            assert stack.post(pad, P + "/verify")["state"] == "unavailable"
        finally:
            stack.start_station()
