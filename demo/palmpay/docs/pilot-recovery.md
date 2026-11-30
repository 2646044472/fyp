# Check and recover the pilot database

Run these commands from `demo/palmpay/` using its Python environment. Database files and snapshots contain account and wallet data. Keep them on authorized local storage, outside Git. The tools print aggregate counts, not customer or palm identifiers.

## Check the current ledger

```powershell
./.venv/Scripts/python.exe -m scripts.database check --database ./palmpay.db
```

A successful check exits with code 0 and reports `status` as `ok`. It checks SQLite integrity, foreign keys, wallet balances against ledger sums, paired purchase debits and credits, and negative balances. A nonzero result requires investigation. Do not edit balances to conceal a mismatch.

## Save a consistent snapshot

```powershell
./.venv/Scripts/python.exe -m scripts.database backup --database ./palmpay.db --output ./backups/pilot-YYYYMMDD.db
```

Use a new filename for each snapshot. The command uses SQLite's online backup API and verifies the resulting ledger. It refuses to replace an existing destination. A successful snapshot includes committed data represented by WAL transactions. Do not substitute a file copy of a live database.

## Restore into a new database

1. Stop the application before switching its database.
2. Restore the snapshot to a new file.

```powershell
./.venv/Scripts/python.exe -m scripts.database restore --database ./backups/pilot-YYYYMMDD.db --output ./restored-pilot.db
./.venv/Scripts/python.exe -m scripts.database check --database ./restored-pilot.db
```

3. Point the next application process at the restored file.

```powershell
$dbPath = (Resolve-Path ./restored-pilot.db).Path.Replace('\', '/')
$env:PALMPAY_DATABASE_URL = 'sqlite:///' + $dbPath
./scripts/start-mock.ps1
```

4. Confirm that the expected customer balance, enrollment, and receipt survive a refresh.
5. Keep the previous database until the restored copy passes the operator's checks.

Restore never overwrites the original database. Never run two application copies against an unintended shared file. A snapshot is useful only when its restore has been tested.

## Diagnose service readiness

`GET /api/health` checks that the HTTP service responds. `GET /api/ready` checks the operator configuration and current migrated database. Neither route opens the Pi camera. A `503` readiness response requires attention before using the counter.

The application supports simulated funds only. `GET /api/capabilities` reports the funds and recognition modes separately. Real-camera recognition does not change the balance into real money.

## Use the container tools

The application user owns `/data` in the named volume. From the same Compose project, run the tool in that container.

```sh
docker compose -p palmpay exec palmpay python -m scripts.database check --database /data/palmpay.db
docker compose -p palmpay exec palmpay python -m scripts.database backup --database /data/palmpay.db --output /data/backups/pilot-YYYYMMDD.db
```

Retain snapshots separately from the working volume under the same access controls. Do not remove the named volume while updating or stopping the application.

## Upgrade an older root-owned Docker volume

The new image runs as an unprivileged application user. An existing volume from the earlier root-running image does not inherit the new image directory ownership. Back it up before changing ownership. These commands require the Docker engine and a locally built new image. The current workstation's engine was unavailable during this delivery, so this container upgrade path remains unverified at runtime.

1. Confirm that the Compose project is `palmpay` and its `/data` mount is the intended wallet-data volume. Stop the service without removing its volume.

```sh
docker compose -p palmpay stop palmpay
```

2. Use a short-lived root process to take a verified snapshot. Select a new snapshot filename.

```sh
docker compose -p palmpay run --rm --no-deps --user 0:0 --cap-add DAC_OVERRIDE --entrypoint python palmpay -m scripts.database backup --database /data/palmpay.db --output /data/backups/pre-upgrade-YYYYMMDD.db
```

3. Retain a copy of that snapshot on authorized storage outside the working volume.
4. Change ownership only on the confirmed `/data` wallet volume. This one-off process has permission to change that volume's ownership. The normal service keeps those permissions disabled.

```sh
docker compose -p palmpay run --rm --no-deps --user 0:0 --cap-add CHOWN --cap-add DAC_OVERRIDE --entrypoint sh palmpay -c 'chown -R palmpay:palmpay /data'
```

5. Start the service and confirm readiness, account balance, and an existing receipt before accepting another pilot purchase.

```sh
docker compose -p palmpay up -d palmpay
```

Do not apply this command to model, capture, research, or host-root directories. Do not remove the volume to make a permissions error disappear. If the upgrade fails, keep the original volume and snapshot while investigating.

## Repeat the synthetic restart and restore drill

```powershell
./.venv/Scripts/python.exe scripts/verify-pilot.py
```

The drill creates a new private test database, runs the real application on loopback port 8767, creates a synthetic counter account, enrolls with the mock provider, settles one payment, retries payment and funding, rejects a foreign-origin write, restarts the server, takes an online snapshot, and starts the restored database. It verifies the same balance, enrollment, session, and receipt after each restart. It stops every test server it creates. This is application recovery verification, not the separate FPN station integration test.

The result is saved under ignored `test-results/recovery/`. Playwright cleans only `test-results/playwright/`, so browser acceptance cannot erase independent recovery receipts.
