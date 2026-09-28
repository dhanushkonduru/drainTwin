// The headset adapter's entry point, kept apart from the rest of the console
// so the browser experience never depends on it.
//
// Status, stated plainly: this adapter uses the standard WebXR Device API
// through three.js. It has been exercised in a desktop browser under IWER,
// Meta's WebXR emulator (loaded only with ?xr=emulate), which emulates a Quest
// 3 headset and its controllers. It has not been run on a physical headset.
// OpenXR runtimes reach a browser through WebXR, so a WebXR-capable headset
// browser is the deployment path; no native OpenXR client exists.

export type XRMode = 'table' | 'pipe'

export const xrState: {
  supported: boolean | null
  emulated: boolean
  presenting: boolean
  mode: XRMode
  device: unknown
  lastSelect: string | null
  selects: number
  lastRay: number[] | null
} = { supported: null, emulated: false, presenting: false, mode: 'table', device: null, lastSelect: null, selects: 0, lastRay: null }

// set from inside the canvas, where the renderer lives
export const xrApi: { enter: () => Promise<void>; exit: () => Promise<void>; toggleMode: () => void } = {
  enter: async () => {},
  exit: async () => {},
  toggleMode: () => {},
}

export async function detectXR(): Promise<boolean> {
  let emulate = false
  try {
    emulate = new URLSearchParams(window.location.search).get('xr') === 'emulate'
  } catch {
    /* no window */
  }
  if (emulate) {
    const { XRDevice, metaQuest3 } = await import('iwer')
    const device = new XRDevice(metaQuest3)
    // override a native navigator.xr that has no headset behind it; only ever
    // with the explicit ?xr=emulate flag
    device.installRuntime({ forceInstall: true })
    xrState.emulated = true
    xrState.device = device
    Object.assign(window, { __xrDevice: device })
  }
  const xr = (navigator as Navigator & { xr?: XRSystem }).xr
  let ok = false
  try {
    ok = !!xr && (await xr.isSessionSupported('immersive-vr'))
  } catch {
    ok = false
  }
  xrState.supported = ok
  return ok
}
