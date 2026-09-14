import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { MotionGlobalConfig } from 'motion/react'
import { useStore } from './store'
import { cameraApi, crawlerState } from './three/shared'

// a handle for poking at the console from devtools while developing
if (import.meta.env.DEV) Object.assign(window, { __dt: { useStore, cameraApi, crawlerState, MotionGlobalConfig } })

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
