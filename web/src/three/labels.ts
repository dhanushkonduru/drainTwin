import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'

// Labels are ordinary DOM laid over the canvas. The DOM side decides what they
// say and registers each element with a point in the world; the scene moves
// them to where that point lands on screen every frame. Keeping React out of
// the per-frame work is what lets a dozen labels follow a moving camera.
export const anchors = new Map<string, THREE.Vector3>()
export const elements = new Map<string, HTMLElement>()

const v = new THREE.Vector3()

interface Placed {
  el: HTMLElement
  x: number
  y: number // bottom edge, where the label points
  w: number
  h: number
}

export function LabelProjector() {
  useFrame(({ camera, size }) => {
    const placed: Placed[] = []
    for (const [id, el] of elements) {
      const p = anchors.get(id)
      if (!p) {
        el.style.visibility = 'hidden'
        continue
      }
      v.copy(p).project(camera)
      const onScreen = v.z > -1 && v.z < 1 && Math.abs(v.x) < 1.1 && Math.abs(v.y) < 1.1
      if (!onScreen) {
        el.style.visibility = 'hidden'
        continue
      }
      placed.push({
        el,
        x: ((v.x + 1) / 2) * size.width,
        y: ((1 - v.y) / 2) * size.height,
        w: el.offsetWidth,
        h: el.offsetHeight,
      })
    }
    // Nearest the bottom of the screen is placed first; anything that would
    // sit on top of a placed label moves up until it clears it.
    placed.sort((a, b) => b.y - a.y)
    for (let i = 0; i < placed.length; i++) {
      const a = placed[i]
      for (let pass = 0; pass < 4; pass++) {
        let moved = false
        for (let j = 0; j < i; j++) {
          const b = placed[j]
          const overlapX = Math.abs(a.x - b.x) < (a.w + b.w) / 2 + 6
          const overlapY = a.y > b.y - b.h - 4 && a.y - a.h < b.y + 4
          if (overlapX && overlapY) {
            a.y = b.y - b.h - 6
            moved = true
          }
        }
        if (!moved) break
      }
      a.el.style.transform = `translate3d(${a.x.toFixed(1)}px, ${a.y.toFixed(1)}px, 0) translate(-50%, -100%)`
      a.el.style.visibility = 'visible'
    }
  })
  return null
}
