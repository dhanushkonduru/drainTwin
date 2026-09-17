import { useFrame } from '@react-three/fiber'
import { useMemo, useRef } from 'react'
import * as THREE from 'three'
import { useStore } from '../store'
import { residualColor } from './shared'
import { VZ, type SensorPin } from './world'

function Instrument({ pin }: { pin: SensorPin }) {
  const index = pin.index
  const level = useRef<THREE.Mesh>(null!)
  const ring = useRef<THREE.Mesh>(null!)
  const halo = useRef<THREE.Mesh>(null!)
  const haloMat = useRef<THREE.MeshBasicMaterial>(null!)
  const levelMat = useRef<THREE.MeshBasicMaterial>(null!)
  const cur = useRef({ obs: 0, twin: 0, z: 0 })
  const selected = useStore((s) => s.selectedSensor === pin.channel)
  const height = (pin.top.y - pin.base.y) || pin.depth * VZ
  const col = useMemo(() => new THREE.Color(), [])

  useFrame((state, dtRaw) => {
    const dt = Math.min(dtRaw, 0.05)
    const t = useStore.getState().latest
    const o = t?.observed[index]
    const tw = t?.twin[index] ?? 0
    const z = t?.z[index] ?? 0
    const a = 1 - Math.exp(-dt * 7)
    const c = cur.current
    const obs = o == null ? NaN : o
    c.obs += ((Number.isFinite(obs) ? obs : 0) - c.obs) * a
    c.twin += (tw - c.twin) * a
    c.z += (z - c.z) * a

    if (pin.kind === 'level') {
      const h = Math.max(0.05, Math.min(height, c.obs * VZ))
      level.current.scale.set(1, h, 1)
      level.current.position.y = pin.base.y + h / 2
      level.current.visible = Number.isFinite(obs)
      ring.current.position.y = pin.base.y + Math.max(0.05, Math.min(height, c.twin * VZ))
    }
    residualColor(Number.isFinite(obs) || pin.kind === 'flow' ? c.z : NaN, col)
    levelMat.current?.color.copy(col).multiplyScalar(1.6)
    haloMat.current.color.copy(col).multiplyScalar(1.4)
    const az = Math.abs(c.z)
    const pulse = az > 2 ? 0.5 + 0.5 * Math.sin(state.clock.elapsedTime * (2 + az)) : 0
    const s = 5 + Math.min(az, 8) * 1.6 + pulse * 3
    halo.current.scale.set(s, s, s)
    haloMat.current.opacity = Math.min(0.85, 0.22 + az * 0.08) * (0.75 + 0.25 * pulse)
  })

  const hovered = useStore((s) => s.hoverSensor === pin.channel)
  const onEnter = () => useStore.getState().set({ hoverSensor: pin.channel })
  const onLeave = () => useStore.getState().set({ hoverSensor: null })
  const onClick = () =>
    useStore.getState().set({ selectedSensor: selected ? null : pin.channel })

  return (
    <group>
      {/* the chamber, drawn to its real depth */}
      <mesh
        position={[pin.base.x, pin.base.y + height / 2, pin.base.z]}
        onPointerEnter={onEnter}
        onPointerLeave={onLeave}
        onClick={onClick}
      >
        <cylinderGeometry args={[2.6, 2.6, height, 20, 1, true]} />
        <meshStandardMaterial
          color={selected ? '#ffffff' : '#9fb6c8'}
          transparent
          opacity={selected || hovered ? 0.3 : 0.13}
          side={THREE.DoubleSide}
          depthWrite={false}
        />
      </mesh>
      {pin.kind === 'level' && (
        <>
          <mesh ref={level} position={[pin.base.x, pin.base.y, pin.base.z]}>
            <cylinderGeometry args={[1.8, 1.8, 1, 18]} />
            <meshBasicMaterial ref={levelMat} toneMapped={false} />
          </mesh>
          <mesh ref={ring} position={[pin.base.x, pin.base.y, pin.base.z]} rotation={[Math.PI / 2, 0, 0]}>
            <torusGeometry args={[2.9, 0.22, 8, 32]} />
            <meshBasicMaterial color={[2.2, 2.2, 2.2]} toneMapped={false} />
          </mesh>
        </>
      )}
      <mesh ref={halo} position={[pin.top.x, pin.top.y + 1.4, pin.top.z]} rotation={[-Math.PI / 2, 0, 0]}>
        <ringGeometry args={[0.82, 1, 48]} />
        <meshBasicMaterial ref={haloMat} transparent toneMapped={false} depthWrite={false} />
      </mesh>
      <mesh position={[pin.top.x, pin.top.y + 1.3, pin.top.z]} rotation={[-Math.PI / 2, 0, 0]}>
        <circleGeometry args={[1.6, 20]} />
        <meshBasicMaterial color="#cfe7f2" />
      </mesh>
    </group>
  )
}

export function Sensors({ pins }: { pins: SensorPin[] }) {
  return (
    <group>
      {pins.map((p) => (
        <Instrument key={p.channel} pin={p} />
      ))}
    </group>
  )
}
