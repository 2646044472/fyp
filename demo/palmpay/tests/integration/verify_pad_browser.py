"""Build first. This fixture never connects to a real camera, Pi or stored user."""
import base64
import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from uuid import uuid4

from station_fixture import real_stack


def main():
    root = Path(__file__).resolve().parents[2]
    bundle = root / "dist-tablet"
    if not (bundle / "tablet.html").is_file():
        raise SystemExit("Run pnpm build:tablet first.")
    assert not any((bundle / name).exists() for name in ("index.html", "sw.js", "manifest.webmanifest"))
    assert not list((bundle / "assets").glob("Wallet-*.js"))
    assert not list((bundle / "assets").glob("Merchant-*.js"))
    os.environ["PALMPAY_KIOSK_KEY"] = uuid4().hex
    with tempfile.TemporaryDirectory(prefix="palmpay-browser-") as directory:
        temp = Path(directory)
        with real_stack(temp, tls=True, intent_ttl=90, tablet_only=True) as stack:
            for path in ("/wallet", "/merchant", "/openapi.json", "/docs", "/api/merchant/session",
                         "/api/wallet", "/api/station/status", "/sw.js", "/frame.jpg"):
                assert stack.operator.get(path).status_code == 404, path
            for path in ("/pad", "/kiosk"):
                entry = stack.operator.get(path)
                assert entry.status_code == 200 and "registerSW" not in entry.text and "manifest" not in entry.text
                assert entry.headers["X-Frame-Options"] == "DENY"
            # A slower synthetic encoder makes the read-in-progress view
            # observable. It never changes the production clock or scores.
            stack.scene.verify_delay = 1.35
            pem = subprocess.check_output(["openssl", "x509", "-in", str(temp / "test-local.crt"),
                                           "-pubkey", "-noout"])
            der = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pem)
            digest = base64.b64encode(hashlib.sha256(der).digest()).decode("ascii")
            env = {**os.environ, "PALMPAY_TEST_CERT_SHA256": digest,
                   "PALMPAY_TEST_OPERATOR": stack.operator_key}
            subprocess.run(["node", "tests/integration/pad-browser.cjs", stack.origin,
                            str(stack.direct.base_url).rstrip("/")],
                           cwd=root, env=env, check=True, timeout=200)
            assert stack.holder.app.last_probe_frame > 0 and stack.holder.app.camera is None
            with sqlite3.connect(stack.database) as db:
                assert db.execute("SELECT COUNT(*) FROM orders WHERE status='paid'").fetchone() == (1,)
                assert db.execute("SELECT COUNT(*) FROM ledger_entries WHERE amount<0").fetchone() == (1,)
                assert db.execute("SELECT COUNT(*) FROM palm_enrollments WHERE identity IS NOT NULL").fetchone() == (1,)
            print("One linked enrollment · one paid order · one simulated debit · camera closed")


if __name__ == "__main__":
    main()
