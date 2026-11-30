# Run the closed PalmPay pilot

Use this guide for one shop or campus counter with simulated MOP funds. Customer enrollment and payment happen at the PC. The phone shows balance, funding, activity, and receipts.

## Prepare the counter

1. Open a terminal in `demo/palmpay/`.
2. Create a local Python environment with `python -m venv .venv`.
3. Install the recorded Python versions with `./.venv/Scripts/python.exe -m pip install -r requirements.lock.txt`.
4. Install frontend dependencies with `pnpm install --frozen-lockfile`.
5. Run `./scripts/start-mock.ps1` and enter the operator access key when prompted.
6. Open `http://localhost:8000/merchant` and sign in with that key.

Use an access key that is private to the pilot operators. The launcher selects simulated recognition explicitly. Never enter real banking credentials or treat the simulated balance as deposited money.

## Register and pay

1. At the counter, select **Enroll customer** and create a wallet or authenticate an existing one.
2. Review consent and select the hand. In mock mode, use **Simulate enrollment**. The page must confirm that the palm is registered.
3. On the phone, open the wallet address and sign in with the same customer account.
4. At checkout, add one Iced Latte. The total must be MOP 25.00.
5. Select **Pay with palm**. In mock mode, enter the registered customer email and simulate approval.
6. Compare the receipt reference on the PC and phone. Starting from the opening simulated MOP 500.00, the phone must show MOP 475.00.
7. Refresh both screens. The receipt and balance must remain unchanged.
8. On the phone, add MOP 100.00 in demo funds. The new balance and incoming activity entry must agree.

A retry must not create another debit for an already settled payment. If the phone disconnects, reconnect and wait for the authoritative account state before attempting another action.

## Use a phone on the local network

Connect the phone and counter to the same trusted network. Open the wallet using the counter PC's LAN address and the configured application port. The counter's wallet QR contains that browser origin. A QR made from `localhost` cannot point a different phone to the PC.

A plain LAN HTTP address supports the browser demonstration. Installable PWA behavior on a phone needs a trusted HTTPS origin. Do not open a public tunnel as part of routine testing.

## Connect the Pi separately

Follow [station integration](fpn-station.md). Keep the Pi station bound to localhost and use the documented SSH tunnel. Recognition mode and money mode are separate. A real camera still authorizes only simulated funds in this pilot.

Do not change the trial match threshold and call it calibrated. Physical capture, recognition quality, station restart, and a real phone need their own on-device acceptance record.

## Resolve common problems

- If sign-in fails repeatedly, wait for the retry interval before trying again. Check the account credentials or operator key.
- If the phone reports offline, restore its network connection. Do not promise a successful payment until the receipt is confirmed.
- If a product cannot be saved, correct the error in the editor and retry. Keep the original values until the server confirms the update.
- If a palm capture session expires or loses connectivity, follow the enrollment recovery action at the counter. Do not create a replacement payment to compensate for a missing phone notification.
- If an order already has a receipt, use that receipt. Cancellation is not a refund.

## Stop the development server

Press Ctrl+C in the launch terminal and wait for shutdown. Stop the SSH forwarding process separately when hardware mode is no longer needed. Stop the Pi separately only when the operator intends to power it down.
