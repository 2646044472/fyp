import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
  ArrowRight, ArrowUpRight, Camera, Check, ChevronRight, CircleAlert, CircleCheck, Coffee, Database,
  Hand, LayoutDashboard, Lock, Pause, Play, RefreshCw, Scan, ScanLine, ShieldCheck, Wallet as WalletIcon, X,
} from 'lucide-react'
import { api, ApiError } from '../../packages/api-client'
import { Brand, money, stamp } from '../../packages/ui'
import { Button } from '../../packages/ui/button'
import { AccountForm, AccountPanel, ConfirmCapture, type WalletInput, type WalletView } from './Account'
import './pad.css'

type View = 'Overview' | 'Capture' | 'Verify' | 'Wallet' | 'Records'
type Capture = {
  state:'idle' | 'prepared' | 'collecting' | 'partial' | 'ready' | 'enrolled' | 'cancelled' | 'expired'
  run?: string; hand?: 'left' | 'right'; required: number; eligible: number; selected: number[]
  preview_ms: number; warming: boolean; remaining_ms: number; can_select: boolean
}
type Verify = {state:'idle'|'scanning'|'matched'|'not_matched'|'cancelled'|'unavailable'}
type Summary = {
  wallets: number; linked: number; installed: number | null
  orders: {ref:string; amount:number; created_at:string; status:string; items:string[]}[]
}
const navigation = { Overview: LayoutDashboard, Capture: Camera, Verify: ScanLine, Wallet: WalletIcon, Records: Database }
const statusText = {
  idle: ['Check a palm', 'Start the reader, then hold the registered hand over the Pi camera.'],
  scanning: ['Hold your palm still', 'Keep your palm facing the reader. The scan stops automatically.'],
  matched: ['Palm verified', 'The reader found a matching, linked wallet. No payment was made.'],
  not_matched: ['Not verified', 'Check the registered hand, move it to the center of the reader and try again.'],
  cancelled: ['Scan stopped', 'No payment was made. Start again when the visitor is ready.'],
  unavailable: ['Reader unavailable', 'Finish any active capture and check the Pi camera connection.'],
}
const active = (c:Capture|null) => !!c && ['prepared','collecting','ready','partial'].includes(c.state)

function Preview({run, frame}: {run:string; frame?:number}) {
  const [src, setSrc] = useState('')
  useEffect(() => {
    let mounted = true, timer = 0, url = ''
    const abort = new AbortController()
    function discard() {
      if (url) URL.revokeObjectURL(url)
      url = ''
    }
    async function pull() {
      if (document.hidden) { discard(); setSrc(''); return }
      try {
        const r = await fetch('/api/pad/preview/' + run + (frame === undefined ? '' : '?frame=' + frame),
          {cache:'no-store', signal:abort.signal, redirect:'error'})
        if (!r.ok || r.headers.get('Content-Type') !== 'image/jpeg') throw Error()
        const jpeg = await r.blob()
        if (!mounted || document.hidden) return
        discard()
        url = URL.createObjectURL(jpeg); setSrc(url)
      } catch {
        if (mounted) { discard(); setSrc('') }
      } finally {
        if (mounted && (frame === undefined || !url)) timer = window.setTimeout(pull, frame === undefined ? 260 : 1800)
      }
    }
    void pull()
    return () => { mounted = false; window.clearTimeout(timer); abort.abort(); discard() }
  }, [run, frame])
  return src ? <img alt={frame === undefined ? 'Pi camera preview' : 'Selected preview'} src={src} draggable={false}/> :
    <div className="pd-missing"><Camera size={26}/><span>Waiting for preview</span></div>
}

function Metrics({data}: {data:Summary|null}) {
  return <div className="pd-metrics">{[
    ['Wallets',data?.wallets], ['Linked palms',data?.linked], ['Verified on Pi',data?.installed]
  ].map(([name, value]) => <div key={name}><span>{name}</span><strong>{value ?? '—'}</strong></div>)}</div>
}

export default function Pad() {
  const [gate,setGate] = useState<'opening'|'locked'|'open'|'offline'>('opening')
  const [view,setView] = useState<View>('Overview')
  const [info,setInfo] = useState<Summary|null>(null)
  const [cap,setCap] = useState<Capture|null>(null)
  const [scan,setScan] = useState<Verify>({state:'idle'})
  const [error,setError] = useState('')
  const [busy,setBusy] = useState(false)
  const [account,setAccount] = useState<WalletView|null>(null)
  const [visible,setVisible] = useState(!document.hidden)
  const sequence = useRef(0)
  const running = scan.state === 'scanning'
  const occupied = active(cap)
  const collecting = cap?.state === 'collecting'
  const hand = cap?.hand === 'right' ? 'Right' : 'Left'
  const connected = !error && scan.state !== 'unavailable' && info?.installed != null

  function locked() {
    ++sequence.current
    setInfo(null); setAccount(null); setCap(null); setScan({state:'idle'})
    setGate('locked'); setView('Overview'); setBusy(false)
  }

  function problem(e: unknown) {
    if (e instanceof ApiError && e.status === 401 && !e.message.includes('customer')) locked()
    setError(e instanceof ApiError ? e.message : 'Connection interrupted. Check this session before continuing.')
  }

  async function open() {
    const id = ++sequence.current
    if (!window.isSecureContext || location.protocol !== 'https:' || window.top !== window.self) {
      setGate('offline'); setError('Open the trusted HTTPS link directly on your tablet.'); return
    }
    setError('')
    try {
      const auth = await api<{verify:Verify}>('/pad/session')
      if (sequence.current !== id) return
      setScan(auth.verify)
      const [records,capture,wallet] = await Promise.all([
        api<Summary>('/pad/records'),api<Capture>('/pad/capture'),api<WalletView>('/pad/wallet')
      ])
      if (sequence.current !== id) return
      setInfo(records); setAccount(wallet); setCap(capture); setGate('open')
      if (active(capture)) setView('Capture')
      if (auth.verify.state === 'scanning') setView('Verify')
    } catch (e) {
      if (sequence.current !== id) return
      if (e instanceof ApiError && e.status === 401) { locked(); return }
      setAccount(null); setGate('offline'); problem(e)
    }
  }

  useEffect(() => { void open(); return () => { ++sequence.current } }, [])

  async function unlock(event:FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const key = new FormData(event.currentTarget).get('key')
    event.currentTarget.reset()
    setBusy(true); setError('')
    try { await api('/pad/session','POST',{key}); await open() }
    catch (e) { problem(e) }
    finally { setBusy(false) }
  }

  async function lock() {
    if (occupied && !window.confirm('Lock the reader and discard the unfinished capture?')) return
    ++sequence.current
    setBusy(true)
    try {
      await api('/pad/session','DELETE')
      setError(''); locked()
    } catch (e) { setGate('offline'); problem(e) }
    finally { setBusy(false) }
  }

  async function records() {
    const id = sequence.current
    try {
      const data = await api<Summary>('/pad/records')
      if (sequence.current === id) setInfo(data)
    } catch (e) { if (sequence.current === id) problem(e) }
  }

  function move(next:View) {
    if (busy || running || (occupied && next !== 'Capture')) return
    setView(next); setError('')
    if (next === 'Records' || next === 'Overview') void records()
    if (next === 'Wallet' || next === 'Capture') void refreshWallet()
    if (next === 'Verify') setScan({state:'idle'})
    if (next === 'Capture' && !occupied) setCap(null)
  }

  async function refreshWallet() {
    const id = sequence.current
    try {
      const data = await api<WalletView>('/pad/wallet')
      if (id === sequence.current) setAccount(data)
    } catch (e) {
      if (id === sequence.current) { setAccount(null); problem(e) }
    }
  }

  async function openWallet(body:WalletInput) {
    const id = ++sequence.current
    setBusy(true); setError('')
    try {
      const data = await api<WalletView>('/pad/wallet','POST',body)
      if (id === sequence.current) { setAccount(data); void records() }
    } catch (e) {
      if (id === sequence.current) {
        problem(e)
        if (!(e instanceof ApiError)) void refreshWallet()
      }
    } finally { if (id === sequence.current) setBusy(false) }
  }

  async function closeWallet() {
    const id = ++sequence.current
    setBusy(true); setError('')
    try {
      await api('/pad/wallet','DELETE')
      if (id === sequence.current) {
        setAccount(old => old && {...old,wallet:null}); setCap(null)
      }
    } catch (e) { if (id === sequence.current) problem(e) }
    finally { if (id === sequence.current) setBusy(false) }
  }

  async function start(hand:string, consent:boolean) {
    const id = ++sequence.current
    setBusy(true); setError('')
    try {
      const data = await api<Capture>('/pad/capture','POST',{hand,capture_consent:consent})
      if (id === sequence.current) setCap(data)
    } catch (e) {
      if (id === sequence.current) {
        problem(e)
        if (!(e instanceof ApiError) || e.status >= 500 || e.status === 409) {
          void refreshWallet()
          await recover()
        }
      }
    } finally { if (id === sequence.current) setBusy(false) }
  }

  async function recover() {
    const id = ++sequence.current
    try {
      const data = await api<Capture>('/pad/capture')
      if (id !== sequence.current) return
      setCap(data)
      if (active(data) || ['enrolled','expired','cancelled'].includes(data.state)) setError('')
    } catch (e) { if (id === sequence.current) problem(e) }
    finally { if (id === sequence.current) setBusy(false) }
  }

  async function action(command:string, automatic = false) {
    if (!cap?.run || busy) return
    if (command === 'cancel' && !window.confirm('Discard this unsaved selection and turn off the camera?')) return
    const id = ++sequence.current
    if (!automatic) setBusy(true)
    setError('')
    try {
      const data = await api<Capture>('/pad/capture/' + cap.run + '/' + command, 'POST')
      if (id === sequence.current) {
        setCap(data)
        if (data.state === 'enrolled') { void records(); void refreshWallet() }
      }
    } catch (e) { if (id === sequence.current) problem(e) }
    finally { if (id === sequence.current) setBusy(false) }
  }

  useEffect(() => {
    if (gate !== 'open' || !visible || view !== 'Capture' || busy || error || !collecting) return
    const timer = window.setTimeout(() => void action('step', true), 320)
    return () => window.clearTimeout(timer)
  },[gate,visible,view,busy,error,cap])

  useEffect(() => {
    if (gate !== 'open') return
    const onHide = () => {
      setVisible(false); ++sequence.current
      if (collecting && cap?.run) void fetch('/api/pad/capture/' + cap.run + '/pause',
        {method:'POST',keepalive:true}).catch(() => {})
      if (running) void fetch('/api/pad/verify/cancel',{method:'POST',keepalive:true}).catch(() => {})
    }
    const onShow = () => {
      if (document.hidden) onHide()
      else { setBusy(false); setVisible(true); void open() }
    }
    document.addEventListener('visibilitychange',onShow)
    window.addEventListener('pagehide',onHide)
    return () => {
      document.removeEventListener('visibilitychange',onShow)
      window.removeEventListener('pagehide',onHide)
    }
  },[gate,collecting,cap?.run,running])

  useEffect(() => {
    if (gate !== 'open' || !visible) return
    const timer = window.setInterval(async () => {
      const id = sequence.current
      try {
        const auth = await api<{verify:Verify}>('/pad/session')
        if (id === sequence.current) {
          if (running && auth.verify.state !== 'idle') setScan(auth.verify)
          if (view === 'Wallet' || (view === 'Capture' && !occupied && !busy)) void refreshWallet()
        }
      } catch (e) {
        if (id !== sequence.current) return
        if (running) setScan({state:'unavailable'})
        problem(e)
      }
    }, running ? 1000 : 12000)
    return () => window.clearInterval(timer)
  },[gate,running,visible,view,occupied,busy])

  async function verify(cancel = false) {
    const id = ++sequence.current
    setError(''); setScan({state:'scanning'})
    try {
      const result = await api<Verify>('/pad/verify' + (cancel ? '/cancel' : ''), 'POST')
      if (sequence.current === id) setScan(result)
    } catch (e) {
      if (sequence.current !== id) return
      setScan({state:'unavailable'}); problem(e)
    }
  }

  const alert = error && <div className="pd-error" role="alert"><CircleAlert size={20}/><span>{error}</span>
    {gate === 'open' && <Button variant="secondary" onClick={() => view === 'Capture' ? recover() : open()}>Reconnect</Button>}
  </div>

  if (gate !== 'open') return <main className="pd-lock">
    <div className="pd-unlock">
      <Brand/>
      <div><div className="pd-kicker">STAFF ONLY</div><h1>Pi reader</h1>
        <p>Manage captures and test the reader over your café Wi-Fi.</p></div>
      {gate === 'opening' ? <p>Checking connection…</p> : gate === 'offline' ?
        <>{alert}<Button onClick={open}><RefreshCw size={20}/> Reconnect</Button>
        <Button variant="secondary" onClick={lock}>Lock this screen</Button></> :
        <form onSubmit={unlock} className="pd-form" autoComplete="off">
          <label>Operator key<input type="password" name="key" required autoComplete="off" maxLength={256}/></label>
          {alert}<Button disabled={busy}>Unlock reader <ArrowRight size={20}/></Button>
        </form>}
      <a className="pd-link" href="/kiosk"><Coffee size={18}/> Customer menu <ArrowUpRight size={17}/></a>
    </div>
  </main>

  const summary = <div className="pd-summary"><div className="pd-between"><h2>Reader records</h2>
    {view === 'Overview' ? <button className="pd-link" onClick={() => move('Records')}>View all <ChevronRight size={18}/></button> :
      <Button variant="secondary" onClick={records}><RefreshCw size={17}/> Refresh</Button>}</div>
    <Metrics data={info}/>
    {info && info.installed !== info.linked && <p>{connected ?
      'Not all linked palms have a working template. Check the reader.' :
      'The Pi database is available, but the camera service is offline.'}</p>}
  </div>

  return <main className="pd-shell">
    <aside className="pd-side">
      <Brand/>
      <nav aria-label="Reader views">{Object.entries(navigation).map(([name,Icon]) =>
        <button key={name} disabled={busy || running || (occupied && name !== 'Capture')}
          aria-current={view === name ? 'page' : undefined} onClick={() => move(name as View)}><Icon size={21}/>{name}</button>)}</nav>
      <button className="pd-end" onClick={lock} disabled={busy}><Lock size={19}/> Lock reader</button>
    </aside>
    <div className="pd-area">
      <header className="pd-between"><div><h1>{view === 'Capture' ? 'Register palm' : view === 'Records' ? 'Sales records' : view}</h1></div>
        <div className="pd-location"><span className={'pd-dot ' + (connected ? 'pd-on' : '')}/>
          {connected ? 'Pi connected' : 'Check reader'}</div>
      </header>
      {alert}
      {view === 'Overview' && <>
        <div className="pd-tiles">
          <button onClick={() => move('Capture')} className="pd-tile pd-main">
            <Camera size={28}/><h2>Register a palm</h2><p>Use the Pi camera.</p><ArrowRight size={20}/>
          </button>
          <button onClick={() => move('Verify')} className="pd-tile">
            <ScanLine size={28}/><h2>Test verification</h2><p>Check a hand without charging.</p><ArrowRight size={20}/>
          </button>
          <button onClick={() => move('Wallet')} className="pd-tile">
            <WalletIcon size={28}/><h2>Find a wallet</h2><p>See a visitor’s balance and activity.</p><ArrowRight size={20}/>
          </button>
        </div>
        {summary}
      </>}
      {view === 'Wallet' && (account?.wallet ?
        <AccountPanel wallet={account.wallet} close={closeWallet} refresh={refreshWallet}
          next={() => move(account.wallet?.palm === 'installed' ? 'Verify' : 'Capture')}/> :
        <AccountForm key="wallet-form" onSubmit={openWallet} busy={busy} starting={account?.starting_credit} forCapture={false}/>)}
      {view === 'Records' && <>{summary}
        <section className="pd-orders"><div className="pd-between"><h2>Recent orders</h2><span>Simulated funds</span></div>
          {info?.orders.length ? info.orders.map(order => <div className="pd-order" key={order.ref}>
            <div><b>{order.items.join(', ')}</b><small>#{order.ref} · {stamp(order.created_at)}</small></div>
            <span data-state={order.status}>{order.status}</span><b>MOP {money(order.amount)}</b></div>) :
            <p>No orders on this reader yet.</p>}</section>
      </>}
      {view === 'Capture' && <>
        {cap?.state === 'enrolled' ? <section className="pd-outcome">
          <div className="pd-orb pd-yes"><Check size={56}/></div><h2>Palm registered</h2>
          <p>{hand} hand saved on this Pi and linked to the wallet.</p>
          <div className="pd-actions"><Button variant="secondary" onClick={closeWallet}>Next visitor</Button>
            <Button variant="secondary" onClick={() => move('Wallet')}>View wallet</Button>
            <Button onClick={() => move('Verify')}>Verify now <ArrowRight size={20}/></Button></div>
        </section> : !occupied ? <>
          {cap?.state === 'cancelled' && <p>Capture discarded. The wallet was not changed.</p>}
          {cap?.state === 'expired' && <p>Capture expired. Open the wallet again before retrying.</p>}
          {account?.wallet ?
            <ConfirmCapture wallet={account.wallet} cancel={closeWallet} capture={start}
              verify={() => move('Verify')} busy={busy}/> :
            <AccountForm key="capture-form" onSubmit={openWallet} busy={busy}
              starting={account?.starting_credit} forCapture/>}
        </> : cap && <section className={'pd-capture' + (cap.state === 'ready' ? ' pd-review' : '')}>
          {cap.state === 'ready' ? <>
            <div className="pd-between"><h2>Review ten photos</h2><p>{hand} hand · Remove a photo to retake it.</p></div>
            <div className="pd-gallery">{visible && !error && cap.selected.map((frame,index) =>
              <div key={frame}><Preview run={cap.run!} frame={frame}/><button aria-label={'Remove photo ' + (index+1)}
                disabled={busy} onClick={() => action('remove?frame='+frame)}><X size={18}/></button></div>)}</div>
            <div className="pd-between">
              <Button variant="secondary" disabled={busy} onClick={() => action('cancel')}>Cancel capture</Button>
              <Button disabled={busy || !!error} onClick={() => action('commit?hand='+cap.hand)}>
                {busy ? 'Saving…' : 'Save ' + cap.hand + ' palm'} <Check size={20}/></Button>
            </div>
          </> : <>
            <div className="pd-live">{visible && !error && collecting ?
              <Preview run={cap.run!}/> : <div className="pd-missing"><Camera size={40}/><span>{error ? 'Preview disconnected' : cap.can_select ? 'Preparing previews' : 'Preview paused'}</span></div>}</div>
            <div className="pd-instructions">
              <div className="pd-kicker">{hand.toUpperCase()} HAND</div>
              <h2>{error ? 'Check the connection' : cap.state === 'partial' ? 'Capture paused' : cap.state === 'prepared' ? 'Reader ready' :
                cap.warming ? 'Opening camera' : cap.preview_ms ? 'Center your palm' :
                cap.can_select ? 'Ready to select photos' : 'Keep your palm in view'}</h2>
              <p>{error ? 'Reconnect before continuing this capture.' : cap.preview_ms ? 'Capture starts in ' + Math.ceil(cap.preview_ms/1000) + 's' :
                cap.can_select ? 'Select the ten clearest photos, or keep capturing.' :
                cap.remaining_ms > 0 ? Math.ceil(cap.remaining_ms/1000) + 's left to find the clearest ten.' :
                'The reader needs ten clear photos.'}</p>
              <div className="pd-progress"><b>{error && 'Last update: '}{cap.eligible} / {cap.required} eligible</b>
                <progress value={cap.eligible} max={cap.required}/></div>
              {cap.can_select && <Button disabled={busy || !!error} onClick={() => action('select')}>Select ten photos<ArrowRight size={18}/></Button>}
              <Button variant={cap.can_select ? 'secondary' : 'default'} disabled={busy || !!error}
                onClick={() => action(collecting ? 'pause' : cap.state === 'prepared' ? 'start' : 'resume')}>
                {collecting ? <><Pause size={19}/>Pause capture</> : <><Play size={19}/>Resume capture</>}</Button>
              <Button variant="secondary" disabled={busy} onClick={() => action('cancel')}>Cancel capture</Button>
            </div>
          </>}
        </section>}
      </>}
      {view === 'Verify' && <section className="pd-outcome" aria-live="polite">
        <div className={'pd-orb ' + (running ? 'pd-reading' : scan.state === 'matched' ? 'pd-yes' : '')}>
          {running ? <Scan size={66}/> : scan.state === 'matched' ? <CircleCheck size={62}/> :
            ['not_matched','unavailable'].includes(scan.state) ? <CircleAlert size={60}/> : <Hand size={58}/>}
        </div>
        <h2>{statusText[scan.state][0]}</h2><p>{statusText[scan.state][1]}</p>
        <div className="pd-actions">
          {running ? <Button variant="secondary" onClick={() => verify(true)}>Stop scan</Button> :
            <><Button onClick={() => verify()}><ScanLine size={20}/>{scan.state === 'idle' ? 'Start verification' : 'Scan again'}</Button>
            <Button variant="secondary" onClick={() => move('Records')}>View records <ChevronRight size={18}/></Button></>}
        </div>
        <span className="pd-link"><ShieldCheck size={18}/>Verification only · No payment</span>
      </section>}
    </div>
  </main>
}
