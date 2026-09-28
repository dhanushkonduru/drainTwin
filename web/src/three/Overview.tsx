import { CameraControls, Grid, PerspectiveCamera } from '@react-three/drei'
import { Canvas } from '@react-three/fiber'
import { Bloom, EffectComposer, Vignette } from '@react-three/postprocessing'
import { useEffect, useMemo, useRef, useState } from 'react'
import * as THREE from 'three'
import { useStore } from '../store'
import { XRBridge } from '../xr/XRBridge'
import { Chambers } from './Chambers'
import { City } from './City'
import { CrawlerScene } from './Crawler'
import { ForecastLayer } from './ForecastLayer'
import { IncidentLayer } from './Incident'
import { LabelProjector } from './labels'
import { Pipes } from './Pipes'
import { PresenceLayer } from './Presence'
import { Sensors } from './Sensors'
import { Shafts, Terrain } from './Terrain'
import { cameraApi, useWorld, xrRoot } from './shared'
import { boxAround, sensorPins, type World } from './world'

const BG = '#05070a'

function Director({ world }: { world: World }) {
  const controls = useRef<CameraControls>(null!)
  const incident = useStore((s) => s.incident)
  const follow = useStore((s) => s.follow)
  const truth = useStore((s) => s.truth)
  const revealed = useStore((s) => s.revealed)
  const feed = useStore((s) => s.feed)
  const fault = useStore((s) => s.fault)
  const selectedSensor = useStore((s) => s.selectedSensor)
  const meta = useStore((s) => s.meta)

  // Fit a box at a map-like three-quarter angle rather than straight down,
  // so the depth of the sewer under the streets is visible.
  const fitBox = (box: THREE.Box3, smooth = true) => {
    const c = controls.current
    if (!c) return
    const center = box.getCenter(new THREE.Vector3())
    const size = box.getSize(new THREE.Vector3())
    const span = Math.max(size.x, size.z * 1.3, 120)
    const dist = span * 0.95
    const polar = 1.02
    const az = -0.55
    const pos = new THREE.Vector3(
      center.x + dist * Math.sin(polar) * Math.sin(az),
      center.y + dist * Math.cos(polar),
      center.z + dist * Math.sin(polar) * Math.cos(az),
    )
    void c.setLookAt(pos.x, pos.y, pos.z, center.x, center.y, center.z, smooth)
  }

  const incidentBox = () => {
    const inc = useStore.getState().incident
    const pts: THREE.Vector3[] = []
    for (const c of inc?.latest.candidates ?? []) {
      const p = world.pipeById.get(c.conduit)
      if (p) pts.push(p.a, p.b)
    }
    const ch = inc?.dispatch?.access?.open_chamber
    const n = ch ? world.nodes.get(ch) : null
    if (n) pts.push(new THREE.Vector3(n.x, world.Y(n.ground), -n.y))
    return pts.length ? boxAround(pts, 70) : null
  }

  // Home is where the instruments are: the G71 cluster in the replay, the
  // studied districts otherwise.
  const homeBox = () => {
    const m = useStore.getState().meta
    const pts: THREE.Vector3[] = []
    for (const s of m?.sensors ?? []) {
      const n = world.nodes.get(s.node)
      if (n && s.node.startsWith('G7')) pts.push(new THREE.Vector3(n.x, world.Y(n.ground), -n.y))
    }
    const g71 = pts.filter((p) => world.views.G71?.containsPoint(new THREE.Vector3(p.x, 0, p.z)))
    const use = g71.length >= 2 ? g71 : pts
    return use.length ? boxAround(use, 160) : world.views.G71
  }

  useEffect(() => {
    cameraApi.frame = (name: string) => {
      const box = name === 'home' ? homeBox() : world.views[name]
      if (box) fitBox(box)
    }
    cameraApi.incident = () => {
      const box = incidentBox()
      if (box) fitBox(box)
    }
    cameraApi.pose = () => {
      const c = controls.current
      if (!c) return null
      const p = new THREE.Vector3()
      const t = new THREE.Vector3()
      c.getPosition(p)
      c.getTarget(t)
      return [p.toArray(), t.toArray()]
    }
    cameraApi.goto = (pos, target) => {
      useStore.getState().set({ follow: false })
      void controls.current?.setLookAt(pos[0], pos[1], pos[2], target[0], target[1], target[2], true)
    }
    cameraApi.focus = (points) => {
      if (points.length) fitBox(boxAround(points, 90))
    }
  })

  // opening shot: the district with the most instruments, then settle
  useEffect(() => {
    const c = controls.current
    const box = homeBox()
    if (!c || !box) return
    const wide = box.clone().expandByScalar(1400)
    fitBox(wide, false)
    const t = setTimeout(() => fitBox(box), 350)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [world])

  // the director: frame each new incident while follow is on
  const key = incident && incident.status !== 'dismissed'
    ? `${incident.id}-${incident.status}` : null
  useEffect(() => {
    if (!key || !follow) return
    const box = incidentBox()
    if (box) fitBox(box)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, follow])

  // a drill pipe the viewer picked, or one revealed at the end
  useEffect(() => {
    if (feed !== 'drill' || !truth || (fault === 'random' && !revealed)) return
    const p = world.pipeById.get(truth)
    if (p && follow) fitBox(boxAround([p.a, p.b], 110))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [truth, revealed, feed])

  useEffect(() => {
    if (!selectedSensor || !meta) return
    const s = meta.sensors.find((x) => x.channel === selectedSensor)
    const n = s ? world.nodes.get(s.node) : null
    if (!n) return
    const p = new THREE.Vector3(n.x, world.Y(n.ground), -n.y)
    fitBox(boxAround([p], 90))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedSensor])

  return (
    <CameraControls
      ref={controls}
      makeDefault
      minDistance={40}
      maxDistance={9000}
      maxPolarAngle={Math.PI * 0.47}
      smoothTime={0.6}
      draggingSmoothTime={0.12}
      dollyToCursor
      onStart={() => {
        // the viewer has taken the camera; stop directing it
        if (useStore.getState().follow) useStore.getState().set({ follow: false })
      }}
    />
  )
}

function OverviewScene() {
  const scene = useStore((s) => s.scene)
  const meta = useStore((s) => s.meta)
  const mode = useStore((s) => s.mode)
  const xr = useStore((s) => s.xrPresenting)
  const world = useWorld()
  const pins = useMemo(() => (world && meta ? sensorPins(world, meta) : []), [world, meta])
  if (!scene || !world || !meta) return null
  return (
    <>
      <PerspectiveCamera makeDefault fov={42} near={1} far={30000} position={[0, 1500, 1500]} />
      <color attach="background" args={[BG]} />
      <fogExp2 attach="fog" args={[BG, 0.00042]} />
      <ambientLight intensity={0.55} color="#9fb8c8" />
      <directionalLight position={[-400, 900, 500]} intensity={1.1} color="#e8f4ff" />
      <directionalLight position={[600, 200, -500]} intensity={0.4} color="#45d0f0" />
      <Grid
        position={[0, world.floorY, 0]}
        args={[20000, 20000]}
        cellSize={50}
        sectionSize={250}
        cellColor="#0f1720"
        sectionColor="#16222d"
        fadeDistance={5200}
        fadeStrength={1.6}
        infiniteGrid
      />
      <group ref={(g) => { xrRoot.current = g }}>
        <Terrain world={world} />
        <City world={world} />
        <Shafts world={world} />
        <Chambers world={world} />
        <Pipes world={world} />
        <Sensors pins={pins} />
        {mode === 'live' && <IncidentLayer world={world} />}
        {mode === 'forecast' && <ForecastLayer world={world} />}
        {!xr && <PresenceLayer world={world} />}
      </group>
      {!xr && <Director world={world} />}
      <LabelProjector />
      <XRBridge world={world} />
      {/* postprocessing does not survive an XR session, so it steps aside */}
      {!xr && (
        <EffectComposer multisampling={4}>
          <Bloom mipmapBlur luminanceThreshold={0.85} luminanceSmoothing={0.2} intensity={0.9} radius={0.7} />
          <Vignette eskil={false} offset={0.22} darkness={0.72} />
        </EffectComposer>
      )}
    </>
  )
}

// The overview and the crawler are two canvases that stay mounted once
// opened, each with fixed children that follow the store from the inside.
// Swapping a canvas's children, or tearing one down and building another,
// is where WebGL and React 19 trip over each other; hiding one and pausing
// its frame loop is cheap and never does.
export function Stage() {
  const view = useStore((s) => s.view)
  // mounted the first time it is asked for, then kept
  const [crawlerOpened, setCrawlerOpened] = useState(false)
  if (view === 'crawler' && !crawlerOpened) setCrawlerOpened(true)
  const overview = view === 'overview'
  return (
    <>
      <div className="absolute inset-0" style={{ visibility: overview ? 'visible' : 'hidden' }}>
        <Canvas
          dpr={[1, 2]}
          frameloop={overview ? 'always' : 'never'}
          gl={{ antialias: false, powerPreference: 'high-performance' }}
          onPointerMissed={() => useStore.getState().set({ selectedPipe: null, selectedNode: null })}
        >
          <OverviewScene />
        </Canvas>
      </div>
      {crawlerOpened && (
        <div className="absolute inset-0" style={{ visibility: overview ? 'hidden' : 'visible' }}>
          <Canvas dpr={[1, 2]} frameloop={overview ? 'never' : 'always'} gl={{ antialias: true }}>
            <CrawlerScene />
          </Canvas>
        </div>
      )}
    </>
  )
}
