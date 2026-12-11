import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'

const root = createRoot(document.getElementById('root')!)

// Uygulama yüklenemezse (ör. .env.local eksik) boş sayfa yerine nedeni göster.
import('./App.tsx')
  .then(({ default: App }) =>
    root.render(
      <StrictMode>
        <App />
      </StrictMode>,
    ),
  )
  .catch((e: unknown) =>
    root.render(
      <main className="narrow">
        <h1>Kerteriz</h1>
        <p className="error">{e instanceof Error ? e.message : String(e)}</p>
      </main>,
    ),
  )
