import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles.css'
import App from './App.tsx'

// Шрифты Excalidraw самохостятся (см. scripts/copy-excalidraw-assets.mjs):
// строгий CSP «Досок» (font-src 'self') не пускает их с CDN.
;(window as unknown as { EXCALIDRAW_ASSET_PATH?: string }).EXCALIDRAW_ASSET_PATH =
  `${import.meta.env.BASE_URL}excalidraw-assets/`

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
