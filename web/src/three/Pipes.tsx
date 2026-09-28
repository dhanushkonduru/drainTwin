import { useFrame, type ThreeEvent } from '@react-three/fiber'
import { useEffect, useMemo, useRef } from 'react'
import * as THREE from 'three'
import { hydroNow, useStore } from '../store'
import { pickables } from './shared'
import type { Pipe, World } from './world'

const UP = new THREE.Vector3(0, 1, 0)
const C_SHELL = new THREE.Color('#40596b')
const C_SHELL_DIM = new THREE.Color('#2a3a47')
const C_SEEN = new THREE.Color('#45d0f0')
const C_BLIND = new THREE.Color('#e0925c')
const C_WATER = new THREE.Color('#3fc6ea')
// forecast water is violet, so a prediction never passes for the twin's present
const C_FORECAST = new THREE.Color('#a78bfa')
const C_HOVER = new THREE.Color('#ffffff')

// Particles travel at the twin's mean velocity, sped up so a 5 cm/s trickle
// is still visibly moving; a visual rate, not a measurement.
const WARP = 14
const MAX_PARTICLES = 2400

function place(m: THREE.Matrix4, p: Pipe, rx: number, rz = rx, lenScale = 1) {
  const dir = p.b.clone().sub(p.a).normalize()
  const q = new THREE.Quaternion().setFromUnitVectors(UP, dir)
  m.compose(p.mid, q, new THREE.Vector3(rx, p.len * lenScale, rz))
}

export function Pipes({ world }: { world: World }) {
  const pipes = world.studied
  const shell = useRef<THREE.InstancedMesh>(null!)
  const water = useRef<THREE.InstancedMesh>(null!)
  const dots = useRef<THREE.InstancedMesh>(null!)
  const lens = useStore((s) => s.lens)
  const meta = useStore((s) => s.meta)
  const hover = useStore((s) => s.hoverPipe)
  const selected = useStore((s) => s.selectedPipe)
  const feed = useStore((s) => s.feed)
  const fault = useStore((s) => s.fault)

  const observable = useMemo(() => new Set(meta?.observable ?? []), [meta])

  // current (drawn) and target (latest tick) fill and velocity per pipe
  const state = useMemo(
    () => ({
      fill: new Float32Array(pipes.length),
      fillT: new Float32Array(pipes.length),
      vel: new Float32Array(pipes.length),
      velT: new Float32Array(pipes.length),
      flowN: new Float32Array(pipes.length),
      flowNT: new Float32Array(pipes.length),
    }),
    [pipes],
  )

  // Particles are spread over pipes in proportion to length.
  const particles = useMemo(() => {
    const owner: number[] = []
    const phase: number[] = []
    const total = pipes.reduce((a, p) => a + p.len, 0)
    pipes.forEach((p, k) => {
      const n = Math.max(2, Math.min(28, Math.round((p.len / total) * MAX_PARTICLES)))
      for (let j = 0; j < n; j++) {
        owner.push(k)
        // spaced along the pipe with a fixed jitter, so the stream is not a grid
        const jitter = (Math.sin(k * 12.9898 + j * 78.233) * 43758.5453) % 1
        phase.push((j + Math.abs(jitter) * 0.8) / n)
      }
    })
    return { owner: Int32Array.from(owner), phase: Float32Array.from(phase) }
  }, [pipes])

  // static shell placement
  useEffect(() => {
    const m = new THREE.Matrix4()
    pipes.forEach((p, k) => {
      place(m, p, p.r)
      shell.current.setMatrixAt(k, m)
    })
    shell.current.instanceMatrix.needsUpdate = true
    shell.current.computeBoundingSphere()
    pickables.pipes = shell.current
    pickables.pipeIds = pipes.map((p) => p.id)
  }, [pipes])

  // shell colour follows the lens, hover and selection
  useEffect(() => {
    const drill = feed === 'drill' && !fault
    pipes.forEach((p, k) => {
      let c: THREE.Color
      if (p.id === hover || p.id === selected) c = C_HOVER
      else if (lens === 'coverage' || drill) c = observable.has(p.id) ? C_SEEN : C_BLIND
      else c = observable.has(p.id) ? C_SHELL : C_SHELL_DIM
      shell.current.setColorAt(k, c)
    })
    if (shell.current.instanceColor) shell.current.instanceColor.needsUpdate = true
  }, [pipes, lens, observable, hover, selected, feed, fault])

  const m = useMemo(() => new THREE.Matrix4(), [])
  const col = useMemo(() => new THREE.Color(), [])
  const v = useMemo(() => new THREE.Vector3(), [])
  const s3 = useMemo(() => new THREE.Vector3(), [])
  const q = useMemo(() => new THREE.Quaternion(), [])
  const lastTick = useRef('')
  const tint = useRef(C_WATER)

  useFrame((_, dtRaw) => {
    const dt = Math.min(dtRaw, 0.05)
    const t = hydroNow()
    tint.current = t?.kind === 'forecast' ? C_FORECAST : C_WATER
    if (t && t.key !== lastTick.current) {
      lastTick.current = t.key
      pipes.forEach((p, k) => {
        const d = p.link.d || 0.3
        const du = p.usIndex >= 0 ? t.depth[p.usIndex] : 0
        const dd = p.dsIndex >= 0 ? t.depth[p.dsIndex] : 0
        const fill = Math.max(0, Math.min(1, (du + dd) / 2 / d))
        const Q = p.flowIndex >= 0 ? t.flow[p.flowIndex] : 0
        const area = Math.PI * (d / 2) ** 2 * Math.max(fill, 0.04)
        state.fillT[k] = fill
        state.velT[k] = Q / area
        state.flowNT[k] = Math.min(1, Math.abs(Q) / Math.max(p.link.qfull, 0.02))
      })
    } else if (!t) {
      state.fillT.fill(0)
      state.velT.fill(0)
      state.flowNT.fill(0)
    }
    const a = 1 - Math.exp(-dt * 6)
    for (let k = 0; k < pipes.length; k++) {
      state.fill[k] += (state.fillT[k] - state.fill[k]) * a
      state.vel[k] += (state.velT[k] - state.vel[k]) * a
      state.flowN[k] += (state.flowNT[k] - state.flowN[k]) * a
      const p = pipes[k]
      const f = state.fill[k]
      const rw = f > 0.004 ? p.r * 0.8 * Math.sqrt(f) : 0.0001
      place(m, p, rw, rw, 0.985)
      water.current.setMatrixAt(k, m)
      const glow = 0.28 + 1.5 * Math.sqrt(state.flowN[k])
      col.copy(tint.current).multiplyScalar(glow)
      water.current.setColorAt(k, col)
    }
    water.current.instanceMatrix.needsUpdate = true
    if (water.current.instanceColor) water.current.instanceColor.needsUpdate = true

    const { owner, phase } = particles
    for (let j = 0; j < owner.length; j++) {
      const k = owner[j]
      const p = pipes[k]
      const f = state.fill[k]
      const speed = (state.vel[k] * WARP) / Math.max(p.link.len, 1)
      let ph = phase[j] + speed * dt
      ph -= Math.floor(ph)
      phase[j] = ph
      v.copy(p.a).lerp(p.b, ph)
      const size = f > 0.01 && Math.abs(state.vel[k]) > 0.005 ? 0.35 + 0.7 * Math.min(1, Math.sqrt(f)) : 0
      s3.set(size, size, size)
      m.compose(v, q, s3)
      dots.current.setMatrixAt(j, m)
    }
    dots.current.instanceMatrix.needsUpdate = true
  })

  const onMove = (e: ThreeEvent<PointerEvent>) => {
    e.stopPropagation()
    const id = e.instanceId != null ? pipes[e.instanceId]?.id : null
    if (id && useStore.getState().hoverPipe !== id) useStore.getState().set({ hoverPipe: id })
    document.body.style.cursor = 'pointer'
  }
  const onOut = () => {
    useStore.getState().set({ hoverPipe: null })
    document.body.style.cursor = ''
  }
  const onClick = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation()
    if (e.delta > 4) return
    const id = e.instanceId != null ? pipes[e.instanceId]?.id : null
    useStore.getState().set({ selectedPipe: id })
  }

  return (
    <group>
      <instancedMesh
        ref={shell}
        args={[undefined, undefined, pipes.length]}
        onPointerMove={onMove}
        onPointerOut={onOut}
        onClick={onClick}
        renderOrder={3}
      >
        <cylinderGeometry args={[1, 1, 1, 14, 1, true]} />
        <meshStandardMaterial
          transparent
          opacity={0.42}
          roughness={0.25}
          metalness={0.1}
          side={THREE.DoubleSide}
          depthWrite={false}
          emissive="#0b1a22"
        />
      </instancedMesh>
      <instancedMesh ref={water} args={[undefined, undefined, pipes.length]} renderOrder={2}>
        <cylinderGeometry args={[1, 1, 1, 10, 1, false]} />
        <meshBasicMaterial toneMapped={false} transparent opacity={0.9} />
      </instancedMesh>
      <instancedMesh ref={dots} args={[undefined, undefined, particles.owner.length]} renderOrder={4}>
        <sphereGeometry args={[1, 6, 6]} />
        <meshBasicMaterial color={[1.6, 2.4, 2.8]} toneMapped={false} />
      </instancedMesh>
    </group>
  )
}
