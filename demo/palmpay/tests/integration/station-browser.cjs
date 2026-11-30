const { chromium, expect } = require('@playwright/test');
const fs = require('node:fs');
const path = require('node:path');
const { randomUUID } = require('node:crypto');
const base = process.argv[2] || 'http://127.0.0.1:8769';
const output = process.env.PALMPAY_STATION_BROWSER_OUTPUT || path.resolve(__dirname, '../../test-results/real-station-browser');
fs.mkdirSync(output, { recursive: true });
const run = { run_id: randomUUID(), started_at: new Date().toISOString() };
function recordResult(result) {
  fs.writeFileSync(path.join(output, 'result.json'), JSON.stringify({ ...run, ...result }, null, 2));
}
recordResult({ passed: false, status: 'running' });

(async () => {
  if (!process.env.PALMPAY_SMOKE_OPERATOR_KEY) throw Error('Set PALMPAY_SMOKE_OPERATOR_KEY to the synthetic stack operator key.');
  const browser = await chromium.launch();
  const counter = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, reducedMotion: 'reduce' });
  const page = await counter.newPage(), wallet = await phone.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  wallet.on('pageerror', error => errors.push(error.message));
  page.on('dialog', dialog => dialog.accept());
  const email = randomUUID() + '@example.test';
  const password = 'synthetic-browser-password';
  try {
    await page.goto(base + '/merchant');
    await page.getByLabel('Operator access key').fill(process.env.PALMPAY_SMOKE_OPERATOR_KEY);
    await page.getByRole('button', { name: 'Open register' }).click();
    await page.getByRole('link', { name: 'Enroll customer', exact: true }).click();
    await page.getByRole('button', { name: 'Create customer wallet', exact: true }).click();
    await page.getByLabel('Customer name', { exact: true }).fill('Synthetic Pipeline Visitor');
    await page.getByLabel('Customer email', { exact: true }).fill(email);
    await page.getByLabel('Customer password', { exact: true }).fill(password);
    await page.getByRole('checkbox').check();
    await page.getByRole('button', { name: 'Create wallet and enroll' }).click();
    await expect(page.getByTitle('Palm capture and review')).toBeVisible();
    const frame = page.frameLocator('iframe.enrollment-frame');
    await expect(frame.locator('#start')).toBeEnabled({ timeout: 15000 });
    await expect(frame.locator('#form select[name="hand"]')).toHaveValue('left');
    await expect(frame.locator('#counter-assigned-hand')).toContainText('Left hand');
    await expect(frame.locator('#form select[name="hand"]')).not.toBeVisible();
    console.log('REAL_IFRAME_READY; assigned hand is fixed at the counter');
    await frame.locator('#start').click();
    await expect(frame.locator('#cancel')).toBeVisible({ timeout: 10000 });
    await page.screenshot({ path: path.join(output, 'capture-started.png'), fullPage: true });
    console.log('REAL_CAPTURE_STARTED; waiting for unchanged preview and 60-second duration gate');
    await expect(frame.locator('#select-photos')).toBeVisible({ timeout: 100000 });
    await frame.locator('#select-photos').click();
    await expect(frame.locator('#save')).toBeVisible({ timeout: 15000 });
    await expect(frame.locator('#save')).toContainText('10');
    await page.screenshot({ path: path.join(output, 'ten-selected-photos.png'), fullPage: true });
    await frame.locator('#save').click();
    await expect(page.getByRole('heading', { name: 'Palm registered' })).toBeVisible({ timeout: 15000 });
    console.log('REAL_IFRAME_SAVE_BOUND_TO_WALLET');
    await wallet.goto(base + '/wallet');
    await wallet.getByLabel('Email', { exact: true }).fill(email);
    await wallet.getByLabel('Password', { exact: true }).fill(password);
    await wallet.getByRole('button', { name: 'Sign in', exact: true }).click();
    await expect(wallet.locator('.balance')).toContainText('500.00');
    await page.getByRole('link', { name: 'Start checkout', exact: true }).click();
    await page.getByRole('button', { name: /Iced Latte/ }).click();
    await page.getByRole('button', { name: /Pay with palm/ }).click();
    await page.getByRole('button', { name: 'Start palm verification', exact: true }).click();
    await expect(page.getByText('Payment successful', { exact: true })).toBeVisible({ timeout: 30000 });
    await expect(wallet.locator('.balance')).toContainText('475.00', { timeout: 15000 });
    const reference = (await page.locator('.receipt-reference').innerText()).trim();
    await wallet.locator('.wallet-toast').click();
    await expect(wallet.locator('.receipt-reference')).toHaveText(reference);
    await page.screenshot({ path: path.join(output, 'station-payment-receipt.png'), fullPage: true });
    await wallet.screenshot({ path: path.join(output, 'phone-matching-receipt.png'), fullPage: true });
    await page.reload(); await wallet.reload();
    await expect(page.locator('.receipt-reference')).toHaveText(reference);
    await expect(wallet.locator('.receipt-reference')).toHaveText(reference);
    if (errors.length) throw Error('Browser JavaScript errors: ' + errors.join('; '));
    const result = { passed: true, actual_iframe_javascript: true, unchanged_capture_duration: true,
      selected_photos: 10, automatic_wallet_binding: true, fpn_provider_payment: true,
      matching_phone_receipt: true, refresh_recovery: true, physical_camera: false, trained_models: false };
    recordResult({ ...result, status: 'passed', finished_at: new Date().toISOString() });
    console.log(JSON.stringify(result));
  } finally { await browser.close(); }
})().catch(error => { recordResult({ passed: false, status: 'failed', finished_at: new Date().toISOString(), error: error.message }); console.error(error); process.exitCode = 1; });
