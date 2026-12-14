"""Read-only, same-machine customer display. No frame, identity or score leaves here."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import time

RESULT_SECONDS = 5


class CustomerDisplay:
    """All calls are made under the station's camera ownership lock."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.outcome = None
        self.until = 0.

    def observe(self, decision):
        # A low score or tie can recover on the next exposure. Never announce a
        # failure while the camera is still trying to acquire another frame.
        self.outcome = {"MATCH": "matched", "BELOW_THRESHOLD": "retry", "TIED": "retry",
                        "EMPTY": "empty"}.get(decision)
        self.until = time.monotonic() + RESULT_SECONDS

    def stop(self):
        if time.monotonic() >= self.until:
            self.reset()

    def state(self, power, *, max_age, capture_state=None):
        current = time.monotonic()
        if power.owner is None:
            if capture_state in {"ready", "partial"}:
                return "review" if capture_state == "ready" else "paused"
            return self.outcome if self.outcome and current < self.until else "idle"
        enrolling = power.owner[0] == "capture"
        if power.feed is None or not enrolling and power.owner[0] != "verify":
            return "capture" if enrolling else "idle"
        if not enrolling and self.outcome in {"matched", "empty"} and current < self.until:
            return self.outcome
        with power.feed.lock:
            frame = power.feed.latest_processed
            if frame is None:
                return "capture" if enrolling else "place"
            if not 0 <= current - frame.captured.captured_monotonic <= max_age:
                return "waiting"
            if frame.enrollment_quad is not None and frame.roi_status.get("enrollment_geometry_valid"):
                return "capture_hold" if enrolling else "hold"
            reason = frame.roi_status.get("roi_reason")
            if reason in {"low_chart_confidence", "invalid_original_geometry"}:
                return "capture_center" if enrolling else "center"
            if reason in {"constant_native_gray", "fpn_crop_unusable"}:
                return "light"
            return "waiting"


def serve(handler, app, *, max_age):
    """Only the Pi browser needs this view. It cannot start or prolong a scan."""
    if (handler.client_address[0] != "127.0.0.1"
            or handler.server.server_address[0] != "127.0.0.1"
            or handler.headers.get("Sec-Fetch-Site") not in {None, "none", "same-origin"}):
        return handler.respond({"message": "Local display only."}, 403)
    if handler.path == "/api/fpn/customer":
        with app.power.lock:
            with app.demo.lock:
                current = app.demo.enrollment_session
                capture_state = (current.get("station_state") if current
                                 and time.monotonic() - current["last_activity"] < 600 else None)
            state = app.customer.state(app.power, max_age=max_age, capture_state=capture_state)
        payload = json.dumps({"state": state}).encode("ascii")
        mime = "application/json"
        policy = "default-src 'none'; frame-ancestors 'none'"
    elif handler.path == "/customer":
        payload = Path(__file__).with_name("customer_display.html").read_bytes().replace(b"\r\n", b"\n")
        script = payload.split(b"<script>", 1)[1].split(b"</script>", 1)[0]
        digest = base64.b64encode(hashlib.sha256(script).digest()).decode("ascii")
        mime = "text/html; charset=utf-8"
        policy = (f"default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; "
                  "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
    else:
        return handler.respond({"message": "Unknown display route."}, 404)
    handler.send_response(200)
    handler.send_header("Content-Type", mime)
    handler.send_header("Content-Length", str(len(payload)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("X-Frame-Options", "DENY")
    handler.send_header("Referrer-Policy", "no-referrer")
    handler.send_header("Cross-Origin-Resource-Policy", "same-origin")
    handler.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    handler.send_header("Content-Security-Policy", policy)
    handler.end_headers()
    try:
        handler.wfile.write(payload)
    except (BrokenPipeError, ConnectionResetError):
        pass
