import { type ThreeEvent } from '@react-three/fiber'
import { useEffect, useMemo, useRef } from 'react'
import * as THREE from 'three'
import { useStore } from '../store'
import { pickables } from './shared'
import type { World } from './world'

const C_BASE = new THREE.Color('#2b3947')
const C_SEL = new THREE.Color('#ffffff')

// Every manhole in the network as a small cap at cover level, so a chamber
// can be picked in the scene as a pipe can.
export function Chambers({ world }: { world: World }) {
  const mesh = useRef<THREE.InstancedMesh>(null!)
  const selected = useStore((s) => s.selectedNode)
  const list = useMemo(
    () => [...world.nodes.values()].filter((n) => n.kind !== 'OUTFALL' && Number.isFinite(n.ground)),
    [world],
  )

  useEffect(() => {
    const m = new THREE.Matrix4()
    const q = new THREE.Quaternion()
    list.forEach((n, k) => {
      m.compose(new THREE.Vector3(n.x, world.Y(n.ground) + 0.9, -n.y), q, new THREE.Vector3(2.2, 0.5, 2.2))
      mesh.current.setMatrixAt(k, m)
    })
    mesh.current.instanceMatrix.needsUpdate = true
    mesh.current.computeBoundingSphere()
    pickables.chambers = mesh.current
    pickables.chamberIds = list.map((n) => n.id)
    return () => {
      pickables.chambers = null
    }
  }, [list, world])

  useEffect(() => {
    list.forEach((n, k) => mesh.current.setColorAt(k, n.id === selected ? C_SEL : C_BASE))
    if (mesh.current.instanceColor) mesh.current.instanceColor.needsUpdate = true
  }, [list, selected])

  const onClick = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation()
    if (e.delta > 4 || e.instanceId == null) return
    const id = list[e.instanceId]?.id
    useStore.getState().set({ selectedNode: id ?? null, selectedPipe: null })
  }

  return (
    <instancedMesh
      ref={mesh}
      args={[undefined, undefined, list.length]}
      onClick={onClick}
      onPointerOver={() => (document.body.style.cursor = 'pointer')}
      onPointerOut={() => (document.body.style.cursor = '')}
    >
      <cylinderGeometry args={[1, 1, 1, 12]} />
      <meshStandardMaterial roughness={0.6} metalness={0.3} />
    </instancedMesh>
  )
}
