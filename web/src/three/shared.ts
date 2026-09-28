import { useMemo } from 'react'
import * as THREE from 'three'
import type { SceneData } from '../lib/types'
import { useStore } from '../store'
import { bindFeed, buildWorld, type World } from './world'

// Handles shared between the canvases and the DOM around them. They live here
// rather than beside the components so those files export only components.

// the DOM's way of moving the overview camera
export const cameraApi: {
  frame: (name: string) => void
  incident: () => void
  pose: () => [number[], number[]] | null
  goto: (pos: number[], target: number[]) => void
  focus: (points: THREE.Vector3[]) => void
} = {
  frame: () => {},
  incident: () => {},
  pose: () => null,
  goto: () => {},
  focus: () => {},
}

// what the crawler HUD reads, written by the crawler scene every frame
export const crawlerState = {
  distance: 0,
  length: 1,
  water: 0,
  velocity: 0,
  moving: true,
  yaw: 0,
  pitch: 0,
  source: 'simulated_current' as 'simulated_current' | 'forecast',
  label: '',
}

const C_OK = new THREE.Color('#45d0f0')
const C_WARN = new THREE.Color('#f5b544')
const C_BAD = new THREE.Color('#ff5a3c')

// teal inside the noise, amber past two sigma, red past four
export function residualColor(z: number, out = new THREE.Color()) {
  const a = Math.abs(z)
  if (!Number.isFinite(a)) return out.set('#5f6c7a')
  if (a < 2) return out.copy(C_OK).lerp(C_WARN, Math.max(0, (a - 1) / 1))
  return out.copy(C_WARN).lerp(C_BAD, Math.min(1, (a - 2) / 2))
}

// The world is derived from the scene once and re-bound when the feed changes.
const worlds = new WeakMap<SceneData, World>()
function worldFor(scene: SceneData) {
  let w = worlds.get(scene)
  if (!w) {
    w = buildWorld(scene)
    worlds.set(scene, w)
  }
  return w
}

export function useWorld(): World | null {
  const scene = useStore((s) => s.scene)
  const meta = useStore((s) => s.meta)
  return useMemo(() => {
    if (!scene) return null
    const w = worldFor(scene)
    if (meta) bindFeed(w, meta)
    return w
  }, [scene, meta])
}

// Meshes a controller ray or a pointer can pick, registered by the layers
// that draw them. The XR adapter raycasts against these.
export const pickables: {
  pipes: THREE.InstancedMesh | null
  pipeIds: string[]
  chambers: THREE.InstancedMesh | null
  chamberIds: string[]
} = { pipes: null, pipeIds: [], chambers: null, chamberIds: [] }

// the group everything in the overview hangs from, so the XR adapter can
// shrink the city onto a table or blow one pipe up around the viewer
export const xrRoot: { current: THREE.Group | null } = { current: null }

// A diagonal stripe texture, the one visual device reserved for predicted
// risk so it never reads as a measured or confirmed state.
let hatch: THREE.CanvasTexture | null = null
export function hatchTexture() {
  if (hatch) return hatch
  const c = document.createElement('canvas')
  c.width = c.height = 64
  const g = c.getContext('2d')!
  g.clearRect(0, 0, 64, 64)
  g.strokeStyle = '#ffffff'
  g.lineWidth = 9
  for (let k = -64; k < 128; k += 22) {
    g.beginPath()
    g.moveTo(k, 0)
    g.lineTo(k + 64, 64)
    g.stroke()
  }
  hatch = new THREE.CanvasTexture(c)
  hatch.wrapS = hatch.wrapT = THREE.RepeatWrapping
  hatch.repeat.set(1, 6)
  return hatch
}
