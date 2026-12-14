#!/bin/sh
# Start only the closed Wi-Fi tablet surface. Configure secrets outside Git.
set -eu
cd "$(dirname "$0")/.."

: "${PALMPAY_DATABASE_URL:?Set the existing absolute SQLite URL}"
: "${PALMPAY_OPERATOR_KEY:?Set the staff key}"
: "${PALMPAY_KIOSK_KEY:?Set a distinct kiosk key}"
: "${PALMPAY_FPN_THRESHOLD:?Set the locally validated reader threshold}"
: "${PALMPAY_PUBLIC_ORIGIN:?Set the exact trusted HTTPS origin}"
: "${PI_LAN_ADDRESS:?Set a specific private Pi address}"
: "${TLS_CERT:?Set the trusted server certificate chain}"
: "${TLS_KEY:?Set the private TLS key}"
export PALMPAY_FPN_URL="${PALMPAY_FPN_URL:-http://127.0.0.1:8080}"
export PALMPAY_AUTH_PROVIDER=fpn PALMPAY_DEMO=0 PALMPAY_FUNDS_MODE=simulated PALMPAY_SECURE_COOKIES=1
export PALMPAY_TABLET_PORT="${PALMPAY_TABLET_PORT:-8443}"
PYTHON="${PALMPAY_TABLET_PYTHON:-.venv/bin/python}"

test -f dist-tablet/tablet.html || { echo 'Run pnpm build:tablet or unpack its verified build.' >&2; exit 1; }
test -d dist-tablet/assets || { echo 'The tablet build is incomplete.' >&2; exit 1; }
test -r "$TLS_CERT" && test -r "$TLS_KEY" || { echo 'Missing Pi TLS certificate or key.' >&2; exit 1; }

"$PYTHON" - <<'PY'
import ipaddress
import os
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import make_url

from backend.authorization.station import StationProvider, StationUnavailable
from backend.security import LAN
from backend.settings import normalize_origin


def fail(message):
    raise SystemExit(message)


try:
    ip = ipaddress.ip_address(os.environ["PI_LAN_ADDRESS"])
    port = int(os.environ["PALMPAY_TABLET_PORT"])
    origin = urlsplit(normalize_origin(os.environ["PALMPAY_PUBLIC_ORIGIN"]))
except ValueError:
    fail("Use a specific private Pi address and a valid HTTPS authority.")

if not any(ip in network for network in LAN) or origin.scheme != "https" or (origin.port or 443) != port:
    fail("Use a private Pi address and the exact HTTPS origin with matching port.")

staff, kiosk = (os.environ[key] for key in ("PALMPAY_OPERATOR_KEY", "PALMPAY_KIOSK_KEY"))
if staff == kiosk or any(not 24 <= len(value.strip()) <= 256 for value in (staff, kiosk)):
    fail("The operator and kiosk keys must be different and 24 to 256 characters.")

db = make_url(os.environ["PALMPAY_DATABASE_URL"])
path = Path(db.database or "")
if db.get_backend_name() != "sqlite" or not path.is_absolute() or not path.is_file():
    fail("Configure the intended existing Pi SQLite ledger. Back it up before any migration.")
try:
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as connection:
        present = {row[0] for row in connection.execute("SELECT version_num FROM alembic_version")}
    heads = set(ScriptDirectory.from_config(Config("alembic.ini")).get_heads())
    if not heads or heads != present:
        fail("The ledger schema is not current. Verify the backup and migration before starting.")
except sqlite3.Error:
    fail("The intended ledger cannot be read. Check its path, permissions and schema.")

try:
    station = StationProvider(os.environ["PALMPAY_FPN_URL"], float(os.environ["PALMPAY_FPN_THRESHOLD"]))
    try:
        state = station.health()
    finally:
        station.client.close()
    if state.get("pad_preview") is not True:
        fail("The Pi station needs this release's scoped preview support.")
except (ValueError, StationUnavailable):
    fail("Start the current FPN + C E10 reader on Pi loopback. Check the validated threshold and service.")
print("Tablet build, current ledger and loopback reader checked.")
PY

[ "${1:-}" != '--check' ] || exit 0
exec "$PYTHON" -m uvicorn backend.tablet:app --host "$PI_LAN_ADDRESS" --port "$PALMPAY_TABLET_PORT" --workers 1 \
  --no-proxy-headers --no-access-log --ssl-certfile "$TLS_CERT" --ssl-keyfile "$TLS_KEY"
