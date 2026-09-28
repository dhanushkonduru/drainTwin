import { useEffect, useState } from 'react'
import { useStore } from '../store'
import { detectXR, xrApi, xrState } from './runtime'

// Shown only when the browser reports immersive VR support. The label says
// when the headset is an emulator, so nobody mistakes a test for a device.
export function XRButton() {
  const presenting = useStore((s) => s.xrPresenting)
  const [ok, setOk] = useState<boolean | null>(xrState.supported)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    let live = true
    void detectXR().then((v) => live && setOk(v))
    return () => {
      live = false
    }
  }, [])
  if (!ok) {
    return (
      <span className="whitespace-nowrap font-mono text-[10px] text-fg-3" title="This browser reports no immersive-vr support. Add ?xr=emulate to test with the IWER emulator.">
        {ok === null ? 'XR…' : 'no XR'}
      </span>
    )
  }
  return (
    <button
      type="button"
      onClick={() => {
        setErr(null)
        const go = presenting ? xrApi.exit() : xrApi.enter()
        go.catch((e: Error) => setErr(e.message))
      }}
      className="whitespace-nowrap rounded-lg border border-[#a78bfa]/50 px-2.5 py-1.5 text-[12px] text-[#c4b5fd] hover:bg-[#a78bfa]/10"
      title={err ?? (xrState.emulated ? 'WebXR session in the IWER emulator (not a physical headset)' : 'Enter an immersive WebXR session')}
      data-testid="xr-button"
    >
      {presenting ? 'Exit XR' : xrState.emulated ? 'Enter XR (emulated)' : 'Enter XR'}
    </button>
  )
}
