// End-to-end checks on the built console, run inside the page.
//
// Open http://127.0.0.1:8000/?debug=1&xr=emulate&room=e2e-check with
// scripts/serve.py running, then evaluate this file in the page (devtools
// console, or the browser automation used to produce the audit). It returns
// an object with one entry per check and a pass flag each.
//
// XR here is IWER, Meta's WebXR emulator, emulating a Quest 3. Passing these
// checks shows the adapter works against the WebXR API; it says nothing about
// a physical headset, on which this has not been run.

;(async () => {
  const D = window.__dt
  const S = D.useStore
  const out = {}
  const wait = (ms) => new Promise((r) => setTimeout(r, ms))
  const until = async (f, ms = 30000) => {
    const t0 = performance.now()
    while (!f() && performance.now() - t0 < ms) await wait(200)
    return f()
  }
  const check = (name, pass, detail) => (out[name] = { pass: !!pass, detail })
  let errors = 0
  window.addEventListener('error', () => errors++)

  await until(() => S.getState().phase === 'ready', 60000)
  S.getState().pause()
  check('console loads', S.getState().phase === 'ready' && document.title.startsWith('HYDROLOCATE'), document.title)
  const meta = [...document.querySelectorAll('meta[name=description], meta[property="og:title"], script[type="application/ld+json"]')]
  check('metadata present', meta.length === 3, meta.map((m) => m.getAttribute('name') ?? m.getAttribute('property') ?? m.type))

  // live: the documented incident, its lifecycle and the checked plan
  const at = (iso) => Math.round((Date.parse(iso + 'Z') - Date.parse('2020-07-18T00:00:00Z')) / 300000)
  await S.getState().seek(at('2020-07-23T21:10:00'))
  await until(() => S.getState().incident?.recommendation)
  const inc = S.getState().incident
  check('live incident asserted', inc?.lifecycle?.state === 'asserted', inc?.lifecycle?.events.map((e) => `${e.at.slice(5, 16)} ${e.to}`))
  check('lifecycle panel shows the state', document.querySelector('[data-testid=lifecycle]')?.dataset.state === 'asserted', null)
  const rec = inc?.recommendation
  check('recommendation checked for safety', rec && rec.safety && rec.chamber && rec.tool, rec && `${rec.action} from ${rec.chamber}, ${rec.safety?.basis?.slice(0, 40)}`)
  check('provenance chips on the incident', !!document.querySelector('[data-provenance=confirmed_incident]') && !!document.querySelector('[data-provenance=recommended_action]'), null)

  // selecting assets
  S.getState().set({ selectedNode: 'G71F070', selectedPipe: null })
  await wait(400)
  check('manhole selectable', !!document.querySelector('[data-testid=chamber-card]'), null)
  S.getState().set({ selectedNode: null, selectedPipe: 'G71F265_G71F070_l2' })
  await wait(400)
  check('pipe selectable', document.body.innerText.includes('G71F265 → G71F070'), null)

  // forecast mode
  S.getState().setMode('forecast')
  await until(() => S.getState().scenario, 60000)
  S.getState().set({ fstep: 24 })
  await wait(600)
  const sc = S.getState().scenario
  check('forecast scenario loaded', sc?.summary.provenance === 'forecast' && S.getState().frames?.depth.length > 0, sc && sc.summary.counts)
  check('forecast work list', sc?.plan.preventive.length > 0, sc?.plan.counts)
  check('incident labels hidden in forecast', !(document.querySelector('[data-labels]')?.dataset.labels ?? '').includes('cand'), document.querySelector('[data-labels]')?.dataset.labels)
  check('forecast chips shown', !!document.querySelector('[data-provenance=forecast]') && !!document.querySelector('[data-provenance=predicted_risk]'), null)

  // first-person view of the forecast state, then back
  S.getState().openCrawler('G71F265_G71F070_l2')
  await wait(1500)
  check('crawler shows forecast water', S.getState().view === 'crawler' && D.crawlerState.source === 'forecast', D.crawlerState.label)
  S.getState().closeCrawler()
  await wait(500)
  check('back to the network view', S.getState().view === 'overview', null)
  S.getState().setMode('live')
  await wait(500)

  // XR under the emulator
  const btn = await until(() => document.querySelector('[data-testid=xr-button]'), 10000)
  if (btn) {
    btn.click()
    await until(() => S.getState().xrPresenting, 10000)
    await wait(1200)
    check('XR session starts (emulated)', S.getState().xrPresenting && D.xrState.emulated, btn.textContent)
    check('network on a table', Math.abs(D.xrRoot.current.position.y - 0.9) < 0.01 && D.xrRoot.current.scale.x < 0.01, D.xrRoot.current.scale.x)
    const mesh = D.pickables.pipes
    const k = D.pickables.pipeIds.indexOf('G71F265_G71F070_l2')
    const M = new mesh.matrixWorld.constructor()
    mesh.getMatrixAt(k, M)
    M.premultiply(mesh.matrixWorld)
    const p = new mesh.position.constructor().setFromMatrixPosition(M)
    const r = window.__xrDevice.controllers.right
    S.getState().set({ selectedPipe: null })
    r.position.set(p.x, p.y + 0.15, p.z)
    r.quaternion.set(-Math.SQRT1_2, 0, 0, Math.SQRT1_2)
    await wait(600)
    r.updateButtonValue('trigger', 1)
    await wait(300)
    r.updateButtonValue('trigger', 0)
    await wait(800)
    check('controller ray selects a pipe', S.getState().selectedPipe === 'G71F265_G71F070_l2', S.getState().selectedPipe)
    r.updateButtonValue('squeeze', 1)
    await wait(300)
    r.updateButtonValue('squeeze', 0)
    await wait(800)
    check('squeeze goes inside the pipe', D.xrState.mode === 'pipe' && D.xrRoot.current.scale.x > 0.1, D.xrRoot.current.scale.x)
    r.updateButtonValue('squeeze', 1)
    await wait(300)
    r.updateButtonValue('squeeze', 0)
    await wait(800)
    check('squeeze returns to the table', D.xrState.mode === 'table', null)
    document.querySelector('[data-testid=xr-button]').click()
    await wait(1200)
    check('XR session ends cleanly', !S.getState().xrPresenting && D.xrRoot.current.scale.x === 1, null)
  } else {
    check('XR session starts (emulated)', false, 'no XR button; open with ?xr=emulate')
  }

  // the shared room
  await until(() => S.getState().roomOnline, 10000)
  check('joined the shared room', S.getState().roomOnline, S.getState().room)

  check('no uncaught errors', errors === 0, errors)
  const passed = Object.values(out).filter((c) => c.pass).length
  return { passed, of: Object.keys(out).length, checks: out }
})()
