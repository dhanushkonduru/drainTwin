import { Html } from '@react-three/drei'
import { useFrame } from '@react-three/fiber'
import { useMemo, useRef } from 'react'
import * as THREE from 'three'
import { PROVENANCE } from '../lib/provenance'
import type { NodeRisk, Recommendation } from '../lib/types'
import { useStore } from '../store'
import { Beam, Route } from './Incident'
import { hatchTexture } from './shared'
import { fromGrid, type Pipe, type World } from './world'

const UP = new THREE.Vector3(0, 1, 0)
const C_FC = new THREE.Color(PROVENANCE.forecast.color)
const C_RISK = new THREE.Color(PROVENANCE.predicted_risk.color)

// Chambers the forecast floods or surcharges. Each marker appears when the
// forecast clock passes the moment that chamber is predicted to reach its
// state, so scrubbing the forecast shows where trouble starts and how it
// spreads. Violet and translucent: a forecast, never a reading.
function ChamberRisk({ world, nodes }: { world: World; nodes: NodeRisk[] }) {
  const mesh = useRef<THREE.InstancedMesh>(null!)
  const list = useMemo(
    () => nodes.map((r) => ({ r, n: world.nodes.get(r.node) })).filter((x) => !!x.n),
    [nodes, world],
  )
  const m = useMemo(() => new THREE.Matrix4(), [])
  const q = useMemo(() => new THREE.Quaternion(), [])
  const col = useMemo(() => new THREE.Color(), [])
  useFrame(({ clock }) => {
    const s = useStore.getState()
    const now = s.frames?.times[s.fstep] ?? 0
    list.forEach(({ r, n }, k) => {
      const t = r.minutes_to_critical ?? Infinity
      const on = t <= now
      const flood = r.level === 'flood' || r.level === 'flood_possible'
      const h = on ? (flood ? 14 + Math.min(40, Math.sqrt(r.flood_m3_max) * 3) : 5) : 0.001
      const w = flood ? 3.2 : 2.4
      const pulse = on && flood ? 0.85 + 0.15 * Math.sin(clock.elapsedTime * 2.4 + k) : 1
      m.compose(new THREE.Vector3(n!.x, world.Y(n!.ground) + h / 2 + 1, -n!.y), q, new THREE.Vector3(w, h, w))
      mesh.current.setMatrixAt(k, m)
      col.copy(C_FC).multiplyScalar((flood ? 1.8 : 1.1) * pulse * (0.5 + 0.5 * Math.max(r.p_flood, r.p_surcharge)))
      mesh.current.setColorAt(k, col)
    })
    mesh.current.instanceMatrix.needsUpdate = true
    if (mesh.current.instanceColor) mesh.current.instanceColor.needsUpdate = true
  })
  if (!list.length) return null
  return (
    <instancedMesh
      ref={mesh}
      args={[undefined, undefined, list.length]}
      onClick={(e) => {
        e.stopPropagation()
        if (e.instanceId != null) useStore.getState().set({ selectedNode: list[e.instanceId].r.node, selectedPipe: null })
      }}
    >
      <cylinderGeometry args={[1, 1, 1, 10, 1, false]} />
      <meshBasicMaterial transparent opacity={0.55} toneMapped={false} depthWrite={false} />
    </instancedMesh>
  )
}

// A pipe ranked by harm if blocked: hatched magenta, with its rank.
function RiskPipe({ pipe, rank, strong }: { pipe: Pipe; rank: number; strong: boolean }) {
  const q = useMemo(() => new THREE.Quaternion().setFromUnitVectors(UP, pipe.b.clone().sub(pipe.a).normalize()), [pipe])
  const tex = useMemo(() => {
    const t = hatchTexture().clone()
    t.needsUpdate = true
    t.repeat.set(2, Math.max(2, pipe.len / 6))
    return t
  }, [pipe])
  const mat = useRef<THREE.MeshBasicMaterial>(null!)
  useFrame((_, dt) => {
    tex.offset.y -= dt * 0.4
  })
  return (
    <group>
      <mesh position={pipe.mid} quaternion={q} renderOrder={6}>
        <cylinderGeometry args={[pipe.r * 1.9, pipe.r * 1.9, pipe.len, 16, 1, true]} />
        <meshBasicMaterial
          ref={mat}
          color={C_RISK.clone().multiplyScalar(strong ? 1.8 : 1.2)}
          alphaMap={tex}
          transparent
          opacity={strong ? 0.95 : 0.6}
          side={THREE.DoubleSide}
          depthWrite={false}
          toneMapped={false}
        />
      </mesh>
      {rank <= 6 && (
        <Html position={pipe.mid.clone().add(new THREE.Vector3(0, 9, 0))} center zIndexRange={[1, 0]}>
          <div className="pointer-events-none rounded bg-[#f472b6]/90 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-ink-950">
            #{rank}
          </div>
        </Html>
      )}
    </group>
  )
}

function Action({ world, rec, strong }: { world: World; rec: Recommendation; strong: boolean }) {
  const route = useMemo(() => (rec.route_xy ?? []).map(([x, y]) => fromGrid(world, x, y)), [rec, world])
  const n = rec.chamber ? world.nodes.get(rec.chamber) : null
  const at = n ? new THREE.Vector3(n.x, world.Y(n.ground) + 1, -n.y) : null
  const color = rec.status === 'refused' ? '#8a94a0' : PROVENANCE.recommended_action.color
  return (
    <group>
      {strong && route.length > 1 && <Route points={route} color={color} />}
      {at && <Beam at={at} color={color} height={strong ? 70 : 30} />}
    </group>
  )
}

export function ForecastLayer({ world }: { world: World }) {
  const sc = useStore((s) => s.scenario)
  const frames = useStore((s) => s.frames)
  const live = useStore((s) => s.liveForecast)
  const selectedRec = useStore((s) => s.selectedRec)
  const summary = frames?.source === 'live' ? live?.summary : sc?.summary
  const plan = frames?.source === 'live' ? null : sc?.plan
  if (!summary) return null
  // a scenario without its own consequence sweep shows the pipes its work list targets
  const pr =
    summary.priorities ??
    (plan?.preventive ?? []).map((r, k) => ({ conduit: r.targets[0], rank: k + 1 }))
  const recs = plan ? [...plan.preventive, ...plan.readiness, ...plan.pumps, ...plan.instruments] : []
  return (
    <group>
      <ChamberRisk world={world} nodes={summary.nodes} />
      {pr.slice(0, 12).map((p) => {
        const pipe = world.pipeById.get(p.conduit)
        return pipe ? <RiskPipe key={p.conduit} pipe={pipe} rank={p.rank} strong={p.rank <= 6} /> : null
      })}
      {recs.map((r) => (
        <Action key={r.id} world={world} rec={r} strong={selectedRec ? r.id === selectedRec : r.trigger === 'preventive' && r === plan?.preventive[0]} />
      ))}
    </group>
  )
}
