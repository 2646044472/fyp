import React, { lazy, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ArrowUpRight, Coffee, Wallet as WalletIcon } from 'lucide-react'
import '@fontsource/geist/latin-400.css'
import '@fontsource/geist/latin-500.css'
import '@fontsource/geist/latin-600.css'
import '@fontsource/geist/latin-700.css'

import '../packages/design-tokens/tokens.css'
import './styles.css'
import { Brand } from '../packages/ui'
import { ApiError } from '../packages/api-client'
const Wallet = lazy(() => import('./wallet/src/Wallet'))
const Pad = lazy(() => import('./pad/Pad'))
const Kiosk = lazy(() => import('./kiosk/Kiosk'))
const Merchant = lazy(() => import('./merchant/src/Merchant'))

const queries = new QueryClient({ defaultOptions: { queries: { retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2 } } })
function Landing() {
  return <main className="landing pilot-landing"><div className="row"><Brand/><span className="pilot-badge">Closed pilot</span></div><div className="landing-heading"><p className="eyebrow">CKLC COFFEE · PALMPAY</p><h1>A smoother stop<br/>at the café<span>.</span></h1><p>Register and pay at the counter. Check your balance and keep every receipt on your phone.</p></div>
    <div className="portals"><Link to="/wallet"><span className="portal-icon"><WalletIcon/></span><span><b>Palm Wallet</b><small>Balance, demo funds and receipts</small></span><ArrowUpRight/></Link><Link to="/merchant"><span className="portal-icon"><Coffee/></span><span><b>Palm Merchant</b><small>Customer enrollment and counter checkout</small></span><ArrowUpRight/></Link></div><p className="landing-note">This closed pilot uses simulated funds. No real money is charged.</p></main>
}
createRoot(document.getElementById('root')!).render(<React.StrictMode><QueryClientProvider client={queries}><BrowserRouter><Suspense fallback={<main className="welcome"><Brand/><p role="status">Opening PalmPay…</p></main>}><Routes>
  <Route path="/pad/*" element={<Pad/>}/>
  <Route path="/kiosk/*" element={<Kiosk/>}/>
  <Route path="/wallet/*" element={<Wallet/>}/><Route path="/merchant/*" element={<Merchant/>}/><Route path="*" element={<Landing/>}/>
</Routes></Suspense></BrowserRouter></QueryClientProvider></React.StrictMode>)

