import { Button } from '../../../packages/ui/button'
import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { motion, useReducedMotion } from 'motion/react'
import { ArrowDownLeft, ArrowRight, ArrowUpRight, Check, ChevronRight, Coffee, Hand, House, Plus, ReceiptText, Search, ShieldCheck, UserRound, Wallet as WalletIcon } from 'lucide-react'
import { api, ApiError, requestKey } from '../../../packages/api-client'
import { Brand, Dialog, money, stamp } from '../../../packages/ui'
import { clearSession, useEvents, useSession } from '../../../packages/ui/hooks'
import { Receipt } from '../../../packages/ui/receipt'
import type { Capabilities, Payment, Wallet as WalletData, WalletActivityEntry as ActivityEntry } from '../../../packages/shared-types'

type Locale = 'en' | 'zh-Hant'
const credentials = z.object({ email: z.email(), password: z.string().min(8).max(128) })
type Entry = z.infer<typeof credentials>
const savedLocale = (): Locale => {
  try { return localStorage.getItem('palm.locale') === 'zh-Hant' ? 'zh-Hant' : 'en' }
  catch { return 'en' }
}
const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0]).join('').toUpperCase()
const signedMoney = (amount: number) => (amount < 0 ? '−' : '+') + money(Math.abs(amount))
const activityTitle = (entry: ActivityEntry, chinese: boolean) => entry.kind === 'purchase' ? entry.payment?.merchant ?? (chinese ? '掌紋付款' : 'Palm payment') : ({
  opening_credit: chinese ? '試用開戶金' : 'Opening demo funds',
  demo_topup: chinese ? '增加模擬資金' : 'Demo funds added',
  adjustment: chinese ? '餘額調整' : 'Balance adjustment',
})[entry.kind]

function Welcome() {
  const [error, setError] = useState('')
  const [locale, setLocale] = useState(savedLocale)
  const t = (en: string, zh: string) => locale === 'zh-Hant' ? zh : en
  const { register, handleSubmit, formState } = useForm<Entry>({ resolver: zodResolver(credentials) })
  const queries = useQueryClient()
  async function submit(data: Entry) {
    setError('')
    try {
      await api('/auth/login', 'POST', data)
      await queries.invalidateQueries({ queryKey: ['wallet'] })
    } catch (error) { setError((error as Error).message) }
  }
  function changeLocale(value: Locale) {
    setLocale(value)
    try { localStorage.setItem('palm.locale', value) } catch { /* Language remains available for this visit. */ }
  }
  return <main className="welcome wallet-welcome">
    <div className="row"><Brand/><select className="locale-switch" aria-label="Language" value={locale} onChange={event => changeLocale(event.target.value as Locale)}><option value="en">EN</option><option value="zh-Hant">繁中</option></select></div>
    <div className="welcome-pass"><span className="pilot-badge"><ShieldCheck size={13}/>{t('Closed pilot', '封閉試營運')}</span><Hand size={42} strokeWidth={1.25}/><h1>{t('A little less to carry.', '輕鬆出門，掌握每一筆。')}</h1><p>{t('Your balance, café payments and receipts. All in one place.', '餘額、咖啡店付款與收據，隨時查看。')}</p></div>
    <form className="form" onSubmit={handleSubmit(submit)}>
      <div><h2>{t('Welcome back', '歡迎回來')}</h2><p>{t('Sign in with the account created at the counter.', '使用在櫃檯建立的帳戶登入。')}</p></div>
      <label>{t('Email', '電郵')}<input type="email" autoComplete="email" required {...register('email')}/></label>
      <label>{t('Password', '密碼')}<input type="password" autoComplete="current-password" required minLength={8} maxLength={128} {...register('password')}/></label>
      {(error || Object.keys(formState.errors).length > 0) && <p role="alert" className="error">{error || t('Enter a valid email and a password of at least 8 characters.', '請輸入有效電郵和至少八個字元的密碼。')}</p>}
      <Button disabled={formState.isSubmitting}>{formState.isSubmitting ? t('Signing in…', '正在登入…') : t('Sign in', '登入')}<ArrowRight size={18}/></Button>
    </form>
    <p className="welcome-footnote">{t('New here? Visit the café counter to create your account and register a palm. This pilot uses simulated funds.', '首次使用？請到咖啡店櫃檯建立帳戶並登記手掌。本試營運使用模擬資金。')}</p>
  </main>
}

function ActivityList({ rows, chinese, empty, reset }: { rows: ActivityEntry[]; chinese: boolean; empty: string; reset?: () => void }) {
  if (!rows.length) return <div className="activity-empty"><ReceiptText size={26}/><p>{empty}</p>{reset && <Button variant="ghost" onClick={reset}>{chinese ? '清除搜尋' : 'Clear search'}</Button>}</div>
  let previousDate = ''
  return <div className="activity-groups">{rows.map(entry => {
    const date = new Intl.DateTimeFormat(chinese ? 'zh-Hant' : 'en-MO', { timeZone: 'Asia/Macau', month: 'long', day: 'numeric' }).format(new Date(entry.created_at))
    const heading = previousDate !== date
    previousDate = date
    const title = activityTitle(entry, chinese)
    return <div key={entry.id}>{heading && <h3 className="activity-date">{date}</h3>}<Link to={'/wallet/activity/' + encodeURIComponent(entry.id)} className="activity-line">
      <span className={'activity-icon ' + (entry.amount > 0 ? 'is-credit' : '')}>{entry.kind === 'purchase' ? <Coffee size={19}/> : <ArrowDownLeft size={19}/>}</span>
      <span><b>{title}</b><small>{entry.kind === 'purchase' ? entry.payment?.items.map(item => item.name).join(', ') : chinese ? '模擬資金' : 'Simulated funds'}</small></span>
      <b className={'line-amount ' + (entry.amount > 0 ? 'credit-amount' : '')}>{signedMoney(entry.amount)}</b><ChevronRight size={15}/>
    </Link></div>
  })}</div>
}

export default function Wallet() {
  const queries = useQueryClient(), nav = useNavigate(), location = useLocation()
  const snapshot = useSession<WalletData>('wallet', '/wallet')
  const account = snapshot.data
  const rows = useQuery({ queryKey: ['wallet', 'activity'], queryFn: () => api<ActivityEntry[]>('/wallet/activity'), enabled: !!account, refetchInterval: 5000 })
  const payments = useQuery({ queryKey: ['wallet', 'payments'], queryFn: () => api<Payment[]>('/wallet/transactions'), enabled: !!account, refetchInterval: 5000 })
  const palm = useQuery({ queryKey: ['wallet', 'palm'], queryFn: () => api<{ status: string; hand?: string }>('/palm/status'), enabled: !!account })
  const capabilities = useQuery({ queryKey: ['capabilities'], queryFn: () => api<Capabilities>('/capabilities') })
  const connection = useEvents('wallet', !!account)
  const [error, setError] = useState(''), [busy, setBusy] = useState(false), [search, setSearch] = useState('')
  const [notification, setNotification] = useState<Payment>(), [confirm, setConfirm] = useState(false)
  const last = useRef<string | null | undefined>(undefined), topupKey = useRef(requestKey()), inflight = useRef(false)
  const reduced = useReducedMotion()
  useEffect(() => {
    if (!account || !payments.data) return
    const latest = payments.data[0]
    if (latest && last.current !== undefined && latest.id !== last.current) setNotification(latest)
    last.current = latest?.id ?? null
  }, [payments.data, account])
  useEffect(() => {
    if (account === null) { last.current = undefined; setNotification(undefined); setConfirm(false); setError('') }
  }, [account])
  useEffect(() => {
    const locale = account?.locale ?? savedLocale()
    document.documentElement.lang = locale
    if (account) { try { localStorage.setItem('palm.locale', locale) } catch { /* The account preference remains server-owned. */ } }
    return () => { document.documentElement.lang = 'en' }
  }, [account?.locale, account])
  useEffect(() => { setError('') }, [location.pathname])
  async function action(fn: () => Promise<unknown>) {
    if (inflight.current) return
    inflight.current = true; setBusy(true); setError('')
    try { await fn(); await queries.invalidateQueries({ queryKey: ['wallet'] }) }
    catch (error) { if (error instanceof ApiError && error.status === 401) clearSession(queries, 'wallet'); else setError((error as Error).message) }
    finally { inflight.current = false; setBusy(false) }
  }
  if (snapshot.isPending) return <main className="welcome"><Brand/><p role="status">Opening Palm Wallet…</p></main>
  if (!account) {
    if (snapshot.data === null) return <Welcome/>
    return <main className="welcome"><Brand/><h1>Wallet unavailable</h1><p>Reconnect to load your latest balance and activity.</p><Button onClick={() => void snapshot.refetch()}>Reconnect</Button></main>
  }
  const chinese = account.locale === 'zh-Hant'
  const t = (en: string, zh: string) => chinese ? zh : en
  const activity = rows.data ?? []
  const selectedId = decodeURIComponent(location.pathname.split('/').at(-1) ?? '')
  const selected = activity.find(entry => entry.id === selectedId || entry.payment?.id === selectedId)
  const receipt = selected?.payment ?? payments.data?.find(payment => payment.id === selectedId)
  const topupAmount = capabilities.data?.demo_topup?.amount ?? 10000
  const canTopup = capabilities.data?.demo_topup?.enabled === true && connection !== 'offline'
  const connectionText = connection === 'offline' ? t('Offline · showing saved data', '離線 · 顯示已載入資料') : connection === 'connected' && !snapshot.isError && !rows.isError && !payments.isError ? t('Up to date', '已同步') : t('Reconnecting…', '正在重新連線…')
  const filtered = activity.filter(entry => [entry.reference, activityTitle(entry, chinese), ...(entry.payment?.items.map(item => item.name) ?? [])].join(' ').toLowerCase().includes(search.trim().toLowerCase()))
  const activityContent = (items: ActivityEntry[], isSearch = false) => rows.isPending ? <div className="activity-empty" role="status">{t('Loading activity…', '正在載入紀錄…')}</div> : rows.isError ? <div className="activity-empty" role="alert"><p>{t('Activity could not refresh. Reconnect to get the latest record.', '紀錄無法更新，請重新連線以查看最新資料。')}</p><Button variant="secondary" onClick={() => void rows.refetch()}>{t('Try again', '重試')}</Button></div> : <ActivityList rows={items} chinese={chinese} empty={isSearch ? t('No activity matches your search.', '找不到相符紀錄。') : t('Your wallet activity will appear here.', '錢包紀錄將顯示在這裡。')} reset={isSearch ? () => setSearch('') : undefined}/>
  return <div className="wallet-shell">
    <header className="wallet-header"><Link to="/wallet" aria-label={t('PalmPay home', 'PalmPay 首頁')}><Brand/></Link><Link className="avatar" to="/wallet/profile" aria-label={t('Profile', '個人資料')}>{initials(account.name)}</Link></header>
    <main className="wallet-main">
      <div className={'wallet-sync connection-' + connection} role="status"><i/>{connectionText}</div>
      {error && !confirm && <p className="error" role="alert">{error}</p>}
      <Routes>
        <Route index element={<>
          <div className="wallet-intro"><p className="eyebrow">{t('YOUR EVERYDAY PALM PASS', '你的日常掌紋通行證')}</p><h1>{t('Hello', '你好')}, {account.name.split(' ')[0]}.</h1></div>
          <section className="balance palm-pass"><div className="pass-top"><span className="pass-chip"><Hand size={20}/></span><span className="pilot-badge">{t('Closed pilot', '封閉試營運')}</span></div><p>{t('Available balance', '可用餘額')}</p><strong><small>MOP</small> {money(account.balance)}</strong><div className="pass-bottom"><span>{account.name}</span><span className="demo-label">{t('Simulated funds', '模擬資金')}</span></div></section>
          <button className="secondary topup" aria-label={t('Add demo funds', '增加模擬資金')} disabled={!canTopup || busy} onClick={() => setConfirm(true)}><Plus size={19}/>{t('Add demo funds', '增加模擬資金')}<span>+ MOP {money(topupAmount)}</span></button>
          <div className="palm-strip"><span className="palm-strip-icon"><ShieldCheck size={21}/></span><span><b>{palm.data?.status === 'enrolled' ? t('Ready for palm payments', '已可使用掌紋付款') : t('Your palm pass', '你的掌紋通行證')}</b><small>{palm.data?.status === 'enrolled' ? palm.data.hand === 'right' ? t('Right hand linked at the counter', '已在櫃檯綁定右手') : t('Left hand linked at the counter', '已在櫃檯綁定左手') : t('Visit the counter to register your palm.', '請到櫃檯登記手掌。')}</small></span></div>
          <div className="row section-title"><h2>{t('Recent activity', '近期紀錄')}</h2><Link to="/wallet/activity">{t('View all', '查看全部')}<ArrowRight size={14}/></Link></div>
          {activityContent(activity.slice(0, 4))}
        </>}/>
        <Route path="activity" element={<>
          <div className="page-intro"><p className="eyebrow">{t('YOUR MONEY, ACCOUNTED FOR', '每一筆都有紀錄')}</p><h1>{t('Activity', '交易紀錄')}</h1><p>{t('Payments and demo funds, in one clear record.', '付款與模擬資金，清楚記錄。')}</p></div>
          <label className="search"><Search size={19}/><input aria-label={t('Search transactions', '搜尋交易')} placeholder={t('Search activity or reference', '搜尋紀錄或編號')} value={search} onChange={event => setSearch(event.target.value)}/></label>
          {activityContent(filtered, !!search.trim())}
        </>}/>
        <Route path="activity/:id" element={<>
          <Link className="quiet back-link" to="/wallet/activity">‹ {t('Activity', '交易紀錄')}</Link>
          {receipt ? <Receipt payment={receipt} locale={chinese ? 'zh-Hant' : 'en'}/> : selected ? <section className="receipt credit-receipt"><span className="status-icon"><ArrowDownLeft/></span><p className="eyebrow">{t('WALLET CREDIT', '錢包入帳')}</p><h2>{activityTitle(selected, chinese)}</h2><p>{stamp(selected.created_at, chinese ? 'zh-Hant' : 'en')}</p><strong className="receipt-value credit-amount">MOP {signedMoney(selected.amount)}</strong><p>{t('Simulated funds · no real money was charged.', '模擬資金，未收取真實款項。')}</p><div className="receipt-reference"><ReceiptText size={16}/>{selected.reference}</div></section> : <div className="activity-empty"><p>{rows.isPending ? t('Loading receipt…', '正在載入收據…') : t('This activity is unavailable.', '無法顯示這筆紀錄。')}</p><Button variant="secondary" onClick={() => void rows.refetch()}>{t('Try again', '重試')}</Button></div>}
        </>}/>
        <Route path="palm" element={<Navigate to="/wallet" replace/>}/>
        <Route path="profile" element={<>
          <div className="page-intro"><p className="eyebrow">{t('YOUR PALM PASS', '你的掌紋通行證')}</p><h1>{t('Profile', '個人資料')}</h1></div>
          <section className="surface stack"><div className="profile-identity"><span className="avatar">{initials(account.name)}</span><div><h2>{account.name}</h2><p>{account.email}</p></div></div>
            <label>{t('Language', '語言')}<select value={account.locale} disabled={busy || connection === 'offline'} onChange={event => void action(() => api('/wallet/preferences', 'PATCH', { locale: event.target.value, consent: account.consent }))}><option value="en">English</option><option value="zh-Hant">繁體中文</option></select></label>
            <div className="profile-note"><ShieldCheck size={19}/><p>{t('This is a closed pilot. Balances are simulated. Palm enrollment and payment happen at the café counter.', '這是封閉試營運。餘額均為模擬資金，手掌登記與付款在咖啡店櫃檯進行。')}</p></div>
            <Button variant="secondary" disabled={busy || connection === 'offline'} onClick={() => void action(async () => { await api('/auth/logout/wallet', 'POST'); last.current = undefined; setNotification(undefined); clearSession(queries, 'wallet'); nav('/wallet') })}>{t('Sign out', '登出')}<ArrowUpRight size={16}/></Button>
          </section>
        </>}/>
        <Route path="*" element={<Navigate to="/wallet" replace/>}/>
      </Routes>
      {notification && <motion.button className="wallet-toast" role="status" initial={reduced ? false : { opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.22 }} onClick={() => { nav('/wallet/activity/' + notification.id); setNotification(undefined) }}><span className="status-icon"><Check size={19}/></span><span><b>{t('Payment complete', '付款完成')}</b><small>{notification.merchant} · MOP {money(notification.amount)}</small></span><ChevronRight size={17}/></motion.button>}
    </main>
    <nav className="wallet-nav" aria-label={t('Wallet', '錢包')}>{[[House, 'Home', '首頁', ''], [ReceiptText, 'Activity', '紀錄', '/activity'], [UserRound, 'Profile', '帳戶', '/profile']].map(([Icon, en, zh, path]) => { const ItemIcon = Icon as typeof House; return <NavLink end={!path} key={String(path)} to={'/wallet' + path}><ItemIcon size={21}/>{t(String(en), String(zh))}</NavLink> })}</nav>
    {confirm && <Dialog title={t('Add demo funds', '增加模擬資金')} closeLabel={t('Close', '關閉')} onClose={() => !busy && setConfirm(false)}><p>{t('Add simulated funds to your palm pass. No card or bank account will be charged.', '增加掌紋通行證的模擬資金，不會向銀行帳戶或卡片收費。')}</p><div className="topup-preview"><span>{t('New balance', '新增後餘額')}</span><strong>MOP {money(account.balance + topupAmount)}</strong></div><Button className="full" disabled={busy || !canTopup} onClick={() => void action(async () => { await api('/wallet/demo-topup', 'POST', undefined, topupKey.current); topupKey.current = requestKey(); setConfirm(false) })}><WalletIcon size={18}/>{busy ? t('Adding funds…', '正在增加…') : t('Add MOP ' + money(topupAmount), '增加 MOP ' + money(topupAmount))}</Button>{error && <p className="error" role="alert">{error}</p>}</Dialog>}
  </div>
}

