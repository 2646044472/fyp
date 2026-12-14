# PalmPay on a Wi-Fi tablet

The Pi serves both screens, owns the camera, runs FPN + C E10, and keeps the
SQLite ledger and native template store. The tablet needs only a browser on
the same trusted Wi-Fi. After one-time Pi setup, no laptop, customer phone,
tablet camera or APK is needed. All balances and orders are simulated MOP.

| Screen | Who uses it | What it can do |
| --- | --- | --- |
| Pi's trusted HTTPS origin, /pad | Operator | Register a hand, test a match with no charge, open a single visitor's wallet, view sale summaries |
| Same origin, /kiosk | Customer after staff unlock | Pick drinks, confirm a total, read the hand at the Pi and see a demo receipt |
| http://127.0.0.1:8080/customer, on the Pi only | Optional visitor-facing screen | Current camera prompts; no controls, image, name, score, balance, or payment approval |

## Use the counter

1. On **/pad**, unlock with the staff key and choose **Register palm**.
   Open the visitor's existing demo wallet with their credentials, or
   create one. A new wallet receives **MOP 500.00 in simulated funds**;
   creating one does not sign this browser in as that user or consent to
   palm capture. **Wallet** separately opens an authenticated visitor's
   balance, reader status and up to ten recent ledger entries. No manual
   balance edits, bulk customer search, or exports are exposed here.
2. Choose the hand and ask the visitor to confirm live previews and local
   storage. Start the Pi camera. The reader waits about five seconds to
   let the visitor position their hand and collects for at least 60
   active seconds. The eligibility count can reach ten before that window
   ends. Pause/resume if needed. When the reader offers it, tap **Select
   ten photos**. Review the selected frames, remove an unsuitable one
   and resume to refill, or explicitly save the selected hand. **Palm registered** means
   the camera service and ledger both confirmed the same pending capture.
   A previously linked hand is not replaced.
3. Choose **Verify now** and start a fresh scan. It checks a consented,
   linked palm without a charge. This does not confirm a purchase. For
   payment, staff first locks the reader, opens **Customer menu** and
   unlocks **/kiosk** with the separate tablet key. The customer taps
   drinks to add them, checks the total, and presses **Pay with palm**.
   Hold the registered hand at the Pi. The simulated receipt, not the
   local Pi match message, confirms settlement.
4. When reusing that tablet for staff, finish the receipt, select **New
   order**, lock the kiosk and choose **Staff reader**. Sign in again.
   A separately locked browser profile can run each role without logging
   the other off. They can never take the same camera simultaneously.

### Recover an interrupted step

- **Capture:** tap **Reconnect** to regain the same session. A lost save
  response is not proof that saving failed. The server checks the assigned
  Pi template and pending record before retrying. An ambiguous saved-but-
  unlinked template stays local for review; the app never guesses an
  owner or deletes it on a timeout.
- **Wallet:** if a save failed after opening a new wallet, use **Existing
  wallet** on the next attempt. Cancelling photos does not remove the
  wallet or its simulated opening credit. Wallet details automatically
  close after five minutes, explicit close or staff lock. Do not hand a
  visitor an unlocked staff browser.
- **Camera:** leaving the browser asks it to pause capture or cancel a
  standalone scan. A network timeout cannot guarantee immediate shutdown.
  Check the reader before handing it to another person. Review and
  paused states do not present a live preview.
- **Checkout:** refresh in the same browser tab to read from the same
  order. Refresh does not start a scan or authorize a second debit.
  After cancellation or failure, use **Review same basket**, then
  explicitly confirm a fresh order. The receipt's display clears after
  25 seconds. The ledger continues to hold the actual transaction.

### Restarting only the tablet web service

Keep the same trusted URL, TLS certificate, service keys and SQLite path.
Leave the Pi reader running while restarting the tablet web service. If
registration was paused, reopen the same operator session, check the
current capture and resume it; do not create another wallet. If checkout
was open, return to the same browser tab and check the existing order.
If a payment attempt lost its connection, read its status before asking
for another scan. An already-paid order shows the original receipt; it
must never start the reader again.

The loopback integration test restarts the actual tablet web process
during a paused capture, a pending order and after settlement. It
recovers the same capture identifier and receipt and finds one simulated
debit. It does not simulate removing power from the Pi, switching the
hotspot, or replacing its physical camera.

## One-time Pi setup

Keep the [FPN + C E10 station](../../../code/rasp/fpn-c-e10-station.md) on
the Pi, bound to loopback (127.0.0.1:8080 by default). Follow those native
dependency and manifest instructions with the locally approved weights,
camera and private runtime. Do not copy a model or template blindly: the
station validates the manifest and runtime identity. Do not host the old
general station service or its photo archive on the LAN. The tablet
launcher verifies that this station release is responding.

From demo/palmpay, install Python 3.12+ dependencies into a private
environment. Build the tablet frontend in any trusted machine with
Node 22+ and pnpm 12 and deploy the resulting **dist-tablet/** unchanged
next to **backend/**. Alternatively unpack the matching verified static
archive at that location; the Pi does not need Node to serve it.

~~~sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock.txt
pnpm install --frozen-lockfile
pnpm build:tablet
~~~

Set the service environment securely (not in Git, an address, a screenshot,
or a build file):

| Variable | Required setting |
| --- | --- |
| PALMPAY_DATABASE_URL | Absolute SQLite URL to the intended ledger; for Linux absolute paths the prefix is sqlite://// |
| PALMPAY_OPERATOR_KEY, PALMPAY_KIOSK_KEY | Two different random keys, each 24 to 256 characters |
| PALMPAY_FPN_THRESHOLD | The locally validated match threshold; no guessed default |
| PALMPAY_PUBLIC_ORIGIN | Exact private HTTPS authority, including port if not 443, and no app path |
| PI_LAN_ADDRESS | Specific private address of the Pi's trusted Wi-Fi interface; no wildcard binding |
| TLS_CERT, TLS_KEY | Existing trusted server certificate chain and local private key paths |
| PALMPAY_TABLET_PORT | Defaults to 8443; must match the HTTPS authority |
| PALMPAY_FPN_URL | Defaults to http://127.0.0.1:8080. Must remain Pi loopback |

Use a hostname or private address with a matching certificate the tablet
already trusts. Do not click through a certificate warning. The launcher
forces FPN, simulated funds, secure cookies, no proxy headers and one
worker. Configure the Pi firewall so only pilot devices can reach this
port. Never publish the port, forward it or accept a public relay. Use the
Pi's normal service supervisor for restart without a computer.

For a ledger that already exists, [back it up](pilot-recovery.md) first.
Migrate only the intended ledger; the launcher deliberately will not
create or migrate a database on startup. For a new test-only ledger,
create it explicitly with the same migration command after setting
PALMPAY_DATABASE_URL.

~~~sh
.venv/bin/python -m alembic upgrade head
sh scripts/start-tablet.sh --check
sh scripts/start-tablet.sh
~~~

Do not use the original Docker/mock/demo default for this flow. The Pi
runs two processes: its local FPN score/camera service and this dedicated
web backend. A physical pilot still needs a validated camera path and
appropriate consent before real pictures are taken.

### Shared Wi-Fi or a phone hotspot

**Preferred tablet URL: `https://rasp5.local:8443/pad`** (coffee:
`https://rasp5.local:8443/kiosk`). Use it only after verifying the Pi's
actual hostname is `rasp5`, its local mDNS responder (e.g. Avahi) is
running, and the tablet can resolve it on the intended hotspot. Set
`PI_LAN_ADDRESS` to the Pi's actual Wi-Fi IPv4 to bind the listener,
and `PALMPAY_PUBLIC_ORIGIN=https://rasp5.local:8443`. The server
certificate needs a **DNS SAN for `rasp5.local`**, and the tablet
must trust the issuing CA. Use the hotspot reconnect drill below before
relying on this setup offline. No app or public DNS is needed.
Do not skip browser certificate errors.

**Numeric fallback:** if the hotspot allows peer traffic but drops mDNS,
use the Pi's actual IP and the numeric setup below. The app is bound to
one exact HTTPS origin: to switch, update the configured origin and
restart the service; make sure the certificate covers the IP and sign in
again. If the hotspot isolates devices, neither address works.


The Pi and tablet only need to be on the same trusted LAN with
client-to-client connectivity. For this demo, the **phone provides the
Wi-Fi hotspot only**. Join it from the Pi, the tablet and, temporarily,
the computer if you need SSH. The phone is not a registration terminal,
client or part of payment. A Pi-hosted hotspot is an optional alternative,
not this setup.

1. Read the Pi's actual Wi-Fi IPv4 address from its network status (or
   run `ip -4 -br address show` at its console). Use the address assigned
   to the **Pi**, not the phone's gateway address. Do not assume a fixed IP.
   A device with only one Wi-Fi adapter may leave its normal network,
   including Internet or VPN access, when it joins the hotspot.
2. Confirm the tablet and setup computer can reach the Pi on the hotspot.
   If SSH is already enabled, use `ssh YOUR_PI_USER@PI_IP` from the
   computer. Some hotspots isolate clients. If the devices cannot reach
   one another, use a trusted LAN that permits peer traffic rather than
   bypassing HTTPS or opening a public port. The live demo needs neither
   Internet access nor a connected computer once set up.
3. Set PI_LAN_ADDRESS to the Pi's actual IP and PALMPAY_PUBLIC_ORIGIN to
   `https://PI_IP:8443`, with that same address and port. For example **only
   if the Pi was assigned 192.168.50.23**:
   - Staff: https://192.168.50.23:8443/pad
   - Customer: https://192.168.50.23:8443/kiosk

For a numeric URL, the TLS server certificate must contain the **Pi's
exact IP address in an IP Subject Alternative Name (IP SAN)**. A DNS SAN
or common name alone will not match. See
[RFC 9525](https://www.rfc-editor.org/rfc/rfc9525.html). Have the tablet
owner install the issuing private CA's **public certificate** using Android's
CA certificate settings. Never transfer the Pi's TLS key or the CA
private key to the tablet. Verify that the browser trusts the page before
entering credentials; do not click through a warning. If DHCP changes the
Pi address, update the bind address, URL/origin and certificate together,
or use a private LAN with a reservation and a stable certificate.

### Reconnect drill on the authorized phone hotspot

1. Boot the Pi first and leave the FPN reader running on loopback. Turn
   on the authorized phone hotspot and join it from the Pi and tablet.
   On the Pi, run `ip -4 -br address show` and use the actual Wi-Fi IPv4,
   not the phone's gateway. Check that the tablet can reach the Pi.
2. Set `PI_LAN_ADDRESS` to that IPv4. Keep
   `PALMPAY_PUBLIC_ORIGIN=https://rasp5.local:8443` and the certificate
   with the `rasp5.local` DNS SAN. Run `sh scripts/start-tablet.sh --check`
   from `demo/palmpay` with the existing service environment. A pass
   checks the files, ledger and loopback reader; it does not bind the
   address, load TLS, or prove browser trust. Start the tablet web
   service with the existing supervisor. Open both `/pad` and `/kiosk`
   at that HTTPS origin on the tablet. Stop if the browser warns.
3. If an isolated synthetic setup is available, use one already paid
   synthetic test order. Note its receipt reference and leave the
   original kiosk tab open. Do not use a live account or palm.
4. Cycle only the phone hotspot; leave the Pi and reader on. When both
   devices rejoin, recheck the Pi's Wi-Fi IPv4. If it changed, update only
   `PI_LAN_ADDRESS` and any existing IP-based local route. Repeat
   `--check` and restart only the tablet web service. Keep the `.local`
   origin, DNS certificate, keys and ledger. Confirm the same trusted
   `rasp5.local:8443` URL now reaches the Pi's actual Wi-Fi address.
5. Return to the same kiosk tab and refresh the original order, without
   pressing **Pay with palm**. The synthetic receipt should have the
   same reference; the test ledger must show exactly one debit. The
   kiosk clears settled receipts after 25 seconds. If it cleared or no
   synthetic setup was available, mark the receipt check unverified.
   If the test ran, check its original ledger separately; do not create
   or pay another order to recover the first receipt.

This is an on-site Wi-Fi/TLS check. The existing loopback hot-restart
test does not cover a real hotspot cycle.

## What reaches the tablet

Only staff who authenticate and confirm the selected wallet's capture
consent receive a live preview (up to 640 × 400) or selected thumbnail
(up to 224 × 144). The previews use scoped short-lived requests, no-store
responses and disposable object URLs. The Pi does keep the chosen photos,
crops and a native template locally. Use local retention/deletion rules.
A web app cannot prevent someone from taking a screenshot.

No archive, model, SQLite file, raw templates, vectors or scores are
served over Wi-Fi. The operator must verify the individual visitor's
credentials before seeing their balance; the kiosk cannot fetch any
wallet data. The dedicated build has no customer phone app, wallet PWA,
original merchant screen or service worker.

## Local proof and hardware boundary

~~~sh
.venv/bin/python -m pip install -r requirements-integration.txt
pnpm test
pnpm build:tablet
.venv/bin/python -m pytest tests/backend tests/integration -q
pnpm exec playwright install chromium
.venv/bin/python tests/integration/verify_pad_browser.py
~~~

PALMPAY_TEST_CHROMIUM can point at a test Chromium executable. Set
PALMPAY_SYNTHETIC_EVIDENCE to a private scratch directory if synthetic
screenshots are useful. The browser fixture uses the same launcher,
TLS, disposable ledger, original Pi HTTP handler and a generated camera
and substitute encoder. It verifies the actual tablet UI and settlement
without opening a physical reader or private checkpoints. Validate the
physical Pi and tablet's Wi-Fi/TLS and capture quality separately before
using real visitors. This demonstration is not a live payments system.
