import { StrictMode, lazy, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource/geist/latin-400.css'
import '@fontsource/geist/latin-500.css'
import '@fontsource/geist/latin-600.css'
import '@fontsource/geist/latin-700.css'
import '../packages/design-tokens/tokens.css'
import './styles.css'

const Pad = lazy(() => import('./pad/Pad'))
const Kiosk = lazy(() => import('./kiosk/Kiosk'))
const View = window.location.pathname === '/pad' ? Pad : Kiosk

createRoot(document.getElementById('root')!).render(<StrictMode>
  <Suspense fallback={<main className="welcome" role="status">Opening the counter…</main>}><View/></Suspense>
</StrictMode>)
