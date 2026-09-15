import { useMemo } from 'react'
import * as THREE from 'three'
import type { SceneData } from '../lib/types'
import { useStore } from '../store'
import { bindFeed, buildWorld, type World } from './world'

// Handles shared between the canvases and the DOM around them. They live here
// rather than beside the components so those files export only components.

// the DOM's way of moving the overview camera
export const cameraApi: { frame: (name: string) => void; incident: () => void } = {
  frame: () => {},
  incident: () => {},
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
