import { PerspectiveCamera } from '@react-three/drei'
import { useFrame, useThree } from '@react-three/fiber'
import { useEffect, useMemo, useRef } from 'react'
import * as THREE from 'three'
import { mergeVertices } from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import { hydroNow, useStore } from '../store'
import { useCrawlerTarget } from './crawlerTarget'
import type { Pipe } from './world'
import { crawlerState } from './shared'

const NOISE = /* glsl */ `
  float hash(vec3 p) { p = fract(p * 0.3183099 + 0.1); p *= 17.0;
    return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
  float noise(vec3 x) {
    vec3 i = floor(x); vec3 f = fract(x); f = f * f * (3.0 - 2.0 * f);
    return mix(mix(mix(hash(i), hash(i + vec3(1,0,0)), f.x),
                   mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
               mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x),
                   mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y), f.z);
  }
  float fbm(vec3 p) { float a = 0.5, s = 0.0; for (int i = 0; i < 4; i++) { s += a * noise(p); p *= 2.03; a *= 0.5; } return s; }
`

// The crawler's own lamp is the only light down there: bright close to the
// lens, falling off with distance and away from the axis of view.
const HEADLIGHT = /* glsl */ `
  float headlight(vec3 wp) {
    vec3 d = wp - cameraPosition;
    float dist = length(d);
    float cone = smoothstep(0.35, 0.95, dot(normalize(d), uView));
    return (0.12 + 1.05 * cone) / (1.0 + dist * dist * 0.42);
  }
`

const wallShader = {
  uniforms: {
    uR: { value: 0.15 },
    uWater: { value: -0.1 },
    uJoint: { value: 1.0 },
    uView: { value: new THREE.Vector3(0, 0, -1) },
    uTime: { value: 0 },
  },
  vertexShader: /* glsl */ `
    varying vec3 vW; varying vec3 vL;
    void main() {
      vL = position;
      vec4 w = modelMatrix * vec4(position, 1.0);
      vW = w.xyz;
      gl_Position = projectionMatrix * viewMatrix * w;
    }`,
  fragmentShader: /* glsl */ `
    uniform float uR; uniform float uWater; uniform float uJoint; uniform vec3 uView; uniform float uTime;
    varying vec3 vW; varying vec3 vL;
    ${NOISE}
    ${HEADLIGHT}
    void main() {
      // texture in metres: around the pipe and along it, so detail does not
      // stretch towards the vanishing point
      float ang = atan(vW.x, vW.y);
      float u = ang * uR;
      float z = vW.z;
      float n = fbm(vec3(u * 9.0, z * 6.0, 0.0));
      float fine = noise(vec3(u * 95.0, z * 95.0, 2.0));
      vec3 base = mix(vec3(0.33, 0.3, 0.26), vec3(0.56, 0.52, 0.46), n);
      base *= 0.86 + 0.24 * fine;
      // joints between pipe sections: a dark seam with a slight lip
      float fj = fract(z / uJoint);
      float gap = min(fj, 1.0 - fj) * uJoint;
      float seam = 1.0 - smoothstep(0.004, 0.018, gap);
      float lip = exp(-pow((gap - 0.03) / 0.012, 2.0));
      base *= (1.0 - 0.62 * seam) * (1.0 + 0.18 * lip);
      // the tide mark: stained where the water usually sits, greasy below it
      float h = vW.y;
      float tide = smoothstep(uWater + 0.06 * uR, uWater - 0.02 * uR, h);
      base = mix(base, base * vec3(0.5, 0.47, 0.36), tide * 0.85);
      float band = exp(-pow((h - (uWater + 0.03 * uR)) / (0.03 * uR + 0.004), 2.0));
      base = mix(base, vec3(0.24, 0.22, 0.16), band * 0.65);
      // stains running down the wall from the crown
      float stain = fbm(vec3(u * 26.0, z * 1.2, 3.0));
      base *= 0.82 + 0.3 * stain;
      float light = headlight(vW);
      vec3 col = base * light * vec3(1.0, 0.96, 0.88);
      gl_FragColor = vec4(col, 1.0);
    }`,
}

const waterShader = {
  uniforms: {
    uTime: { value: 0 },
    uFlow: { value: 0.1 },
    uView: { value: new THREE.Vector3(0, 0, -1) },
  },
  vertexShader: /* glsl */ `
    varying vec3 vW;
    void main() {
      vec4 w = modelMatrix * vec4(position, 1.0);
      vW = w.xyz;
      gl_Position = projectionMatrix * viewMatrix * w;
    }`,
  fragmentShader: /* glsl */ `
    uniform float uTime; uniform float uFlow; uniform vec3 uView;
    varying vec3 vW;
    ${NOISE}
    ${HEADLIGHT}
    void main() {
      // ripples carried downstream (towards -z) at the flow velocity
      vec3 q = vec3(vW.x * 9.0, (vW.z + uTime * uFlow) * 5.0, uTime * 0.6);
      float r = fbm(q);
      float r2 = noise(vec3(vW.x * 30.0, (vW.z + uTime * uFlow) * 22.0, uTime));
      vec3 murk = mix(vec3(0.13, 0.13, 0.09), vec3(0.24, 0.23, 0.17), r);
      float light = headlight(vW);
      // the lamp's reflection breaks up on the moving surface
      vec3 toCam = normalize(cameraPosition - vW);
      float spec = pow(max(0.0, toCam.y), 6.0) * smoothstep(0.55, 0.9, r2) * 1.8;
      vec3 col = murk * light + vec3(1.0, 0.97, 0.9) * spec * light;
      gl_FragColor = vec4(col, 0.92);
    }`,
}

function debrisHalfLength(R: number) {
  return Math.max(R * 1.3, 0.22)
}

function Debris({ R, z, severity }: { R: number; z: number; severity: number }) {
  const geo = useMemo(() => {
    // shared vertices, so the displaced surface shades smoothly
    const raw = new THREE.IcosahedronGeometry(1, 5)
    raw.deleteAttribute('normal')
    raw.deleteAttribute('uv')
    const g = mergeVertices(raw)
    const pos = g.attributes.position as THREE.BufferAttribute
    const v = new THREE.Vector3()
    const colors: number[] = []
    for (let i = 0; i < pos.count; i++) {
      v.fromBufferAttribute(pos, i)
      // lumpy, like fat and silt packed against the pipe
      const n =
        Math.sin(v.x * 5.3 + v.y * 2.9 + 1.3) * 0.09 +
        Math.sin(v.y * 9.7 + v.z * 4.1) * 0.06 +
        Math.sin(v.z * 13.3 + v.x * 7.7) * 0.04 +
        Math.sin(v.x * 23.1 - v.z * 19.7) * 0.02
      v.multiplyScalar(1 + n)
      pos.setXYZ(i, v.x, v.y, v.z)
      const shade = 0.5 + n * 1.8 + (v.y > 0.5 ? 0.15 : 0)
      colors.push(0.32 * shade, 0.28 * shade, 0.2 * shade)
    }
    g.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3))
    g.computeVertexNormals()
    return g
  }, [])
  // A blockage of fraction s leaves (1 - s) of the flow area. Drawn as a mound
  // on the invert whose height gives roughly that open area.
  const h = 2 * R * Math.min(0.92, 0.18 + 0.78 * severity)
  return (
    <mesh geometry={geo} position={[0, -R + h * 0.42, z]} scale={[R * 0.98, h * 0.55, debrisHalfLength(R)]}>
      <meshStandardMaterial vertexColors color="#8c7c5c" roughness={0.42} metalness={0.0} />
    </mesh>
  )
}

function PipeInterior({ pipe, blocked, severity }: { pipe: Pipe; blocked: boolean; severity: number }) {
  const R = Math.max(pipe.link.d / 2, 0.1)
  const L = Math.max(pipe.link.len, 2)
  const { camera, gl } = useThree()
  const wall = useRef<THREE.ShaderMaterial>(null!)
  const water = useRef<THREE.ShaderMaterial>(null!)
  const waterMesh = useRef<THREE.Mesh>(null!)
  const lamp = useRef<THREE.SpotLight>(null!)
  const target = useMemo(() => new THREE.Object3D(), [])
  const cur = useRef({ h: 0.02 * R * 2, v: 0.1, dist: 0.4, yaw: 0, pitch: -0.05 })
  const keys = useRef<Record<string, boolean>>({})
  const drag = useRef<{ x: number; y: number } | null>(null)
  const blockZ = -L * 0.56
  // the crawler stops short of a blockage, as a real one would, a couple of
  // pipe diameters back from the front of the mound
  const stop = blocked ? -blockZ - debrisHalfLength(R) - Math.max(0.3, 2.4 * R) : L - 0.25
  const wallUniforms = useMemo(() => THREE.UniformsUtils.clone(wallShader.uniforms), [])
  const waterUniforms = useMemo(() => THREE.UniformsUtils.clone(waterShader.uniforms), [])

  useEffect(() => {
    crawlerState.length = L
    crawlerState.moving = true
    cur.current.dist = 0.4
    const el = gl.domElement
    const down = (e: PointerEvent) => { drag.current = { x: e.clientX, y: e.clientY } }
    const move = (e: PointerEvent) => {
      if (!drag.current) return
      cur.current.yaw -= (e.clientX - drag.current.x) * 0.004
      cur.current.pitch -= (e.clientY - drag.current.y) * 0.004
      cur.current.yaw = Math.max(-1.3, Math.min(1.3, cur.current.yaw))
      cur.current.pitch = Math.max(-0.8, Math.min(0.8, cur.current.pitch))
      drag.current = { x: e.clientX, y: e.clientY }
    }
    const up = () => { drag.current = null }
    const wheel = (e: WheelEvent) => {
      e.preventDefault()
      cur.current.dist = Math.max(0.2, Math.min(stop, cur.current.dist - e.deltaY * 0.004))
    }
    const active = () => useStore.getState().view === 'crawler'
    const kd = (e: KeyboardEvent) => {
      if (!active()) return
      keys.current[e.key] = true
      if (e.key === ' ') { crawlerState.moving = !crawlerState.moving; e.preventDefault() }
    }
    const ku = (e: KeyboardEvent) => { keys.current[e.key] = false }
    el.addEventListener('pointerdown', down)
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    el.addEventListener('wheel', wheel, { passive: false })
    window.addEventListener('keydown', kd)
    window.addEventListener('keyup', ku)
    return () => {
      el.removeEventListener('pointerdown', down)
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      el.removeEventListener('wheel', wheel)
      window.removeEventListener('keydown', kd)
      window.removeEventListener('keyup', ku)
    }
  }, [gl, L, stop])

  useFrame(({ clock }, dtRaw) => {
    const dt = Math.min(dtRaw, 0.05)
    const t = hydroNow()
    crawlerState.source = t?.kind ?? 'simulated_current'
    crawlerState.label = t?.label ?? ''
    const d = 2 * R
    let h = 0.012 * d
    let Q = 0
    if (t) {
      const du = pipe.usIndex >= 0 ? t.depth[pipe.usIndex] : 0
      const dd = pipe.dsIndex >= 0 ? t.depth[pipe.dsIndex] : 0
      h = Math.max(0.012 * d, Math.min(0.94 * d, (du + dd) / 2))
      Q = pipe.flowIndex >= 0 ? t.flow[pipe.flowIndex] : 0
    }
    const c = cur.current
    const a = 1 - Math.exp(-dt * 4)
    c.h += (h - c.h) * a
    const wetArea = Math.max(1e-4, segmentArea(R, c.h))
    const vel = Q / wetArea
    c.v += (vel - c.v) * a

    // crawl forward at a real crawler's pace, stopping short of a blockage
    const k = keys.current
    let speed = crawlerState.moving ? 0.28 : 0
    if (k.w || k.ArrowUp) speed = 0.9
    if (k.s || k.ArrowDown) speed = -0.9
    c.dist = Math.max(0.2, Math.min(stop, c.dist + speed * dt))
    if (c.dist >= stop - 1e-3 && crawlerState.moving && speed > 0) crawlerState.moving = false

    const waterY = -R + c.h
    const camY = Math.max(-R * 0.3, waterY + R * 0.12)
    camera.position.set(0, Math.min(camY, R * 0.6), -c.dist)
    const dir = new THREE.Vector3(
      -Math.sin(c.yaw) * Math.cos(c.pitch),
      Math.sin(c.pitch),
      -Math.cos(c.yaw) * Math.cos(c.pitch),
    )
    camera.lookAt(camera.position.clone().add(dir))
    lamp.current.position.copy(camera.position)
    target.position.copy(camera.position).add(dir)
    lamp.current.target = target

    wall.current.uniforms.uWater.value = waterY
    wall.current.uniforms.uR.value = R
    wall.current.uniforms.uView.value.copy(dir)
    water.current.uniforms.uTime.value = clock.elapsedTime
    water.current.uniforms.uFlow.value = c.v
    water.current.uniforms.uView.value.copy(dir)

    const w = 2 * Math.sqrt(Math.max(0, R * R - waterY * waterY))
    waterMesh.current.position.y = waterY
    waterMesh.current.scale.set(Math.max(w, 0.001), 1, 1)

    crawlerState.distance = c.dist
    crawlerState.water = c.h
    crawlerState.velocity = c.v
    crawlerState.yaw = c.yaw
    crawlerState.pitch = c.pitch
  })

  return (
    <group>
      <ambientLight intensity={0.04} />
      <spotLight ref={lamp} angle={0.9} penumbra={0.8} intensity={2.2} distance={10} decay={1.4} color="#fff1dc" />
      <primitive object={target} />
      {/* the pipe wall, seen from inside */}
      <mesh rotation={[Math.PI / 2, 0, 0]} position={[0, 0, -L / 2]}>
        <cylinderGeometry args={[R, R, L, 64, Math.ceil(L * 6), true]} />
        <shaderMaterial ref={wall} side={THREE.BackSide} uniforms={wallUniforms} {...shaderOf(wallShader)} />
      </mesh>
      {/* the water surface, a chord across the pipe */}
      <mesh ref={waterMesh} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0, -L / 2]}>
        <planeGeometry args={[1, L, 1, 1]} />
        <shaderMaterial ref={water} transparent uniforms={waterUniforms} {...shaderOf(waterShader)} />
      </mesh>
      {/* the next chamber: a lit opening at the far end */}
      <mesh position={[0, 0, -L - 0.05]}>
        <circleGeometry args={[R * 0.98, 40]} />
        <meshBasicMaterial color="#1c2530" />
      </mesh>
      {blocked && <Debris R={R} z={blockZ} severity={severity} />}
    </group>
  )
}

function shaderOf(s: { vertexShader: string; fragmentShader: string }) {
  return { vertexShader: s.vertexShader, fragmentShader: s.fragmentShader }
}

// Wetted cross-section of a circular pipe of radius R running at depth h.
function segmentArea(R: number, h: number) {
  const hh = Math.max(0, Math.min(2 * R, h))
  const th = 2 * Math.acos((R - hh) / R)
  return 0.5 * R * R * (th - Math.sin(th))
}

// The crawler's own scene, drawn in the one canvas the console keeps. It has
// its own camera: a wide lens at true scale, a few centimetres from the wall.
export function CrawlerScene() {
  const { pipe, blocked, severity } = useCrawlerTarget()
  if (!pipe) return null
  return (
    <>
      <color attach="background" args={['#020203']} />
      <fog attach="fog" args={['#020203', 0.5, Math.min(18, pipe.link.len + 2)]} />
      <PerspectiveCamera makeDefault fov={78} near={0.005} far={60} position={[0, 0, 0]} />
      <PipeInterior key={pipe.id} pipe={pipe} blocked={blocked} severity={severity} />
    </>
  )
}
