# Use one tablet as the Pi reader screen

**Closed Wi-Fi pilot, simulated MOP only.** No computer, customer phone or
tablet camera is needed during the demonstration. The Pi serves the web app,
runs both services, and owns the camera, model, templates and SQLite ledger.
The tablet needs a current browser in landscape and a trusted connection to
the Pi. This is a source prototype, not a completed hardware installation.

## At the counter

1. Open **/pad** and unlock using the operator key. The overview shows
   wallet, linked-palm and installed-template counts. A dash means that the
   station could not confirm its inventory. It is not a zero.
2. Choose **Capture**. Create a demo wallet or authenticate an existing one.
   Have the visitor enter the credentials and agree to the displayed storage
   and preview terms. Check the hand. An arbitrary template already on the Pi
   cannot be claimed just by knowing a name. A wallet with a linked palm is
   not automatically overwritten.
3. Select **Start capture**. The Pi camera opens. Allow five seconds to
   position the hand, then at least 60 active seconds to find the clearest
   ten photos. A full eligibility bar does not end that window. Pause or
   resume if needed. Review the selection, remove a poor shot to refill,
   then explicitly save the hand. Only **Palm registered** means the Pi
   template was found and linked.
4. Select **Verify now** and **Start verification**. This is a new scan.
   It reports only the linked, consented match result, never an identity,
   score, or charge. Select **View records** to check the counts and latest
   twelve orders. These are summaries, not database downloads.
5. To hand this same tablet to a customer, choose **Lock reader** first.
   From the locked screen open **Customer menu** and pair **/kiosk** with
   its separate tablet key. Never hand over an unlocked operator screen.
   Order a coffee, check the total and press **Pay with palm**. The Pi must
   verify the hand again. Only the receipt confirms the simulated charge.
   After finishing, choose **New order**, lock the tablet and choose
   **Staff reader** to return. Each role must sign in separately.
6. A second, separate browser profile can run the customer menu concurrently.
   Only one operation can use the Pi camera at a time. An optional local
   Pi display at http://127.0.0.1:8080/customer shows reader prompts only.
   A reader match there is **not** payment approval.

### Interruptions

- On a network error, stop and use **Reconnect**. Do not create a second
  wallet or start another payment. A timeout can mean the Pi already saved
  the template. The server reconciles the matching pending record first.
  A new wallet can already exist even if capture failed; use **Existing
  wallet** next time. Cancelling capture does not delete the wallet.
- Leaving the tab asks the Pi to pause capture or cancel a standalone scan.
  A disconnected browser cannot guarantee immediate shutdown. Check the
  station on return. A reload never initiates a new verification.
- During checkout, refresh the same tab to recover the order. The app
  reuses a request key, never resubmits the scan on a reload, and offers
  the existing basket for review after a cancellation or failure. A fresh
  order requires explicit confirmation. A receipt resets after 25 seconds.
- Operator sign-in lasts up to one hour, customer menu pairing up to twelve
  hours. Expired or changed sign-ins cannot fetch old previews. A previously
  saved-but-unlinked template requires local review. Do not guess its owner
  or delete it on a timeout.

## One-time setup on the Pi

Start the [FPN + C E10 station](../../../code/rasp/fpn-c-e10-station.md)
with the locally approved weights, runtime and camera. Keep port 8080
bound to 127.0.0.1. Run this version of the station: registration rejects
a station that lacks scoped preview support. Do not expose station HTTP
or its original photo archive over Wi-Fi.

Prepare the web environment in demo/palmpay using Python 3.12+, Node 22+
and pnpm 12. The UI can also be built in a separate trusted build environment.
Point PALMPAY_DATABASE_URL to the intended private SQLite ledger; do not
accidentally create a second ledger by changing working directory. Back up
a pre-existing database per [recovery](pilot-recovery.md) before migrations.
Use the assigned threshold without changing it for a demo.

~~~sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock.txt
pnpm install --frozen-lockfile
pnpm build

# Set these variables in a protected service environment first. No secrets
# belong in a URL, build asset, screenshot, browser storage or Git.
: "${PALMPAY_DATABASE_URL:?Set the Pi SQLite URL}"
: "${PALMPAY_OPERATOR_KEY:?Use a unique random key of 24 to 256 characters}"
: "${PALMPAY_KIOSK_KEY:?Use a DIFFERENT random key of 24 to 256 characters}"
: "${PALMPAY_FPN_THRESHOLD:?Use the locally validated threshold}"
: "${PALMPAY_PUBLIC_ORIGIN:?Set the exact trusted HTTPS origin including port 8443}"
: "${PI_LAN_ADDRESS:?Set only the private Wi-Fi interface address}"
: "${TLS_CERT:?Set the trusted server certificate chain file}"
: "${TLS_KEY:?Set the private Pi TLS key file}"
export PALMPAY_DATABASE_URL PALMPAY_OPERATOR_KEY PALMPAY_KIOSK_KEY
export PALMPAY_PUBLIC_ORIGIN PALMPAY_FPN_THRESHOLD
export PALMPAY_AUTH_PROVIDER=fpn PALMPAY_FPN_URL=http://127.0.0.1:8080
export PALMPAY_SECURE_COOKIES=1 PALMPAY_FUNDS_MODE=simulated PALMPAY_DEMO=0
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m uvicorn backend.tablet:app \
  --host "$PI_LAN_ADDRESS" --port 8443 --workers 1 \
  --no-proxy-headers --no-access-log \
  --ssl-certfile "$TLS_CERT" --ssl-keyfile "$TLS_KEY"
~~~

Use a dedicated hostname trusted by the tablet whose certificate matches
the address. Do not bypass TLS warnings. Restrict the firewall to the pilot
devices, do not use a public relay or forward the port, and do not serve the
full development/merchant app on this LAN origin. Use one worker for camera
ownership, request throttling and scan cancellation. Configure the Pi's
normal service supervision if it should start without a computer.

The dedicated entry point serves only the two app pages, build assets,
drink pictures and two authenticated API groups. It does not expose the
wallet or merchant APIs, FastAPI docs, service worker, database file,
general station routes or original-image archive. Existing deployment
methods for the full payment demo are not required by this entry point.

## Privacy and verification boundary

- During an explicitly consented operator session, the tablet receives
  reduced live JPEG previews (at most 640 by 400) and selected thumbnails
  (at most 224 by 144). The app discards object URLs, does not cache these
  responses and does not write them to localStorage or sessionStorage.
  A browser can still be photographed or screenshotted. Use trusted staff
  devices and disable password saving in a shared browser profile.
- Standard counter enrollment **stores photos, crops and a native template
  on the Pi**. Keep that local archive and ledger protected. No model file,
  original photo archive, score list, template, or raw SQLite file is sent
  to the tablet. The customer menu saves only its active basket and opaque
  retry key in the current tab. No production fake-reader fallback exists.
- The local test uses synthetic pixels, a substitute encoder, temporary
  SQLite storage and a local test certificate. It checks browser flow, not
  Pi throughput, biometric quality, matching accuracy or liveness.

~~~sh
.venv/bin/python -m pip install -r requirements-integration.txt
pnpm test
.venv/bin/python -m pytest tests/backend tests/integration -q
pnpm exec playwright install chromium
.venv/bin/python tests/integration/verify_pad_browser.py
~~~

Use PALMPAY_TEST_CHROMIUM to select a test executable if needed. Set
PALMPAY_SYNTHETIC_EVIDENCE to a private scratch directory for optional
screenshots of the synthetic fixture only. Never run the fixture with
participant data. Before a supervised pilot, separately verify real Pi
camera orientation, physical proximity, low light and false rejection,
local retention and deletion, screen lock, disconnect recovery and the
tablet's TLS trust. This is not an identity or real-money payment service.
