import { useFrame, useThree } from '@react-three/fiber'
import { useEffect, useMemo, useRef } from 'react'
import * as THREE from 'three'
import { pipeName } from '../lib/format'
import { hydroNow, useStore } from '../store'
import { pickables, xrRoot } from '../three/shared'
import { RSCALE, type World } from '../three/world'
import { xrApi, xrState } from './runtime'

// Inside the overview canvas: owns the WebXR session, the two controller
// rays, and the transform that puts the city on a table or the viewer inside
// one pipe. Everything it draws is in three.js, because DOM overlays do not
// exist inside a headset.

const TABLE_WIDTH_M = 1.6
const TABLE_HEIGHT_M = 0.9
const EYE_M = 1.6

function drawPanel(ctx: CanvasRenderingContext2D, lines: { t: string; c?: string; big?: boolean }[]) {
  const { width: w, height: h } = ctx.canvas
  ctx.fillStyle = 'rgba(9,12,17,0.92)'
  ctx.fillRect(0, 0, w, h)
  ctx.strokeStyle = 'rgba(148,163,184,0.35)'
  ctx.lineWidth = 3
  ctx.strokeRect(2, 2, w - 4, h - 4)
  let y = 44
  for (const l of lines) {
    ctx.font = `${l.big ? 600 : 400} ${l.big ? 34 : 24}px system-ui, sans-serif`
    ctx.fillStyle = l.c ?? '#e8eef4'
    ctx.fillText(l.t, 22, y)
    y += l.big ? 46 : 34
  }
}

export function XRBridge({ world }: { world: World }) {
  const { gl, scene, camera } = useThree()
  const rays = useRef<THREE.Group[]>([])
  // select arrives at the start of an XR frame, before three.js has moved the
  // controller for that frame, so the ray is cast on the next rendered frame
  const pending = useRef<THREE.Group[]>([])
  const pickRef = useRef<(c: THREE.Group) => void>(() => {})
  const panel = useMemo(() => {
    const canvas = document.createElement('canvas')
    canvas.width = 640
    canvas.height = 360
    const tex = new THREE.CanvasTexture(canvas)
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(0.32, 0.18),
      new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthTest: false, toneMapped: false }),
    )
    mesh.renderOrder = 20
    return { canvas, ctx: canvas.getContext('2d')!, tex, mesh }
  }, [])
  const lastPanel = useRef('')

  // the whole studied area fits the table; the centre of the instruments is the centre
  const table = useMemo(() => {
    const box = world.views.studied ?? world.views.G71
    const c = box ? box.getCenter(new THREE.Vector3()) : new THREE.Vector3()
    const size = box ? box.getSize(new THREE.Vector3()) : new THREE.Vector3(1500, 1, 1500)
    const s = TABLE_WIDTH_M / Math.max(size.x, size.z, 1)
    return { c, s }
  }, [world])

  useEffect(() => {
    const raycaster = new THREE.Raycaster()
    const tmp = new THREE.Matrix4()

    const pick = (ctrl: THREE.Group) => {
      tmp.identity().extractRotation(ctrl.matrixWorld)
      raycaster.ray.origin.setFromMatrixPosition(ctrl.matrixWorld)
      raycaster.ray.direction.set(0, 0, -1).applyMatrix4(tmp)
      xrState.selects += 1
      xrState.lastRay = [...raycaster.ray.origin.toArray(), ...raycaster.ray.direction.toArray()]
      const targets = [pickables.pipes, pickables.chambers].filter(Boolean) as THREE.Object3D[]
      const hit = raycaster.intersectObjects(targets, false)[0]
      if (!hit || hit.instanceId == null) return
      if (hit.object === pickables.pipes) {
        const id = pickables.pipeIds[hit.instanceId]
        xrState.lastSelect = `pipe:${id}`
        useStore.getState().set({ selectedPipe: id, selectedNode: null })
      } else {
        const id = pickables.chamberIds[hit.instanceId]
        xrState.lastSelect = `chamber:${id}`
        useStore.getState().set({ selectedNode: id, selectedPipe: null })
      }
    }

    const ctrls = [0, 1].map((k) => {
      const c = gl.xr.getController(k)
      const geo = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, 0, 0), new THREE.Vector3(0, 0, -4)])
      const line = new THREE.Line(geo, new THREE.LineBasicMaterial({ color: '#45d0f0' }))
      c.add(line)
      const onSelect = () => pending.current.push(c)
      const onSqueeze = () => xrApi.toggleMode()
      c.addEventListener('select', onSelect)
      c.addEventListener('squeeze', onSqueeze)
      scene.add(c)
      return { c, onSelect, onSqueeze }
    })
    rays.current = ctrls.map((x) => x.c)
    pickRef.current = pick
    ctrls[0].c.add(panel.mesh)
    panel.mesh.position.set(0, 0.12, -0.05)
    panel.mesh.rotation.x = -0.5

    xrApi.enter = async () => {
      const xr = (navigator as Navigator & { xr?: XRSystem }).xr
      if (!xr) throw new Error('WebXR is not available in this browser')
      const session = await xr.requestSession('immersive-vr', { optionalFeatures: ['local-floor'] })
      gl.xr.enabled = true
      gl.xr.setReferenceSpaceType('local-floor')
      // a table a metre away is inside the desktop camera's near plane
      const cam = camera as THREE.PerspectiveCamera
      const near = cam.near
      cam.near = 0.02
      cam.updateProjectionMatrix()
      session.addEventListener('end', () => {
        cam.near = near
        cam.updateProjectionMatrix()
      })
      await gl.xr.setSession(session)
      xrState.presenting = true
      xrState.mode = 'table'
      useStore.getState().set({ xrPresenting: true })
      session.addEventListener('end', () => {
        xrState.presenting = false
        gl.xr.enabled = false
        if (xrRoot.current) {
          xrRoot.current.position.set(0, 0, 0)
          xrRoot.current.quaternion.identity()
          xrRoot.current.scale.setScalar(1)
        }
        useStore.getState().set({ xrPresenting: false })
      })
    }
    xrApi.exit = async () => {
      await gl.xr.getSession()?.end()
    }
    xrApi.toggleMode = () => {
      const sel = useStore.getState().selectedPipe
      xrState.mode = xrState.mode === 'table' || !sel ? (sel ? 'pipe' : 'table') : 'table'
      useStore.getState().set({ xrMode: xrState.mode })
    }
    return () => {
      for (const { c, onSelect, onSqueeze } of ctrls) {
        c.removeEventListener('select', onSelect)
        c.removeEventListener('squeeze', onSqueeze)
        scene.remove(c)
      }
    }
  }, [gl, scene, panel, camera])

  useFrame(() => {
    const root = xrRoot.current
    if (!root || !gl.xr.isPresenting) return
    while (pending.current.length) {
      const c = pending.current.shift()!
      c.updateMatrixWorld(true)
      pickRef.current(c)
    }
    const sel = useStore.getState().selectedPipe
    const pipe = sel ? world.pipeById.get(sel) : undefined
    if (xrState.mode === 'pipe' && pipe) {
      // one pipe at true bore around the viewer, its axis running away from them
      const s = 1 / RSCALE
      const dir = pipe.b.clone().sub(pipe.a).normalize()
      const flat = new THREE.Vector3(dir.x, 0, dir.z).normalize()
      const q = new THREE.Quaternion().setFromUnitVectors(flat.lengthSq() > 0 ? flat : new THREE.Vector3(0, 0, -1), new THREE.Vector3(0, 0, -1))
      root.scale.setScalar(s)
      root.quaternion.copy(q)
      const start = pipe.a.clone().lerp(pipe.b, 0.1).multiplyScalar(s).applyQuaternion(q)
      root.position.set(-start.x, EYE_M - start.y - pipe.r * s * 0.3, -start.z)
    } else {
      root.scale.setScalar(table.s)
      root.quaternion.identity()
      root.position.set(-table.c.x * table.s, TABLE_HEIGHT_M - table.c.y * table.s, -0.9 - table.c.z * table.s)
    }

    // the controller panel: what is selected and what the twin says about it
    const st = useStore.getState()
    const h = hydroNow()
    let key = `${st.selectedPipe}|${st.selectedNode}|${h?.key}|${xrState.mode}|${st.incident?.lifecycle?.state}`
    if (key === lastPanel.current) return
    lastPanel.current = key
    const lines: { t: string; c?: string; big?: boolean }[] = [
      { t: 'HYDROLOCATE · XR', c: '#9aa7b5' },
    ]
    if (pipe) {
      const du = h && pipe.usIndex >= 0 ? h.depth[pipe.usIndex] : null
      const dd = h && pipe.dsIndex >= 0 ? h.depth[pipe.dsIndex] : null
      lines.push({ t: pipeName(pipe.id), big: true })
      lines.push({ t: `DN ${Math.round(pipe.link.d * 1000)} · ${pipe.link.len.toFixed(0)} m` })
      if (du != null && dd != null)
        lines.push({ t: `${h!.kind === 'forecast' ? 'FORECAST' : 'TWIN NOW'} depth ${((du + dd) / 2).toFixed(2)} m`, c: h!.kind === 'forecast' ? '#c4b5fd' : '#45d0f0' })
      const inc = st.incident
      const cand = inc?.latest.candidates.find((c) => c.conduit === pipe.id)
      if (cand) lines.push({ t: `on shortlist ${(cand.probability * 100).toFixed(0)}% · ${inc?.lifecycle?.state ?? inc?.status}`, c: '#ff5a3c' })
      lines.push({ t: xrState.mode === 'pipe' ? 'squeeze: back to the table' : 'squeeze: go inside', c: '#5f6c7a' })
    } else if (st.selectedNode) {
      lines.push({ t: `chamber ${st.selectedNode}`, big: true })
    } else {
      lines.push({ t: 'point and pull the trigger to select', c: '#9aa7b5' })
      lines.push({ t: `lifecycle: ${st.incident?.lifecycle?.state ?? 'normal'}` })
    }
    drawPanel(panel.ctx, lines)
    panel.tex.needsUpdate = true
  })

  return null
}
