import { useMemo } from 'react'
import * as THREE from 'three'
import { VZ, type World } from './world'

// The ground surface, interpolated from every manhole's cover level, drawn as
// faint contour lines one metre apart. Runoff goes downhill, so the lie of the
// land is half of why the sewer runs where it does.
const vertex = /* glsl */ `
  varying vec3 vW;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vW = w.xyz;
    gl_Position = projectionMatrix * viewMatrix * w;
  }`

const fragment = /* glsl */ `
  uniform float uVZ; uniform float uRef; uniform vec3 uCenter; uniform float uFade;
  varying vec3 vW;
  void main() {
    float elev = vW.y / uVZ + uRef;
    float f = abs(fract(elev) - 0.5);
    float line = 1.0 - smoothstep(0.0, fwidth(elev) * 1.2, 0.5 - f);
    float major = 1.0 - smoothstep(0.0, fwidth(elev / 5.0) * 1.2, 0.5 - abs(fract(elev / 5.0) - 0.5));
    float d = length(vW.xz - uCenter.xz);
    float fade = 1.0 - smoothstep(uFade * 0.35, uFade, d);
    vec3 col = mix(vec3(0.16, 0.24, 0.3), vec3(0.3, 0.44, 0.52), major);
    float a = (0.035 + 0.22 * line + 0.2 * major) * fade;
    gl_FragColor = vec4(col, a);
  }`

export function Terrain({ world }: { world: World }) {
  const { geometry, uniforms } = useMemo(() => {
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity
    for (const n of world.nodes.values()) {
      minX = Math.min(minX, n.x); maxX = Math.max(maxX, n.x)
      minY = Math.min(minY, n.y); maxY = Math.max(maxY, n.y)
    }
    const pad = 300
    minX -= pad; maxX += pad; minY -= pad; maxY += pad
    const step = 30
    const nx = Math.ceil((maxX - minX) / step)
    const ny = Math.ceil((maxY - minY) / step)
    const g = new THREE.PlaneGeometry(maxX - minX, maxY - minY, nx, ny)
    g.rotateX(-Math.PI / 2)
    g.translate((minX + maxX) / 2, 0, -(minY + maxY) / 2)
    const pos = g.attributes.position as THREE.BufferAttribute
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i)
      const y = -pos.getZ(i)
      pos.setY(i, world.Y(world.groundAt(x, y)) + 0.4)
    }
    g.computeVertexNormals()
    const cx = (minX + maxX) / 2
    const cy = (minY + maxY) / 2
    return {
      geometry: g,
      uniforms: {
        uVZ: { value: VZ },
        uRef: { value: world.zRef },
        uCenter: { value: new THREE.Vector3(cx, 0, -cy) },
        uFade: { value: Math.max(maxX - minX, maxY - minY) * 0.62 },
      },
    }
  }, [world])

  return (
    <mesh geometry={geometry} renderOrder={0}>
      <shaderMaterial
        vertexShader={vertex}
        fragmentShader={fragment}
        uniforms={uniforms}
        transparent
        depthWrite={false}
        side={THREE.DoubleSide}
      />
    </mesh>
  )
}

// Every studied manhole as a shaft from the street down to its pipes.
export function Shafts({ world }: { world: World }) {
  const geometry = useMemo(() => {
    const seen = new Set<string>()
    const pts: number[] = []
    for (const p of world.studied) {
      for (const id of [p.link.us, p.link.ds]) {
        if (seen.has(id)) continue
        seen.add(id)
        const n = world.nodes.get(id)
        if (!n) continue
        pts.push(n.x, world.Y(n.invert), -n.y, n.x, world.Y(n.ground) + 0.6, -n.y)
      }
    }
    const g = new THREE.BufferGeometry()
    g.setAttribute('position', new THREE.Float32BufferAttribute(pts, 3))
    return g
  }, [world])
  return (
    <lineSegments geometry={geometry}>
      <lineBasicMaterial color="#4f6b7d" transparent opacity={0.55} />
    </lineSegments>
  )
}
