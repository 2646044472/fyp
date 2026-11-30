# Integrate the palm capture station

Palm Merchant owns customer registration, enrollment preparation, and checkout. The existing FPN + C E10 station owns the camera, capture quality checks, photo selection, native templates, and fresh-frame recognition. PalmPay stores an opaque identity reference and settles simulated MOP payments. The phone displays the resulting ledger and receipt.

## Start the two services

Prepare and start the existing Pi station using the [station instructions](../../../code/rasp/fpn-c-e10-station.md). Keep it bound to the Pi's loopback interface. On the PC, run these commands in separate terminals from `demo/palmpay/`.

```powershell
./scripts/start-fpn.ps1 -TunnelOnly
./scripts/start-fpn.ps1
```

The first process establishes the SSH connection. The second prompts for the operator key, selects FPN authorization, applies migrations, builds the UI, and serves the counter. The launcher uses the station URL `http://127.0.0.1:8080`. Its default 0.80 threshold is an experimental setting, not a calibrated acceptance threshold.

Open `http://localhost:8000/merchant`. Check station connectivity in Settings before capture. Station standby means that the service responds while its camera is closed. A health response does not prove that a suitable fresh palm frame is available.

Use a trusted LAN for the phone. A separate trusted HTTPS proxy requires `PALMPAY_PUBLIC_ORIGIN` set to its exact origin and `PALMPAY_SECURE_COOKIES=1`. No launcher starts a public tunnel.

## Register a palm at the counter

1. Sign in as the operator. Open **Enroll customer**.
2. Create a customer wallet or authenticate an existing customer. Select the hand and review capture consent.
3. The backend assigns an opaque identity and a capture-session token. The embedded station receives the assigned identity and hand. Browser-supplied replacements cannot redirect enrollment to another customer.
4. Select **Start capture**. The station previews for five seconds, then requires at least 60 seconds of active capture. Paused time does not satisfy the capture gate.
5. Select 10 suitable groups and review the original image, color ROI, and model ROI from the same exposure. Refill missing candidates if needed.
6. Confirm the selected hand and save. The station stores the capture records and native template. PalmPay checks that the assigned identity has a valid template and automatically links it to the wallet.
7. Wait for **Palm registered** before checkout. The customer signs into Wallet on the phone. No pairing code is needed.

The station retains captures and templates. Authenticated preview and review images pass through the scoped enrollment proxy to the operator browser. The proxy excludes the station's general library-management routes.

## Pay using the saved palm

1. Add products at checkout and select **Pay with palm**.
2. Select **Start palm verification** and present the registered hand.
3. PalmPay opens a token-owned station camera session and waits for a fresh valid frame. A unique threshold-qualified match returns the assigned identity and hand.
4. PalmPay rechecks the payment's amount, expiry, order state, consent, and registered hand before committing one receipt and one debit/credit pair.
5. Compare the receipt reference and balance on the PC and phone. Retrying the settled payment returns its original receipt.

Verification can wait up to 20 seconds for fresh frames and repositioning. Cancellation prevents settlement. Camera ownership is released when verification finishes, fails, or is cancelled.

## Recover the capture session

The outer counter reports `pending`, `enrolled`, `expired`, or `cancelled`. It does not treat an expired iframe as a working capture session.

- Refreshing the counter restores its saved preparation and checks the backend state.
- If station saving succeeded but the reply was lost, polling finds the saved template and completes wallet binding. Concurrent confirmations must return the same enrolled state.
- **Back to customers** first requests cancellation with the server-assigned token. The backend confirms that the station stopped before clearing the preparation. If the connection fails, the counter retains the recovery context and offers retry.
- If a saved template is discovered during cancellation, the counter shows enrollment success. Cancellation does not erase that template.
- Expired or cancelled preparations offer a fresh authenticated start. A station restart or outage requires a state check, not a fabricated enrollment success.

## Run the actual HTTP integration check locally

Use Linux or WSL with Python 3.12. The station uses POSIX locks and private runtime-directory permissions, so the suite deliberately skips native Windows.

```sh
python3.12 -m venv .venv-integration
. .venv-integration/bin/activate
python -m pip install -r requirements-integration.txt
python -m pytest tests/integration -q
```

The test runs the actual station HTTP handlers with managed camera ownership and a real PalmPay HTTP process using FPN authorization. Generated pixels replace the physical camera and test functions replace the models. It does not use the mock authorization provider or replace the station transport with fabricated responses.

The suite checks the pre-capture duration gate, preview, selection, hand confirmation, saved-template binding, fresh-frame authorization, receipt matching, duplicate payment, and capture recovery. Test time is advanced only after proving that selection is blocked before the required capture duration. No real palm images or model weights are read.

A passing local integration check establishes the protocol and software lifecycle. Pi camera operation, trained-model accuracy, threshold calibration, physical phone access, and device reboot recovery remain separate on-device acceptance gates.

## Replay the actual embedded page in a browser

After installing the integration environment, install the frontend's locked dependencies, build it, and install the Playwright Chromium browser. On Linux, run the combined launcher.

```sh
pnpm install --frozen-lockfile
pnpm build
pnpm exec playwright install --with-deps chromium
bash scripts/verify-station-browser.sh
```

This starts a fresh test-only station and PalmPay service, then drives PC registration, the actual embedded page, camera preview, selection, hand confirmation, saving, automatic binding, FPN-provider payment, matching phone receipt, and refresh recovery. The browser waits through the unchanged five-second preview and 60-second capture gate. It does not replace station HTTP responses or advance capture clocks. The camera frames and recognition models remain explicit test substitutes.

For WSL with a Windows browser, start `tests/integration/serve_station.py --port 8769` in the Linux integration environment. The launcher prints its temporary synthetic operator key. In the Windows project terminal, assign that value to `PALMPAY_SMOKE_OPERATOR_KEY` and run `node tests/integration/station-browser.cjs`. Use `http://127.0.0.1:8769`, matching the fixture's origin. Stop the Linux launcher with Ctrl+C afterward.

Screenshots and the machine-readable result are saved under ignored `test-results/real-station-browser/`. This browser gate and the Linux HTTP regression suite are both included in the station integration CI job. A local pass does not claim that the GitHub job has already run.
