// Shapes of what scripts/serve.py returns. Kept in one place so the 3D scene
// and the panels agree on what a tick, a verdict and an incident are.

export type FeedName = 'replay' | 'drill'

export interface FeedStatus {
  name: FeedName
  title?: string
  ready: boolean
  synthetic?: boolean
  samples?: number
  start?: string
  error?: string | null
  build?: string
}

export interface Report {
  file: string
  title: string
  blurb: string
}

export interface Sensor {
  channel: string
  kind: 'level' | 'flow'
  label: string
  node: string
  x: number | null
  y: number | null
  sigma: number
  unit: string
  note: string
}

export interface FeedMeta {
  name: FeedName
  title: string
  start: string
  step_min: number
  samples: number
  synthetic: boolean
  threshold: number
  window_samples: number
  null: 'white' | 'ar1'
  memory: Record<string, number | null> | null
  confirm_ticks: number
  sensors: Sensor[]
  nodes: string[]
  conduits: string[]
  observable: string[]
  library_severity: number
  documented?: { start: string; end: string; conduit: string; note: string } | null
  rain: number[]
  source: string
}

export type State = 'dry' | 'storm' | 'anomaly' | 'alarm'

export interface Tick {
  i: number
  t: string
  rain: number
  observed: (number | null)[]
  twin: number[]
  z: number[]
  energy: number
  threshold: number
  state: State
  depth: number[]
  flow: number[]
  incident?: Incident | null
}

export interface History {
  from: number
  to: number
  t: string[]
  rain: number[]
  observed: (number | null)[][]
  twin: number[][]
  z: number[][]
  energy: number[]
  threshold: number[]
  state: State[]
  tick: Tick
}

export interface LatLon {
  lat: number
  lon: number
}

export interface Candidate {
  conduit: string
  from_manhole: string
  to_manhole: string
  length_m: number
  diameter_mm: number | null
  probability: number
  similarity: number
  midpoint?: LatLon
  depth_m?: number
}

export interface Access {
  open_chamber: string
  at: LatLon | null
  tool: string
  clears_candidates: string[]
  probability_covered: number
  minutes: { travel: number; setup: number; work: number; total: number }
  hose_run_m: number
  confined_space_entry: boolean
  difficulties: string[]
  route?: number[][]
  route_xy?: number[][]
}

export interface Hypothesis {
  name: string
  kind: 'blockage' | 'sensor' | 'rainfall' | 'calibration'
  similarity: number
  note: string
}

export interface Safety {
  chamber: string
  entry_allowed: boolean
  minutes_available: number
  limiting: string
  peak_depth_m: number
  note: string
  plan_allowed: boolean
  gate_note: string
}

export interface Verdict {
  detected: boolean
  headline: string
  evidence: { energy_sigma: number; threshold_sigma: number }
  severity: {
    estimate?: number
    band?: string
    flow_area_left_pct?: number
    basis?: string
    confidence?: string
  }
  candidates: Candidate[]
  access: Access | null
  caveats: string[]
  tick: number
  opened_tick: number
  at: string
  opened_at: string
  gate: {
    decision: 'assert' | 'insufficient' | 'no_fault'
    reason: string
    hypotheses: Hypothesis[]
    margin: number
    concentration: number
    coverable: boolean
    requested_evidence: string[]
  }
  residuals: Record<string, number>
  ranked: { conduit: string; p: number; similarity: number }[]
  credible_set: string[]
  safety?: Safety | null
}

export interface Incident {
  id: number
  status: 'asserted' | 'evaluating' | 'dismissed'
  live: boolean
  opened_at: string
  closed_at: string | null
  latest: Verdict
  dispatch: Verdict | null
  past: { opened_at: string; closed_at: string; status: string; reason: string }[]
}

// scene.json, written by scripts/export_scene.py
export interface SceneNode {
  id: string
  x: number
  y: number
  ground: number
  invert: number
  depth: number
  kind: string
  sensor: boolean
  studied: boolean
}

export interface SceneLink {
  id: string
  us: string
  ds: string
  d: number
  len: number
  slope: number
  qfull: number
  shape: string
  studied: boolean
  energy: number
  detectable: boolean
}

export interface SceneData {
  case: string
  origin: [number, number]
  extent: { width: number; height: number }
  views: Record<string, { x: number; y: number; w: number }>
  nodes: SceneNode[]
  links: SceneLink[]
  roads: [number, number, number, number, string][]
}
