import { useState, type FormEvent } from 'react'
import { ArrowRight, ChevronRight, RefreshCw } from 'lucide-react'
import { Button } from '../../packages/ui/button'
import { money, stamp } from '../../packages/ui'

type Wallet = {
  label: string; balance: number; hand: 'left' | 'right' | null
  palm: 'unregistered' | 'capture_pending' | 'installed' | 'missing_template' | 'reader_offline' | 'consent_revoked'
  activity: {label: string; amount: number; created_at: string}[]
}
export type WalletView = {wallet: Wallet | null; starting_credit: number}
export type WalletInput = {action: 'create' | 'open'; name: string; email: string; password: string; accept_simulated: boolean}
const palmStatus = {
  unregistered: 'No palm registered',
  capture_pending: 'Registration started',
  installed: 'Palm ready',
  missing_template: 'Template missing on this Pi',
  reader_offline: 'Reader offline · unable to confirm palm',
  consent_revoked: 'Capture consent withdrawn',
}
const handLabel = (hand?: string | null) => hand === 'left' ? 'Left hand' : hand === 'right' ? 'Right hand' : ''
export const canRegister = (wallet?: Wallet | null) => !!wallet && ['unregistered', 'capture_pending'].includes(wallet.palm)

export function AccountForm({onSubmit, busy, starting, forCapture}: {
  onSubmit: (body: WalletInput) => void; busy: boolean; starting: number | undefined; forCapture: boolean
}) {
  const [create, setCreate] = useState(forCapture)
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const body: WalletInput = {
      action: create ? 'create' : 'open', name: String(form.get('name') || ''),
      email: String(form.get('email') || ''), password: String(form.get('password') || ''), accept_simulated: create,
    }
    // Credentials are used once; don't leave them on a shared counter screen.
    event.currentTarget.reset()
    onSubmit(body)
  }
  return <section className="pd-compact">
    <div className="pd-step">{forCapture ? 'Registration · Step 1 of 2' : 'Wallet access'}</div>
    <h2>{forCapture ? 'Choose the visitor’s wallet' : 'Find a wallet'}</h2>
    <p>{forCapture ? 'Open an existing wallet or create one before using the Pi camera.' :
      'Ask the visitor to enter their wallet credentials. Only this wallet will open.'}</p>
    <form className="pd-form" onSubmit={submit} autoComplete="off">
      <div className="pd-segment">{['New wallet','Existing wallet'].map((label,i) =>
        <button key={label} type="button" aria-pressed={create === !i} onClick={() => setCreate(!i)}>{label}</button>)}</div>
      {create && <label>Name<input name="name" maxLength={80} required disabled={busy}/></label>}
      <label>Wallet email<input name="email" type="email" maxLength={254} required autoComplete="off" disabled={busy}/></label>
      <label>Wallet password<input name="password" type="password" minLength={8} maxLength={128}
        required autoComplete="new-password" disabled={busy}/></label>
      {create && <p className="pd-terms">Opening balance: <strong>{starting === undefined ? 'check at the reader' : 'MOP ' + money(starting)}</strong> in simulated funds. No camera or palm data is used yet.</p>}
      <Button disabled={busy || create && starting === undefined}>
        {busy ? 'Opening…' : create ? 'Create demo wallet' : 'Open wallet'} <ArrowRight size={18}/>
      </Button>
    </form>
  </section>
}

export function AccountPanel({wallet, refresh, close, next}: {
  wallet: Wallet; refresh: () => void; close: () => void; next: () => void
}) {
  return <div className="pd-accounts">
    <section className="pd-summary">
      <div className="pd-between"><h2>Demo wallet <span className="pd-muted">{wallet.label}</span></h2>
        <Button variant="secondary" onClick={close}>Close wallet</Button></div>
      <div className="pd-balance"><span>Simulated balance</span><strong>MOP {money(wallet.balance)}</strong></div>
      <div className="pd-account-status"><div><span>Palm at this reader</span><strong>{palmStatus[wallet.palm]}</strong>
        {wallet.hand && <small>{handLabel(wallet.hand)}</small>}</div>
        {(canRegister(wallet) || wallet.palm === 'installed') &&
          <Button onClick={next}>{wallet.palm === 'installed' ? 'Test verification' : 'Register palm'}<ChevronRight size={19}/></Button>}</div>
    </section>
    <section className="pd-orders" aria-live="polite">
      <div className="pd-between"><h2>Recent activity</h2><Button variant="secondary" onClick={refresh}><RefreshCw size={16}/>Refresh</Button></div>
      {wallet.activity.length ? wallet.activity.map((item,index) => <div className="pd-entry" key={index}>
        <div><b>{item.label}</b><small>{stamp(item.created_at)}</small></div>
        <strong data-credit={item.amount > 0}>{item.amount < 0 ? '−' : '+'} MOP {money(Math.abs(item.amount))}</strong>
      </div>) : <p>No entries in this wallet.</p>}
      <small className="pd-muted">The wallet closes after five minutes or when you lock the reader.</small>
    </section>
  </div>
}

export function ConfirmCapture({wallet, cancel, capture, verify, busy}: {
  wallet: Wallet; cancel: () => void; capture: (hand: string, consent: boolean) => void
  verify: () => void; busy: boolean
}) {
  const proceed = canRegister(wallet)
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    capture(String(form.get('hand')), form.get('consent') === 'on')
  }
  return <section className="pd-compact">
    <div className="pd-step">Registration · Step 2 of 2</div>
    <h2>{proceed ? 'Register at the reader' : palmStatus[wallet.palm]}</h2>
    <p>{proceed ? 'The Pi uses its own camera. Review ten photos before saving.' :
      wallet.palm === 'installed' ? 'This wallet already has a hand registered. Test it without replacing the template.' :
      'Leave the existing registration in place. Check the Pi before trying again.'}</p>
    <div className="pd-account-status"><div><span>Demo wallet {wallet.label}</span>
      <strong>MOP {money(wallet.balance)}</strong></div>
      <small>{handLabel(wallet.hand) || palmStatus[wallet.palm]}</small></div>
    {proceed ? <form className="pd-form" onSubmit={submit}>
      <label>Registered hand<select name="hand" defaultValue={wallet.hand ?? 'left'}>
        <option value="left">Left hand</option><option value="right">Right hand</option>
      </select></label>
      <label className="pd-consent"><input type="checkbox" name="consent" required/>
        <span>The visitor agrees to live previews. The Pi will keep the selected photos, palm crops and template locally.</span></label>
      <div className="pd-between"><Button variant="secondary" type="button" disabled={busy} onClick={cancel}>Change wallet</Button>
        <Button disabled={busy}>{busy ? 'Opening camera…' : 'Start capture'}<ArrowRight size={18}/></Button></div>
    </form> : <div className="pd-between"><Button variant="secondary" onClick={cancel}>Change wallet</Button>
      {wallet.palm === 'installed' && <Button onClick={verify}>Test verification<ArrowRight size={18}/></Button>}</div>}
  </section>
}
