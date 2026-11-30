# Local capture-pipeline verification

Verified on 2026-11-30 against the canonical `demo/palmpay/` application and the repository's actual FPN + C E10 station source.

The accepted scope is one shop or campus counter with simulated MOP funds. The operator selected local integration acceptance because the Pi is not currently available. No real camera, palm samples, trained checkpoint, or public tunnel was used.

## Primary browser result

The actual station HTTP service and actual PalmPay/FPN-provider backend ran together in Linux. Windows Chromium drove the real counter application and its embedded native station page. Only the camera pixels and crop/feature models were test substitutes.

The browser completed these steps without advancing capture clocks:

1. Create the customer at the counter and prepare the server-assigned identity and left hand.
2. Open the actual capture iframe, with the assigned hand displayed as a fixed value.
3. Start capture and wait through the original five-second preview and 60-second active capture gate.
4. Select 10 photo groups and confirm saving in the native page.
5. Observe automatic wallet binding and the outer **Palm registered** state.
6. Sign in on the phone-sized browser, starting with simulated MOP 500.00.
7. Create a MOP 25.00 latte order and authorize through the actual FPN station endpoints.
8. Observe MOP 475.00 and the same receipt reference on the PC and phone.
9. Refresh both screens and retain the receipt.

The final browser check passed after fixing the embedded page's editable-hand mismatch. Its machine-readable result and screenshots are under ignored `test-results/real-station-browser/`. Replay with `bash scripts/verify-station-browser.sh` on Linux after the documented dependency installation. The WSL plus Windows-browser replay is in [the integration guide](fpn-station.md).

## Regression results

| Gate | Result | Command or evidence |
| --- | --- | --- |
| Full backend behavior | 40 passed | `.venv/Scripts/python.exe -m pytest tests/backend -q` |
| Frontend build | Passed | `pnpm build` |
| Payment state machine | 1 passed | `pnpm test` |
| Browser scenarios | 8 passed, no failures or skips | `pnpm exec playwright test --workers=1 --reporter=json` |
| Actual station and backend HTTP | Passed | Linux `python -m pytest tests/integration/test_station_pipeline.py -q` |
| Native station's original HTTP checks | Passed | `code/rasp/verify_fpn_c_e10_station.py` on Linux |
| Restart, online backup, restore | Passed | `.venv/Scripts/python.exe scripts/verify-pilot.py` |
| Compose configuration and CI syntax | Checked locally | Container runtime and remote CI remain separate |

The HTTP integration rejects early selection before test-clock advancement and then verifies assigned identity/hand, preview JPEG, 10 selected groups, incorrect-hand confirmation rejection, a lost save reply, automatic binding, persisted templates after station restart, fresh-frame authorization, duplicate settlement, no-match without debit, cancellation releasing the camera, station outage/retry, and consent withdrawal releasing capture.

Browser regressions cover activity and funding history, offline recovery, product save failure and retry, language controls, responsive layouts, failed enrollment polling, logout and expired-session privacy, cancellation failure followed by late-save recovery, and navigating away from capture without losing its resume path or enabling conflicting camera verification.

The recovery drill verifies the same balance, enrollment, login sessions, and receipt after process restart and after starting a restored database. Browser artifacts are isolated so their cleanup cannot erase recovery receipts.

## Review findings resolved

- Expired/cancelled preparations now have explicit states instead of silently reloading a broken iframe.
- Leaving capture requests cancellation before clearing the server token. Failure retains recovery context.
- Concurrent commit and polling use one idempotent binding operation.
- Sidebar navigation keeps a resume notice and blocks conflicting FPN payment.
- Consent withdrawal stops pending capture before deleting its recovery link.
- The native iframe receives its expected uppercase cancellation status.
- The selected hand remains fixed in the embedded UI even when native control updates run.
- Logout and 401 responses clear the appropriate authenticated cache.

Independent reviewers checked the scoped backend, operations, and capture findings. The final capture review independently ran the 10 lifecycle regressions. Reviewers used the configured inherited model; this was independent review, not a cross-model comparison.

## Remaining on-device gates

This result verifies software integration using generated frames and test models. It does not establish physical Pi camera behavior, trained-model recognition accuracy, threshold calibration, physical-phone connectivity, or Pi reboot recovery.

The local Docker engine was unavailable. Fresh-container runtime and the backup-first upgrade of a prior root-owned volume are documented but not verified by a container run. GitHub workflow execution is not implied by a local syntax check. No live-money funding provider is configured.

A final evidence regression confirmed that a failed browser replay replaces stale passing output with a current failed result and unique run ID. The complete successful browser run remains recorded separately.

The temporary browser and station services were stopped after verification. The real Pi and Cloudflare were not started.
