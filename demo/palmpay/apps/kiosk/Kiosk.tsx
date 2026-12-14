import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowRight, Coffee, Hand, Lock, Minus, Plus, RefreshCw, Scan, ShoppingBag } from 'lucide-react'
import { api, ApiError, requestKey } from '../../packages/api-client'
import { Brand, money } from '../../packages/ui'
import { Button } from '../../packages/ui/button'
import { Receipt } from '../../packages/ui/receipt'
import type { Payment, Product } from '../../packages/shared-types'
import './kiosk.css'

type Cart = Record<string, number>
type Filter = 'All' | Product['category']
type Draft = { key: string; items: { product_id: string; quantity: number }[] }
const saved = 'palmpay.kiosk.current'
const route = '/kiosk/payments/'
const awaiting = 'awaiting_authorization'

function recover(): Draft | null {
  try {
    const value = JSON.parse(sessionStorage.getItem(saved) || 'null')
    return value && /^[0-9a-f]{32}$/.test(value.key) && Array.isArray(value.items) ? value : null
  } catch { return null }
}

function explain(error: unknown) {
  if (error instanceof ApiError) return error.message
  return 'The counter connection was lost. Reconnect and check this order before starting another.'
}

function Cover({ product }: { product: Product }) {
  return /^\/drinks\/[\w-]+\.jpg$/.test(product.image)
    ? <img alt="" src={product.image}/>
    : <div className="ks-fallback"><Coffee size={46}/></div>
}

function CartLine({ product, count, add }: {
  product: Product; count: number; add: (id: string, delta: number) => void
}) {
  return <li className="ks-line">
    <div className="row"><b>{product.name}</b><span>{money(product.price * count)}</span></div>
    <div className="ks-stepper">
      <button onClick={() => add(product.id, -1)} aria-label={'Remove one ' + product.name}><Minus size={18}/></button>
      <b>{count}</b>
      <button onClick={() => add(product.id, 1)} disabled={count === 99} aria-label={'Add another ' + product.name}><Plus size={18}/></button>
    </div>
  </li>
}

export default function Kiosk() {
  const [screen, setScreen] = useState<'loading' | 'locked' | 'open' | 'offline'>('loading')
  const [menu, setMenu] = useState<Product[]>([])
  const [category, setCategory] = useState<Filter>('All')
  const [cart, setCart] = useState<Cart>({})
  const [draft, setDraft] = useState<Draft | null>(recover)
  const [payment, setPayment] = useState<Payment | null>(null)
  const [task, setTask] = useState<'unlock' | 'order' | 'scan' | 'cancel' | 'check' | null>(null)
  const [error, setError] = useState('')
  const [seconds, setSeconds] = useState(0)
  const generation = useRef(0)
  const posting = useRef(false)
  const items = menu.filter(product => cart[product.id] > 0)
  const total = items.reduce((sum, p) => sum + p.price * cart[p.id], 0)
  const count = items.reduce((sum, p) => sum + cart[p.id], 0)
  const pending = payment?.status === awaiting
  const scanning = task === 'scan'

  function clearOrder() {
    ++generation.current
    posting.current = false
    sessionStorage.removeItem(saved)
    setCart({}); setDraft(null); setPayment(null); setTask(null); setError(''); setCategory('All')
  }

  function failure(cause: unknown) {
    if (cause instanceof ApiError && cause.status === 401) {
      clearOrder()
      setScreen('locked')
    }
    setError(explain(cause))
  }

  async function open() {
    const stamp = ++generation.current
    if (!window.isSecureContext || location.protocol !== 'https:' || window.top !== window.self) {
      setError('Open the trusted HTTPS link directly on this tablet.')
      setScreen('offline')
      return
    }
    setScreen('loading'); setError('')
    try {
      const products = await api<Product[]>('/kiosk/menu')
      if (stamp !== generation.current) return
      setMenu(products); setScreen('open')
      const last = recover()
      // Retry an uncertain order with its original key. Never start a palm
      // capture from page load, a refresh, an event or a network retry.
      if (last) await checkout(last)
    } catch (cause) {
      if (stamp !== generation.current) return
      if (cause instanceof ApiError && cause.status === 401) {
        clearOrder(); setScreen('locked')
      } else {
        setScreen('offline'); setError(explain(cause))
      }
    }
  }

  useEffect(() => { void open(); return () => { ++generation.current } }, [])

  async function unlock(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const key = new FormData(event.currentTarget).get('key')
    event.currentTarget.reset()
    setTask('unlock'); setError('')
    try {
      await api('/kiosk/session', 'POST', { key })
      clearOrder(); await open()
    } catch (cause) { failure(cause) }
    finally { setTask(null) }
  }

  async function lock() {
    try {
      await api('/kiosk/session', 'DELETE')
      clearOrder(); setScreen('locked')
    } catch (cause) { failure(cause) }
  }

  function add(id: string, delta: number) {
    if (posting.current) return
    setCart(old => ({...old, [id]: Math.max(0, Math.min(99, (old[id] || 0) + delta))}))
  }

  async function checkout(order: Draft) {
    if (posting.current) return
    const stamp = ++generation.current
    posting.current = true
    setTask('order'); setError(''); setDraft(order)
    try {
      sessionStorage.setItem(saved, JSON.stringify(order))
      const ticket = await api<Payment>('/kiosk/orders', 'POST', { items: order.items }, order.key)
      if (stamp === generation.current) setPayment(ticket)
    } catch (cause) {
      if (stamp !== generation.current) return
      if (cause instanceof ApiError && [409, 422].includes(cause.status)) {
        clearOrder(); await open()
      }
      failure(cause)
    } finally {
      posting.current = false
      if (stamp === generation.current) setTask(null)
    }
  }

  async function update(action: 'scan' | 'check' | 'cancel') {
    if (!payment) return
    const stamp = ++generation.current
    setTask(action); setError('')
    const path = route + payment.id
    try {
      const next = action === 'check' ? await api<Payment>(path)
        : await api<Payment>(path + (action === 'scan' ? '/authorize' : '/cancel'), 'POST')
      if (stamp === generation.current) setPayment(next)
    } catch (cause) {
      if (stamp !== generation.current) return
      // The scan could already have settled despite a lost reply, or before
      // cancellation won the race. Read the original ticket, never pay twice.
      try {
        const latest = await api<Payment>(path)
        if (stamp !== generation.current) return
        setPayment(latest)
        if (latest.status === awaiting) failure(cause)
      } catch (checkError) { if (stamp === generation.current) failure(checkError) }
    } finally { if (stamp === generation.current) setTask(null) }
  }

  useEffect(() => {
    if (!payment) return
    if (payment.status !== awaiting) {
      const id = window.setTimeout(() => { clearOrder(); void open() }, 25000)
      return () => window.clearTimeout(id)
    }
    const tick = () => setSeconds(Math.max(0, Math.ceil(payment.expires_at - Date.now() / 1000)))
    tick()
    const timer = window.setInterval(tick, 1000)
    // A reload can interrupt the authorizing request while the station is
    // still working. Observe that same ticket; never trigger another scan.
    const poll = window.setInterval(async () => {
      if (task) return
      const stamp = generation.current
      try {
        const current = await api<Payment>(route + payment.id)
        if (generation.current === stamp && current.status !== awaiting) {
          ++generation.current
          setPayment(current); setError('')
        }
      } catch (cause) { if (stamp === generation.current) failure(cause) }
    }, 2300)
    return () => { window.clearInterval(timer); window.clearInterval(poll) }
  }, [payment, task])

  const alert = error && <p className="error" role="alert">{error}</p>
  const header = <header className="ks-header">
    <Brand/><span className="ks-shop">CKLC Coffee</span>
    <div className="ks-banner">Demo checkout · No real charge</div>
    {screen === 'open' && !draft && <button className="icon-button" aria-label="Lock tablet" onClick={lock}><Lock size={19}/></button>}
  </header>

  if (screen !== 'open') return <main className="ks-shell">
    {header}
    <section className="ks-focus">
      <div className="ks-medallion"><Coffee size={38}/></div>
      {screen === 'loading' ? <p role="status">Opening the café…</p> : screen === 'offline' ? <>
        <h1>Counter unavailable</h1>{alert}
        <Button className="full" onClick={open}><RefreshCw size={18}/> Try again</Button>
      </> : <>
        <h1>Open the counter</h1>
        <p>Staff: use the tablet key, not the merchant login.</p>
        <form className="form" onSubmit={unlock}>
          <label>Tablet key<input autoComplete="off" type="password" name="key" maxLength={256} required/></label>
          {alert}<Button disabled={!!task}>Unlock tablet <ArrowRight size={19}/></Button>
        </form>
        <a className="ks-operator" href="/pad">Staff reader <ArrowRight size={17}/></a>
      </>}
    </section>
  </main>

  if (draft) return <main className="ks-shell">
    {header}
    <section className="ks-focus" aria-live="polite">
      {!payment ? <>
        <h1>{task ? 'Checking your order…' : 'Check your order'}</h1>
        {alert}
        {!task && <Button className="full" onClick={() => checkout(draft)}>Recover this order</Button>}
      </> : pending ? <>
        <div className={'ks-medallion' + (scanning ? ' ks-scanning' : '')}><Scan size={68} strokeWidth={1.1}/><Hand size={34}/></div>
        <h1>{scanning ? 'Hold your palm above the reader' : 'Confirm your order'}</h1>
        <p>{scanning ? 'Use your registered hand. Hold still until the reader finishes.' :
          'Check the total, then start the palm reader beside this tablet.'}</p>
        <div className="ks-bill">
          {payment.items.map(item => <div className="row" key={item.product_id}>
            <span>{item.quantity} × {item.name}</span><b>{money(item.price * item.quantity)}</b>
          </div>)}
          <div className="row ks-total"><span>Total</span><b>MOP {money(payment.amount)}</b></div>
        </div>
        {alert}
        {error && <Button variant="secondary" onClick={() => update('check')} disabled={!!task}>Check payment status</Button>}
        <Button className="full ks-action" onClick={() => update('scan')} disabled={!!task || !seconds}>
          <Hand size={21}/>{scanning ? 'Reading palm…' : 'Pay with palm'}
        </Button>
        <div className="row">
          <Button variant="ghost" onClick={() => update('cancel')} disabled={!!task && !scanning}>Cancel order</Button>
          <small>{seconds ? 'Reader window: ' + seconds + 's' : 'Checking order…'}</small>
        </div>
      </> : <>
        {payment.status === 'paid' ? <>
          <Receipt payment={payment}/>
          <p>Show the receipt when you pick up your drink.</p>
        </> : <>
          <h1>{payment.status === 'cancelled' ? 'Order cancelled' : payment.status === 'expired' ? 'Order expired' : 'Payment unsuccessful'}</h1>
          <p>{payment.status === 'failed' ? payment.reason : 'No funds were deducted.'}</p>
        </>}
        {payment.status !== 'paid' && <Button className="full ks-action" onClick={() => {
          const basket = Object.fromEntries(draft.items.map(item => [item.product_id, item.quantity]))
          clearOrder(); setCart(basket)
        }}>Review same basket · MOP {money(payment.amount)}</Button>}
        <Button variant={payment.status === 'paid' ? 'default' : 'secondary'} className="full ks-action" onClick={() => { clearOrder(); void open() }}>New order <ArrowRight size={20}/></Button>
        <small>This screen resets after 25 seconds.</small>
      </>}
    </section>
  </main>

  return <main className="ks-shell">
    {header}
    <div className="ks-main">
      <section className="ks-menu">
        <div className="ks-intro"><h1>Drinks</h1>
          <div className="ks-tabs" aria-label="Filter drinks">
            {(['All', 'Coffee', 'Non-coffee'] as Filter[]).map(filter =>
              <button key={filter} aria-pressed={category === filter} onClick={() => setCategory(filter)}>{filter}</button>)}
          </div>
        </div>
        <div className="ks-grid">
          {menu.filter(p => category === 'All' || p.category === category).map(p =>
            <button key={p.id} className="ks-tile" aria-label={'Add ' + p.name} disabled={cart[p.id] === 99} onClick={() => add(p.id, 1)}>
              <Cover product={p}/>
              <span className="ks-label"><b>{p.name}</b><span>MOP {money(p.price)}</span></span>
              <span className="ks-plus">{cart[p.id] || <Plus size={20}/>}</span>
            </button>)}
        </div>
        {!menu.length && <p>There are no drinks available right now.</p>}
      </section>
      <aside className="ks-cart">
        <div className="row"><h2>Your order</h2>
          {count > 0 && <Button variant="ghost" onClick={() => setCart({})}>Clear</Button>}
        </div>
        {count === 0 ? <div className="ks-empty"><ShoppingBag size={36} strokeWidth={1.4}/><p>Tap a drink to add it.</p></div> :
          <ul>{items.map(p => <CartLine key={p.id} product={p} count={cart[p.id]} add={add}/>)}</ul>}
        {alert}
        <div className="row ks-total" aria-live="polite"><span>Total</span><b>MOP {money(total)}</b></div>
        <Button disabled={!count} className="ks-action full" onClick={() => checkout({
          key: requestKey(), items: items.map(p => ({ product_id: p.id, quantity: cart[p.id] }))
        })}>Review order{count > 0 && ' (' + count + ')'} <ArrowRight size={20}/></Button>
        <small>Use your registered hand at the palm reader beside this tablet.</small>
      </aside>
    </div>
  </main>
}
