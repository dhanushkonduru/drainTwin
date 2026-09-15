import { useMemo } from 'react'
import * as THREE from 'three'
import type { World } from './world'

// The city the sewer sits under: streets on the surface, the rest of the
// network as fine lines, every manhole as a point. None of it changes while
// the feed plays, so it is built once.
export function City({ world }: { world: World }) {
  const { minor, major, rest, chambers } = useMemo(() => {
    const geo = (arr: Float32Array) => {
      const g = new THREE.BufferGeometry()
      g.setAttribute('position', new THREE.BufferAttribute(arr, 3))
      return g
    }
    return {
      minor: geo(world.streets.minor),
      major: geo(world.streets.major),
      rest: geo(world.rest.positions),
      chambers: geo(world.chambers),
    }
  }, [world])

  return (
    <group>
      <lineSegments geometry={minor} renderOrder={1}>
        <lineBasicMaterial color="#1f2b37" transparent opacity={0.9} depthWrite={false} />
      </lineSegments>
      <lineSegments geometry={major} renderOrder={1}>
        <lineBasicMaterial color="#34475a" transparent opacity={0.95} depthWrite={false} />
      </lineSegments>
      <lineSegments geometry={rest}>
        <lineBasicMaterial color="#27404d" transparent opacity={0.75} />
      </lineSegments>
      <points geometry={chambers}>
        <pointsMaterial color="#3d5263" size={2.2} sizeAttenuation={false} transparent opacity={0.7} />
      </points>
    </group>
  )
}
