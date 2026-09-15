import * as THREE from 'three'
import type { FeedMeta, SceneData, SceneLink, SceneNode } from '../lib/types'

// Height is stretched so a sewer falling a few metres over a kilometre reads
// as falling at all. Pipes are fattened so a 250 mm pipe is visible from a
// street's width away. Both are drawing choices, stated in the legend.
export const VZ = 2.5
export const RSCALE = 3.2

export interface Pipe {
  id: string
  link: SceneLink
  a: THREE.Vector3
  b: THREE.Vector3
  mid: THREE.Vector3
  len: number // drawn length, world units
  r: number // drawn radius
  usIndex: number // index into the feed's chamber depths, -1 if unrecorded
  dsIndex: number
  flowIndex: number // index into the feed's pipe flows
}

export interface SensorPin {
  index: number // position in the feed's channel list
  channel: string
  label: string
  kind: 'level' | 'flow'
  base: THREE.Vector3 // invert
  top: THREE.Vector3 // ground
  depth: number // chamber depth, m
}

export interface World {
  origin: [number, number]
  zRef: number
  Y: (elev: number) => number
  nodes: Map<string, SceneNode>
  pos: (id: string) => THREE.Vector3 | null
  groundAt: (x: number, y: number) => number
  streets: { minor: Float32Array; major: Float32Array }
  rest: { positions: Float32Array; ids: string[] }
  chambers: Float32Array
  studied: Pipe[]
  pipeById: Map<string, Pipe>
  floorY: number
  views: Record<string, THREE.Box3>
}

const MAJOR = new Set(['motorway', 'trunk', 'primary', 'secondary', 'tertiary'])

export function buildWorld(scene: SceneData): World {
  const nodes = new Map(scene.nodes.map((n) => [n.id, n]))
  const studiedInverts = scene.nodes.filter((n) => n.studied).map((n) => n.invert)
  const zRef = studiedInverts.reduce((a, b) => a + b, 0) / Math.max(studiedInverts.length, 1)
  const Y = (e: number) => (e - zRef) * VZ

  // Ground level anywhere, from the nearest few manholes. A coarse grid keeps
  // the lookup cheap for eight thousand street vertices.
  const cell = 120
  const grid = new Map<string, SceneNode[]>()
  for (const n of scene.nodes) {
    if (!Number.isFinite(n.ground)) continue
    const k = `${Math.floor(n.x / cell)},${Math.floor(n.y / cell)}`
    const list = grid.get(k)
    if (list) list.push(n)
    else grid.set(k, [n])
  }
  const fallback = scene.nodes.reduce((a, n) => a + n.ground, 0) / scene.nodes.length
  const groundAt = (x: number, y: number) => {
    const cx = Math.floor(x / cell)
    const cy = Math.floor(y / cell)
    let wsum = 0
    let vsum = 0
    for (let r = 1; r <= 3 && wsum === 0; r++) {
      for (let i = cx - r; i <= cx + r; i++) {
        for (let j = cy - r; j <= cy + r; j++) {
          const list = grid.get(`${i},${j}`)
          if (!list) continue
          for (const n of list) {
            const d2 = (n.x - x) ** 2 + (n.y - y) ** 2 + 25
            const w = 1 / d2
            wsum += w
            vsum += w * n.ground
          }
        }
      }
    }
    return wsum > 0 ? vsum / wsum : fallback
  }

  const pos = (id: string) => {
    const n = nodes.get(id)
    return n ? new THREE.Vector3(n.x, Y(n.invert), -n.y) : null
  }

  // streets, draped on the ground a little above it
  const minor: number[] = []
  const major: number[] = []
  for (const [x1, y1, x2, y2, cls] of scene.roads) {
    const g1 = Y(groundAt(x1, y1)) + 1.2
    const g2 = Y(groundAt(x2, y2)) + 1.2
    ;(MAJOR.has(cls) ? major : minor).push(x1, g1, -y1, x2, g2, -y2)
  }

  const rest: number[] = []
  const restIds: string[] = []
  const studied: Pipe[] = []
  const pipeById = new Map<string, Pipe>()
  for (const l of scene.links) {
    const a = pos(l.us)
    const b = pos(l.ds)
    if (!a || !b) continue
    const len = a.distanceTo(b)
    if (len < 0.3) continue
    if (l.studied) {
      const r = Math.max(l.d / 2, 0.15) * RSCALE
      const p: Pipe = {
        id: l.id, link: l, a, b, len, r,
        mid: a.clone().add(b).multiplyScalar(0.5),
        usIndex: -1, dsIndex: -1, flowIndex: -1,
      }
      studied.push(p)
      pipeById.set(l.id, p)
    } else {
      rest.push(a.x, a.y, a.z, b.x, b.y, b.z)
      restIds.push(l.id)
    }
  }

  const ch: number[] = []
  for (const n of scene.nodes) {
    if (n.kind === 'OUTFALL') continue
    ch.push(n.x, Y(n.ground) + 0.6, -n.y)
  }

  const floorY = Y(Math.min(...scene.nodes.map((n) => n.invert))) - 12

  const views: Record<string, THREE.Box3> = {}
  for (const [name, v] of Object.entries(scene.views)) {
    const half = Math.max(v.w, 200) / 2
    views[name] = new THREE.Box3(
      new THREE.Vector3(v.x - half, Y(zRef) - 20, -v.y - half * 0.6),
      new THREE.Vector3(v.x + half, Y(zRef) + 20, -v.y + half * 0.6),
    )
  }

  return {
    origin: scene.origin,
    zRef,
    Y,
    nodes,
    pos,
    groundAt,
    streets: { minor: new Float32Array(minor), major: new Float32Array(major) },
    rest: { positions: new Float32Array(rest), ids: restIds },
    chambers: new Float32Array(ch),
    studied,
    pipeById,
    floorY,
    views,
  }
}

// Tie the feed's arrays (depth per chamber, flow per pipe) to the drawn pipes.
export function bindFeed(world: World, meta: FeedMeta) {
  const nodeIdx = new Map(meta.nodes.map((n, i) => [n, i]))
  const flowIdx = new Map(meta.conduits.map((c, i) => [c, i]))
  for (const p of world.studied) {
    p.usIndex = nodeIdx.get(p.link.us) ?? -1
    p.dsIndex = nodeIdx.get(p.link.ds) ?? -1
    p.flowIndex = flowIdx.get(p.id) ?? -1
  }
}

export function sensorPins(world: World, meta: FeedMeta): SensorPin[] {
  const out: SensorPin[] = []
  meta.sensors.forEach((s, index) => {
    const n = world.nodes.get(s.node)
    if (!n) return
    out.push({
      index,
      channel: s.channel,
      label: s.label,
      kind: s.kind,
      base: new THREE.Vector3(n.x, world.Y(n.invert), -n.y),
      top: new THREE.Vector3(n.x, world.Y(n.ground), -n.y),
      depth: Math.max(n.depth, 1),
    })
  })
  return out
}

// A point given in the site's national grid, as the engine reports routes.
export function fromGrid(world: World, x: number, y: number) {
  const lx = x - world.origin[0]
  const ly = y - world.origin[1]
  return new THREE.Vector3(lx, world.Y(world.groundAt(lx, ly)) + 2.5, -ly)
}

export function boxAround(points: THREE.Vector3[], pad = 60) {
  const box = new THREE.Box3().setFromPoints(points)
  box.expandByVector(new THREE.Vector3(pad, pad * 0.4, pad))
  return box
}
