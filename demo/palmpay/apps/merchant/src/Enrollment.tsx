import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Hand, UserRound } from 'lucide-react'
import { api } from '../../../packages/api-client'
import { Button } from '../../../packages/ui/button'

type CustomerSession = { id: string; name: string; hand: string }
type EnrollmentStatus = { enrolled: boolean; state: 'pending' | 'enrolled' | 'expired' | 'cancelled' }

export function restoreCounterSession(): CustomerSession | null {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem('palm.counterEnrollment') || 'null')
    if (value && typeof value === 'object' && 'id' in value && typeof value.id === 'string' && 'name' in value && typeof value.name === 'string' && 'hand' in value && (value.hand === 'left' || value.hand === 'right')) return value as CustomerSession
  } catch { return null }
  return null
}

export function useCounterEnrollment(session: CustomerSession | null, enabled = true) {
  return useQuery({
    queryKey: ['counter-enrollment', session?.id],
    queryFn: () => api<EnrollmentStatus>('/merchant/enrollments/' + session!.id),
    enabled: enabled && !!session,
    refetchInterval: query => query.state.data?.enrolled || query.state.data?.state === 'cancelled' ? false : 2000,
  })
}

export function Enrollment({ demo, offline = false }: { demo: boolean; offline?: boolean }) {
  const queries = useQueryClient()
  const [create, setCreate] = useState(false)
  const [session, setSession] = useState<CustomerSession | null>(restoreCounterSession)
  const [error, setError] = useState(''), [busy, setBusy] = useState(false)
  const status = useCounterEnrollment(session)
  const step = !session ? 'account' : status.data?.enrolled ? 'ready' : 'palm'
  function reset() {
    sessionStorage.removeItem('palm.counterEnrollment')
    setSession(null); setError('')
  }
  async function leaveSession() {
    if (!session || busy || offline) return
    if (!status.isError && (status.data?.enrolled || status.data?.state === 'cancelled')) { reset(); return }
    setBusy(true); setError('')
    try {
      const result = await api<EnrollmentStatus>('/merchant/enrollments/' + session.id + '/cancel', 'POST')
      if (result.enrolled) await status.refetch()
      else reset()
    } catch (error) { setError('Could not stop the capture session. Reconnect and try again. ' + (error as Error).message) }
    finally { setBusy(false) }
  }
  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (offline) return
    setBusy(true); setError('')
    const form = new FormData(event.currentTarget)
    const credentials = { email: String(form.get('email')).trim(), password: String(form.get('password')) }
    let created = false
    try {
      if (create) {
        await api('/merchant/enrollments/customers', 'POST', { ...credentials, name: form.get('name'), consent: true })
        created = true
      }
      const result = await api<CustomerSession>('/merchant/enrollments', 'POST', { ...credentials, hand: form.get('hand'), capture_consent: form.get('consent') === 'on' })
      queries.setQueryData<EnrollmentStatus>(['counter-enrollment', result.id], { enrolled: false, state: 'pending' })
      sessionStorage.setItem('palm.counterEnrollment', JSON.stringify(result))
      setSession(result)
    } catch (error) {
      if (created) setCreate(false)
      setError((created ? 'The wallet was created. Continue with Existing wallet to retry palm enrollment. ' : '') + (error as Error).message)
    } finally { setBusy(false) }
  }
  async function simulate() {
    if (!session || offline) return
    setBusy(true); setError('')
    try {
      await api('/merchant/enrollments/' + session.id + '/simulate', 'POST')
      await status.refetch()
    } catch (error) { setError((error as Error).message) }
    finally { setBusy(false) }
  }
  return <section className="register-page counter-enrollment">
    <div className="page-intro"><p className="eyebrow">CUSTOMER SETUP</p><h1>Enroll customer</h1><p>One account. One registered hand. Ready at the counter.</p></div>
    <ol className="enrollment-progress" aria-label="Enrollment progress">{[['account', 'Account'], ['palm', 'Register palm'], ['ready', 'Ready to pay']].map(([key, title], index) => <li key={key} aria-current={step === key ? 'step' : undefined} className={step === key ? 'active' : ''}><span>{step === 'ready' || step === 'palm' && index === 0 ? <Check size={16}/> : index + 1}</span>{title}</li>)}</ol>
    {error && <p className="error" role="alert">{error}</p>}
    {!session ? <>
      <div className="tabs" aria-label="Customer account"><button className={!create ? 'selected' : ''} aria-pressed={!create} onClick={() => setCreate(false)}>Existing wallet</button><button className={create ? 'selected' : ''} aria-pressed={create} onClick={() => setCreate(true)}>Create customer wallet</button></div>
      <form className="form surface" onSubmit={start}>
        <div className="form-intro"><span className="palm-strip-icon"><UserRound size={22}/></span><div><h2>{create ? 'Create a wallet' : 'Find the customer wallet'}</h2><p>The customer enters their own credentials.</p></div></div>
        {create && <label key="name">Customer name<input name="name" required maxLength={80} autoComplete="off"/></label>}
        <label key="email">Customer email<input name="email" type="email" required autoComplete="off"/></label>
        <label key="password">Customer password<input name="password" type="password" required minLength={8} maxLength={128} autoComplete={create ? 'new-password' : 'current-password'}/></label>
        <label>Hand<select name="hand"><option value="left">Left hand</option><option value="right">Right hand</option></select></label>
        <label className="check"><input name="consent" type="checkbox" required/>The customer agrees to this closed pilot and to palm image and template storage on the local camera station. All funds are simulated.</label>
        <Button disabled={busy || offline}>{busy ? 'Preparing enrollment…' : create ? 'Create wallet and enroll' : 'Continue to palm capture'}<Hand size={18}/></Button>
      </form>
    </> : <>
      <div className="enrollment-customer"><span className="avatar">{session.name.slice(0, 1).toUpperCase()}</span><div><h2>{session.name}</h2><p>{session.hand === 'left' ? 'Left hand' : 'Right hand'} · Customer authenticated</p></div><Button variant="ghost" disabled={busy || offline} onClick={() => void leaveSession()}>{step === 'ready' ? 'Enroll another customer' : 'Back to customers'}</Button></div>
      {status.isError && <div className="error enrollment-recovery" role="alert"><p>Could not confirm the wallet link. Reconnect before continuing.</p><Button variant="secondary" disabled={offline || status.isFetching} onClick={() => void status.refetch()}>Check enrollment again</Button><Button variant="ghost" disabled={busy || offline} onClick={() => void leaveSession()}>Start again</Button></div>}
      {status.isPending ? <div className="surface" role="status">Checking enrollment…</div> : status.data?.enrolled ? <div className="enrollment-result" role="status"><span className="status-icon"><Check size={24}/></span><h2>Palm registered</h2><p>The registered hand is linked to this wallet. The customer can now sign in on their phone and pay at this counter.</p><Link className="primary" to="/merchant">Start checkout</Link></div> : !status.isError && (status.data?.state === 'expired' || status.data?.state === 'cancelled' ? <div className="surface stack" role="status"><h2>{status.data.state === 'expired' ? 'Enrollment expired' : 'Capture cancelled'}</h2><p>Return to the account step to prepare a fresh capture session.</p><Button disabled={busy || offline} onClick={() => void leaveSession()}>{busy ? 'Stopping capture…' : 'Start again'}</Button></div> : demo ? <div className="surface enrollment-simulation"><span className="palm-strip-icon"><Hand size={28}/></span><div><span className="pilot-badge">Simulated enrollment</span><h2>Link a practice palm</h2><p>This validates the account-to-payment flow without opening the camera.</p></div><Button disabled={busy || offline} onClick={() => void simulate()}>{busy ? 'Linking palm…' : 'Simulate enrollment'}</Button></div> : <><p className="capture-guidance">Capture for at least 60 seconds, select and review 10 photos, then confirm and save. Keep the selected palm facing the camera.</p><iframe className="enrollment-frame" title="Palm capture and review" src={'/api/merchant/enrollments/' + session.id + '/station/'}/></>)}
    </>}
  </section>
}

