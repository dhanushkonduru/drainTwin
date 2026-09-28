import { Html } from '@react-three/drei'
import { useMemo } from 'react'
import * as THREE from 'three'
import { useStore } from '../store'
import { Glow } from './Incident'
import type { World } from './world'

const UP = new THREE.Vector3(0, 1, 0)

// Where each other operator in the room is looking from, what they have
// picked, and the notes left on assets. Their camera is a small cone in
// their colour pointing at what they are looking at.
function Peer({ world, p }: { world: World; p: ReturnType<typeof useStore.getState>['peers'][number] }) {
  const pose = useMemo(() => {
    if (!p.camera || !p.target) return null
    const at = new THREE.Vector3(...p.camera)
    const dir = new THREE.Vector3(...p.target).sub(at).normalize()
    return { at, q: new THREE.Quaternion().setFromUnitVectors(UP, dir.clone().negate()) }
  }, [p.camera, p.target])
  const pipe = p.selected && !p.selected.startsWith('chamber:') ? world.pipeById.get(p.selected) : undefined
  const color = p.color ?? '#f59e0b'
  return (
    <group>
      {pose && (
        <group position={pose.at} quaternion={pose.q}>
          <mesh>
            <coneGeometry args={[14, 30, 4, 1, true]} />
            <meshBasicMaterial color={color} wireframe toneMapped={false} />
          </mesh>
          <Html center position={[0, 0, 0]} zIndexRange={[2, 0]}>
            <div className="pointer-events-none whitespace-nowrap rounded px-1.5 py-0.5 font-mono text-[10px] text-ink-950" style={{ background: color }}>
              {p.name}
            </div>
          </Html>
        </group>
      )}
      {pipe && <Glow pipe={pipe} color={color} strength={0.5} pulse={false} />}
    </group>
  )
}

function NotePins({ world }: { world: World }) {
  const notes = useStore((s) => s.notes)
  const pins = useMemo(() => {
    const by = new Map<string, number>()
    for (const n of notes) by.set(n.asset, (by.get(n.asset) ?? 0) + 1)
    const out: { asset: string; at: THREE.Vector3; count: number }[] = []
    for (const [asset, count] of by) {
      const [kind, id] = asset.split(':')
      let at: THREE.Vector3 | null = null
      if (kind === 'pipe') at = world.pipeById.get(id)?.mid.clone() ?? null
      else if (kind === 'chamber') {
        const n = world.nodes.get(id)
        at = n ? new THREE.Vector3(n.x, world.Y(n.ground), -n.y) : null
      }
      if (at) out.push({ asset, at: at.add(new THREE.Vector3(0, 16, 0)), count })
    }
    return out
  }, [notes, world])
  return (
    <group>
      {pins.map((p) => (
        <Html key={p.asset} position={p.at} center zIndexRange={[2, 0]}>
          <button
            type="button"
            onClick={() => {
              const [kind, id] = p.asset.split(':')
              useStore.getState().set(kind === 'pipe' ? { selectedPipe: id, selectedNode: null } : { selectedNode: id, selectedPipe: null })
            }}
            className="rounded-full border border-white/40 bg-ink-900/90 px-1.5 py-0.5 font-mono text-[10px] text-fg"
            title="notes left in this room"
          >
            ✎ {p.count}
          </button>
        </Html>
      ))}
    </group>
  )
}

export function PresenceLayer({ world }: { world: World }) {
  const peers = useStore((s) => s.peers)
  return (
    <group>
      {peers.map((p) => (
        <Peer key={p.user} world={world} p={p} />
      ))}
      <NotePins world={world} />
    </group>
  )
}
