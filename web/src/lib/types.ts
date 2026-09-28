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
  lifecycle?: { state: LifecycleState; since: string | null; verification: string | null }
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
  basis?: string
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
  lifecycle?: Lifecycle
  recommendation?: Recommendation | null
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

// ------------------------------------------------------------------ lifecycle

export type LifecycleState =
  | 'normal'
  | 'anomaly'
  | 'evaluating'
  | 'asserted'
  | 'persistent'
  | 'verifying'
  | 'resolved'
  | 'dismissed'

export interface Verification {
  result: 'pass' | 'fail' | 'pending' | 'invalid' | 'running'
  reason: string
  basis?: string
  decided_at?: string
  discriminability?: number
  distance_to_repaired?: number
  distance_to_still_faulty?: number
  note?: string
  rain_after_mm?: number
}

export interface Lifecycle {
  state: LifecycleState
  since_tick: number | null
  since: string | null
  events: { tick: number; at: string; to: LifecycleState; reason: string }[]
  intervention: { tick: number; at: string; chamber: string; tool: string; covers: string[] } | null
  verification: Verification | null
}

// -------------------------------------------------------------- safety, work

export interface EntryCheck {
  chamber: string
  entry_required: boolean
  basis: string
  arrival_min: number
  work_min: number
  evacuation_min: number
  horizon_min: number
  depth_at_arrival_m: number | null
  peak_depth_m: number | null
  max_rate_m_per_min: number | null
  window_min: number
  limiting: string
  allowed: boolean
  reasons: string[]
  checks: { check: string; ok: boolean; detail: string }[]
  disclaimer: string
}

export interface Recommendation {
  id: string
  trigger: 'confirmed' | 'preventive' | 'readiness' | 'instrument'
  provenance: 'recommended_action'
  derived_from: 'confirmed_incident' | 'predicted_risk' | 'forecast'
  action: string
  does: string
  targets: string[]
  chamber: string | null
  tool: string | null
  covers: string[]
  covered_probability: number | null
  minutes: { travel?: number; setup?: number; work?: number; total?: number }
  hose_run_m: number | null
  deadline_min: number | null
  deadline_basis: string
  start_by_min: number | null
  urgency: string
  safety: EntryCheck | null
  refused: { action: string; tool: string; chamber: string | null; minutes?: number; reason: string }[]
  rationale: string[]
  status: 'recommended' | 'refused' | 'advisory' | 'superseded'
  route_xy?: number[][]
}

// ------------------------------------------------------------------ forecast

export interface ScenarioInfo {
  name: string
  title: string
  built: boolean
  note: string
  disturbances: string[]
  build: string
}

export interface NodeRisk {
  node: string
  x: number
  y: number
  level: 'flood' | 'flood_possible' | 'surcharge' | 'surcharge_possible'
  p_surcharge: number
  p_flood: number
  minutes_to_surcharge: number | null
  minutes_to_flood: number | null
  minutes_to_critical: number | null
  critical_is: 'flood' | 'surcharge'
  peak_depth_m: number
  min_freeboard_m: number
  flood_m3_median: number
  flood_m3_max: number
  chamber_depth_m: number
}

export interface Priority {
  conduit: string
  rank: number
  severity: number
  delta_flood_m3: number
  new_flooding_chambers: string[]
  new_surcharged_chambers: string[]
  minutes_to_first_new_critical: number | null
  max_minutes_sooner: number
  worst_chambers: { node: string; extra_depth_m: number }[]
  evidence_sigma: number
  threshold_sigma: number
  visible_to_sensors: boolean
  harm_index: number
  priority_score: number
  structural: { flags: string[]; score: number; storm_peak_velocity: number | null } | null
  basis: string
}

export interface ForecastSummary {
  scenario: {
    name: string
    title: string
    horizon_h: number
    members: number
    issued: string
    note: string
    rain: { kind: string; depth_mm: number; duration_min: number; delay_min: number; scale: number }
    disturbances: { kind: string; target: string; value: number; text: string }[]
  }
  provenance: 'forecast'
  ensemble_note: string
  horizon_min: number
  counts: Record<string, number>
  flood_volume_m3: { median: number; min: number; max: number }
  nodes: NodeRisk[]
  conduits: { conduit: string; p_full: number; minutes_to_full: number | null; peak_capacity: number }[]
  priorities?: Priority[]
  priority_weights?: Record<string, number | string>
  blind_but_harmful?: string[]
}

export interface ForecastSeries {
  times: number[]
  nodes: string[]
  conduits: string[]
  depth: number[][] // times x nodes
  flow: number[][] // times x conduits
  statistic?: string
}

export interface ScenarioPlan {
  scenario: string
  ranking_from: string
  preventive: Recommendation[]
  readiness: Recommendation[]
  pumps: Recommendation[]
  instruments: Recommendation[]
  counts: Record<string, number>
  refusals: number
  depth_basis: string
}

export interface ScenarioData {
  summary: ForecastSummary
  members: { member: number; depth_multiplier: number; shift_min: number; forecast_rain_mm: number; peak_mm_per_h: number }[]
  series: ForecastSeries
  plan: ScenarioPlan
}

export interface LiveForecast {
  status: 'none' | 'running' | 'ready' | 'failed'
  tick?: number
  issued_at?: string
  source?: 'oracle' | 'dry' | 'heavy'
  error?: string
  summary?: ForecastSummary
  series?: ForecastSeries
  tracking?: {
    ticks_compared: number
    worst_sigma_outside_envelope: number[]
    inside_share: number | null
    superseded: boolean
    superseded_at: string | null
    advice: string
    note: string
  }
  running?: { tick: number; source: string; issued_at: string }[]
}

// ---------------------------------------------------------------------- room

export interface Presence {
  user: string
  name: string
  color?: string
  camera?: [number, number, number]
  target?: [number, number, number]
  selected?: string | null
  view?: string
  mode?: string
  tick?: number
  seen: number
}

export interface Note {
  id: string
  asset: string
  text: string
  user: string
  name: string
  at: number
}
