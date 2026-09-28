import { Line } from '@react-three/drei'
import { useFrame } from '@react-three/fiber'
import { useMemo, useRef } from 'react'
import * as THREE from 'three'
import { useStore } from '../store'
import { fromGrid, type Pipe, type World } from './world'

const UP = new THREE.Vector3(0, 1, 0)

function orient(p: Pipe) {
  const dir = p.b.clone().sub(p.a).normalize()
  return new THREE.Quaternion().setFromUnitVectors(UP, dir)
}

export function Glow({ pipe, color, strength, pulse }: {
  pipe: Pipe
  color: string
  strength: number
  pulse: boolean
}) {
  const mat = useRef<THREE.MeshBasicMaterial>(null!)
  const q = useMemo(() => orient(pipe), [pipe])
  useFrame(({ clock }) => {
    const w = pulse ? 0.65 + 0.35 * Math.sin(clock.elapsedTime * 3.2) : 1
    mat.current.opacity = Math.min(0.95, (0.25 + 0.7 * strength) * w)
  })
  return (
    <mesh position={pipe.mid} quaternion={q} renderOrder={5}>
      <cylinderGeometry args={[pipe.r * 2.1, pipe.r * 2.1, pipe.len, 18, 1, true]} />
      <meshBasicMaterial
        ref={mat}
        color={new THREE.Color(color).multiplyScalar(1.8)}
        transparent
        blending={THREE.AdditiveBlending}
        depthWrite={false}
        toneMapped={false}
        side={THREE.DoubleSide}
      />
    </mesh>
  )
}

export function Beam({ at, color, height = 60 }: { at: THREE.Vector3; color: string; height?: number }) {
  const mat = useRef<THREE.MeshBasicMaterial>(null!)
  useFrame(({ clock }) => {
    mat.current.opacity = 0.35 + 0.2 * Math.sin(clock.elapsedTime * 2)
  })
  return (
    <group position={at}>
      <mesh position={[0, height / 2, 0]} renderOrder={6}>
        <cylinderGeometry args={[0.5, 1.6, height, 12, 1, true]} />
        <meshBasicMaterial
          ref={mat}
          color={new THREE.Color(color).multiplyScalar(1.6)}
          transparent
          blending={THREE.AdditiveBlending}
          depthWrite={false}
          toneMapped={false}
        />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.3, 0]}>
        <ringGeometry args={[3.4, 4.2, 40]} />
        <meshBasicMaterial color={new THREE.Color(color).multiplyScalar(1.6)} toneMapped={false} transparent opacity={0.9} />
      </mesh>
    </group>
  )
}

export function Route({ points, color = '#b4f062' }: { points: THREE.Vector3[]; color?: string }) {
  const ref = useRef<{ material: { dashOffset: number } } | null>(null)
  useFrame((_, dt) => {
    if (ref.current) ref.current.material.dashOffset -= dt * 18
  })
  if (points.length < 2) return null
  return (
    <group>
      <Line points={points} color={color} lineWidth={1.2} transparent opacity={0.35} />
      <Line
        ref={ref as never}
        points={points}
        color={new THREE.Color(color).multiplyScalar(1.8)}
        lineWidth={3}
        dashed
        dashSize={10}
        gapSize={8}
        toneMapped={false}
      />
    </group>
  )
}

export function IncidentLayer({ world }: { world: World }) {
  const incident = useStore((s) => s.incident)
  const meta = useStore((s) => s.meta)
  const ended = useStore((s) => s.ended)
  const showRecords = useStore((s) => s.showRecords)
  const truth = useStore((s) => s.truth)
  const revealed = useStore((s) => s.revealed)
  const fault = useStore((s) => s.fault)

  const v = incident?.latest
  const live = incident && incident.status !== 'dismissed' ? v : null
  const asserted = incident?.status === 'asserted'
  const dispatch = incident?.dispatch

  const candidates = useMemo(() => {
    if (!live) return []
    return live.candidates
      .map((c) => ({ c, p: world.pipeById.get(c.conduit) }))
      .filter((x): x is { c: typeof x.c; p: Pipe } => !!x.p)
  }, [live, world])

  const rec = incident?.recommendation
  const route = useMemo(() => {
    const xy = rec?.route_xy?.length ? rec.route_xy : dispatch?.access?.route_xy
    if (!xy?.length) return []
    return xy.map(([x, y]) => fromGrid(world, x, y))
  }, [dispatch, rec, world])

  const chamber = useMemo(() => {
    const id = rec?.chamber ?? dispatch?.access?.open_chamber
    const n = id ? world.nodes.get(id) : null
    return n ? new THREE.Vector3(n.x, world.Y(n.ground) + 1, -n.y) : null
  }, [dispatch, rec, world])

  const doc = meta?.documented
  const docPipe = doc ? world.pipeById.get(doc.conduit) : undefined
  const showDoc = !!docPipe && (showRecords || ended)

  const truthVisible = !!truth && (revealed || ended || fault !== 'random')
  const truthPipe = truthVisible && truth ? world.pipeById.get(truth) : undefined

  return (
    <group>
      {candidates.map(({ c, p }, k) => (
        <Glow
          key={c.conduit}
          pipe={p}
          color={asserted ? (k === 0 ? '#ff5a3c' : '#ff8a5c') : '#f5b544'}
          strength={Math.max(0.25, c.probability)}
          pulse={k === 0}
        />
      ))}

      {asserted && route.length > 1 && <Route points={route} />}
      {asserted && chamber && <Beam at={chamber} color="#b4f062" />}
      {asserted && route.length > 1 && (
        <mesh position={route[0]}>
          <octahedronGeometry args={[4, 0]} />
          <meshBasicMaterial color={new THREE.Color('#b4f062').multiplyScalar(1.5)} toneMapped={false} />
        </mesh>
      )}

      {showDoc && docPipe && <Glow pipe={docPipe} color="#ffffff" strength={0.35} pulse={false} />}
      {truthPipe && <Glow pipe={truthPipe} color="#ffffff" strength={0.4} pulse={false} />}
    </group>
  )
}
