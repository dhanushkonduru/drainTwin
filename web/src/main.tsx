import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { MotionGlobalConfig } from 'motion/react'
import { useStore } from './store'
import { cameraApi, crawlerState, pickables, xrRoot } from './three/shared'
import { xrApi, xrState } from './xr/runtime'

// a handle for poking at the console from devtools while developing
// ?debug=1 exposes the same handle in a production build, so the console
// can be driven by a scripted check; nothing reads it otherwise
const debug = (() => {
  try {
    return new URLSearchParams(window.location.search).has('debug')
  } catch {
    return false
  }
})()
if (import.meta.env.DEV || debug) Object.assign(window, { __dt: { useStore, cameraApi, crawlerState, MotionGlobalConfig, pickables, xrRoot, xrApi, xrState } })

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
