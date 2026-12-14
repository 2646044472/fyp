"""Restart only the disposable tablet web process. The synthetic Pi stays on."""
from contextlib import closing
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

import pytest

from station_fixture import real_stack
from test_reader_pad import login, new_wallet, new_capture, pytestmark as station_only

table_build = Path(__file__).resolve().parents[2] / "dist-tablet" / "tablet.html"
pytestmark = [station_only, pytest.mark.skipif(not table_build.is_file(), reason="Build the local tablet bundle first.")]


def test_capture_pending_order_and_paid_receipt_survive_restart(tmp_path, monkeypatch):
    key = uuid4().hex
    monkeypatch.setenv("PALMPAY_KIOSK_KEY", key)
    with real_stack(tmp_path, tls=True, tablet_only=True, intent_ttl=120) as stack, closing(login(stack)) as pad:
        post = stack.post
        assert post(pad, "/api/pad/wallet", new_wallet())["wallet"]["balance"] == 50000
        current = post(pad, "/api/pad/capture", new_capture())
        capture = "/api/pad/capture/" + current["run"]
        post(pad, capture + "/select", expected=409)
        assert post(pad, capture + "/pause")["state"] == "partial"
        print("Tablet web process restarted during paused capture:", stack.restart_backend())
        assert pad.get("/api/pad/capture").json()["run"] == current["run"]
        assert post(pad, capture + "/resume")["state"] == "collecting"
        with stack.holder.app.demo.lock:
            state = stack.holder.app.demo.enrollment_session
            state["station_preview_until"] = time.monotonic() - 1
            state["station_window"].started_s = time.monotonic()
        for _ in range(24):
            time.sleep(.28)
            progress = post(pad, capture + "/step")
            if progress["eligible"] == 10:
                break
        assert progress["eligible"] == 10 and not progress["can_select"]
        with stack.holder.app.demo.lock:
            window = state["station_window"]
            window.absolute_timeout_s = time.monotonic() - window.started_s
        assert post(pad, capture + "/select")["state"] == "ready"
        assert post(pad, capture + "/commit?hand=left")["state"] == "enrolled"
        kiosk = stack.wallet
        post(kiosk, "/api/kiosk/session", {"key": key})
        order_key = uuid4().hex
        cart = {"items": [{"product_id": "iced-latte", "quantity": 1}]}

        def order():
            response = kiosk.post("/api/kiosk/orders", json=cart,
                                  headers={"Origin": stack.origin, "Idempotency-Key": order_key})
            assert response.status_code == 200
            return response.json()

        pending = order()
        path = "/api/kiosk/payments/" + pending["id"]
        print("Tablet web process restarted with uncharged order:", stack.restart_backend())
        assert order() == kiosk.get(path).json() == pending
        assert stack.holder.app.camera is None
        receipt = post(kiosk, path + "/authorize")
        assert receipt["status"] == "paid"
        last_probe = stack.holder.app.last_probe_frame

        print("Tablet web process restarted after paid receipt:", stack.restart_backend())
        assert order() == kiosk.get(path).json() == receipt == post(kiosk, path + "/authorize")
        assert stack.holder.app.last_probe_frame == last_probe
        assert stack.holder.app.camera is None
        wallet = pad.get("/api/pad/wallet").json()["wallet"]
        assert wallet["balance"] == 47500 and wallet["palm"] == "installed"
        with closing(sqlite3.connect(stack.database)) as db:
            assert db.execute("SELECT count(*) FROM orders").fetchone() == (1,)
            assert db.execute("SELECT count(*) FROM ledger_entries WHERE amount < 0").fetchone() == (1,)
        print("Same capture, same order and receipt, exactly one simulated debit.")
