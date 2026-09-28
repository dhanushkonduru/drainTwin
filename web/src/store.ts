import { create } from 'zustand'
import { api, type RunKey } from './lib/api'
import type {
  FeedMeta,
  FeedName,
  FeedStatus,
  ForecastSeries,
  History,
  Incident,
  LiveForecast,
  Note,
  Presence,
  Report,
  ScenarioData,
  ScenarioInfo,
  SceneData,
  State,
  Tick,
} from './lib/types'

// What has been seen so far, one slot per tick of the feed. Kept outside
// React state and mutated in place: a tick arrives several times a second
// and copying a few thousand numbers each time would be wasted work. Anything
// drawing from it subscribes to `version` instead.
export interface Buffers {
  T: number
  energy: Float32Array
  threshold: Float32Array
  state: (State | undefined)[]
  observed: Float32Array[]
  twin: Float32Array[]
  z: Float32Array[]
  seen: Uint8Array
}

function buffers(meta: FeedMeta): Buffers {
  const T = meta.samples
  const n = meta.sensors.length
  const nan = () => new Float32Array(T).fill(NaN)
  return {
    T,
    energy: nan(),
    threshold: nan(),
    state: new Array(T),
    observed: Array.from({ length: n }, nan),
    twin: Array.from({ length: n }, nan),
    z: Array.from({ length: n }, nan),
    seen: new Uint8Array(T),
  }
}

export type View = 'overview' | 'crawler'
export type Lens = 'live' | 'coverage'
export type Mode = 'live' | 'forecast'

// Forecast water, re-indexed into the feed's chamber and pipe order so the
// scene draws it exactly as it draws the twin's current state.
export interface Frames {
  source: 'scenario' | 'live'
  label: string
  times: number[] // minutes from issue
  depth: Float32Array[]
  flow: Float32Array[]
}

export function framesFrom(series: ForecastSeries, meta: FeedMeta, source: Frames['source'], label: string): Frames {
  const ni = new Map(series.nodes.map((n, k) => [n, k]))
  const ci = new Map(series.conduits.map((c, k) => [c, k]))
  const nodeMap = meta.nodes.map((n) => ni.get(n) ?? -1)
  const flowMap = meta.conduits.map((c) => ci.get(c) ?? -1)
  const depth = series.depth.map((row) => Float32Array.from(nodeMap, (k) => (k >= 0 ? row[k] : 0)))
  const flow = series.flow.map((row) => Float32Array.from(flowMap, (k) => (k >= 0 ? row[k] : 0)))
  return { source, label, times: series.times, depth, flow }
}

export interface Hydro {
  key: string
  kind: 'simulated_current' | 'forecast'
  depth: ArrayLike<number>
  flow: ArrayLike<number>
  label: string
}

// What the water in the scene shows right now: the twin at the current tick,
// or a forecast frame. Read every frame by the pipes and the crawler.
export function hydroNow(): Hydro | null {
  const s = useStore.getState()
  if (s.mode === 'forecast' && s.frames) {
    const k = Math.max(0, Math.min(s.fstep, s.frames.depth.length - 1))
    const m = s.frames.times[k] ?? 0
    return {
      key: `f-${s.frames.source}-${k}`,
      kind: 'forecast',
      depth: s.frames.depth[k],
      flow: s.frames.flow[k],
      label: `${s.frames.label} · +${Math.floor(m / 60)}h${String(Math.round(m % 60)).padStart(2, '0')}`,
    }
  }
  if (s.latest) {
    return { key: `t-${s.latest.i}`, kind: 'simulated_current', depth: s.latest.depth, flow: s.latest.flow, label: 'twin now' }
  }
  return null
}

function roomName() {
  try {
    const r = new URLSearchParams(window.location.search).get('room')
    if (r && /^[a-z0-9][a-z0-9-]{0,31}$/.test(r)) return r
  } catch {
    /* no window */
  }
  return 'bellinge-ops'
}

const PALETTE = ['#f59e0b', '#22d3ee', '#a3e635', '#f472b6', '#818cf8', '#fb7185', '#2dd4bf']
function me() {
  let id = ''
  let name = ''
  try {
    id = sessionStorage.getItem('hl-user') ?? ''
    name = localStorage.getItem('hl-name') ?? ''
  } catch {
    /* private mode */
  }
  if (!id) {
    id = Math.random().toString(36).slice(2, 10)
    try {
      sessionStorage.setItem('hl-user', id)
    } catch {
      /* private mode */
    }
  }
  const n = parseInt(id.slice(0, 4), 36)
  return {
    user: id,
    name: name || `Operator ${id.slice(0, 3).toUpperCase()}`,
    color: PALETTE[(Number.isFinite(n) ? n : 0) % PALETTE.length],
  }
}

export const SPEEDS = [
  { tps: 2, label: '10 min/s' },
  { tps: 6, label: '30 min/s' },
  { tps: 12, label: '1 h/s' },
  { tps: 36, label: '3 h/s' },
]

interface Store {
  phase: 'loading' | 'ready' | 'error'
  error: string | null
  feeds: FeedStatus[]
  reports: Report[]
  scene: SceneData | null

  feed: FeedName
  meta: FeedMeta | null
  fault: string // drill only: '' healthy, a conduit id, or 'random'
  seed: number
  truth: string | null
  revealed: boolean

  cursor: number
  playing: boolean
  speed: number
  ended: boolean
  connecting: boolean
  buf: Buffers | null
  version: number
  latest: Tick | null
  incident: Incident | null

  view: View
  lens: Lens
  follow: boolean
  showRecords: boolean
  selectedSensor: string | null
  hoverSensor: string | null
  hoverPipe: string | null
  selectedPipe: string | null
  crawlerPipe: string | null

  mode: Mode
  scenarios: ScenarioInfo[]
  scenarioName: string
  scenario: ScenarioData | null
  scenarioLoading: boolean
  scenarioError: string | null
  frames: Frames | null
  fstep: number
  selectedRec: string | null
  selectedNode: string | null
  liveForecast: LiveForecast | null
  busy: string | null

  xrPresenting: boolean
  xrMode: 'table' | 'pipe'

  room: string
  me: { user: string; name: string; color: string }
  peers: Presence[]
  notes: Note[]
  roomOnline: boolean

  init: () => Promise<void>
  setMode: (m: Mode) => void
  loadScenario: (name: string) => Promise<void>
  issueForecast: (source: string) => Promise<void>
  pollForecast: () => Promise<void>
  showLiveForecast: () => void
  intervene: () => Promise<void>
  refreshIncident: () => Promise<void>
  setFeed: (name: FeedName) => Promise<void>
  play: () => void
  pause: () => void
  toggle: () => void
  setSpeed: (tps: number) => void
  seek: (i: number) => Promise<void>
  startDrill: (fault: string) => Promise<void>
  newDrill: () => Promise<void>
  reveal: () => void
  set: (p: Partial<Store>) => void
  openCrawler: (pipe: string) => void
  closeCrawler: () => void
}

let source: EventSource | null = null
let started = false
let epoch = 0 // bumps whenever the run changes, so late replies are ignored

function key(s: Pick<Store, 'feed' | 'fault' | 'seed'>): RunKey {
  return { feed: s.feed, fault: s.fault, seed: s.seed }
}

function write(buf: Buffers, i: number, t: Tick) {
  buf.energy[i] = t.energy
  buf.threshold[i] = t.threshold
  buf.state[i] = t.state
  for (let k = 0; k < t.twin.length; k++) {
    const o = t.observed[k]
    buf.observed[k][i] = o == null ? NaN : o
    buf.twin[k][i] = t.twin[k]
    buf.z[k][i] = t.z[k]
  }
  buf.seen[i] = 1
}

function writeHistory(buf: Buffers, h: History) {
  for (let j = 0; j <= h.to - h.from; j++) {
    const i = h.from + j
    buf.energy[i] = h.energy[j]
    buf.threshold[i] = h.threshold[j]
    buf.state[i] = h.state[j]
    for (let k = 0; k < h.twin.length; k++) {
      const o = h.observed[k][j]
      buf.observed[k][i] = o == null ? NaN : o
      buf.twin[k][i] = h.twin[k][j]
      buf.z[k][i] = h.z[k][j]
    }
    buf.seen[i] = 1
  }
}

export const useStore = create<Store>((set, get) => {
  function close() {
    if (source) {
      source.close()
      source = null
    }
  }

  function open() {
    const s = get()
    if (!s.meta) return
    close()
    const from = s.cursor + 1
    if (from >= s.meta.samples) {
      set({ playing: false, ended: true })
      return
    }
    const mine = epoch
    set({ connecting: true })
    const es = new EventSource(api.streamUrl(key(s), from, s.speed))
    source = es
    es.addEventListener('tick', (e) => {
      if (mine !== epoch) return
      const t = JSON.parse((e as MessageEvent).data) as Tick
      const st = get()
      if (!st.buf) return
      write(st.buf, t.i, t)
      const patch: Partial<Store> = {
        cursor: t.i,
        latest: t,
        version: st.version + 1,
        connecting: false,
      }
      if (t.incident !== undefined) patch.incident = t.incident
      set(patch)
    })
    es.addEventListener('end', (e) => {
      if (mine !== epoch) return
      const d = JSON.parse((e as MessageEvent).data) as { truth: string | null }
      close()
      set({ playing: false, ended: true, truth: d.truth ?? get().truth })
    })
    es.addEventListener('hello', (e) => {
      if (mine !== epoch) return
      const d = JSON.parse((e as MessageEvent).data) as { truth: string | null }
      if (d.truth) set({ truth: d.truth })
    })
    es.onerror = () => {
      if (mine !== epoch) return
      // The server closes the stream at the end of the feed; anything else is
      // a dropped connection, and playback simply stops where it was.
      close()
      set({ playing: false, connecting: false })
    }
  }

  async function load(name: FeedName, fault = '', seed = 0) {
    close()
    epoch++
    const mine = epoch
    set({ feed: name, fault, seed, playing: false, ended: false, cursor: -1, latest: null,
      incident: null, truth: null, revealed: false, selectedPipe: null, crawlerPipe: null,
      view: 'overview', liveForecast: null, mode: 'live', frames: null })
    const meta = get().meta?.name === name ? get().meta! : await api.feed(name)
    if (mine !== epoch) return
    set({ meta, buf: buffers(meta), version: get().version + 1,
      speed: name === 'drill' ? 4 : 12, follow: true })
  }

  return {
    phase: 'loading',
    error: null,
    feeds: [],
    reports: [],
    scene: null,
    feed: 'replay',
    meta: null,
    fault: '',
    seed: 0,
    truth: null,
    revealed: false,
    cursor: -1,
    playing: false,
    speed: 12,
    ended: false,
    connecting: false,
    buf: null,
    version: 0,
    latest: null,
    incident: null,
    view: 'overview',
    lens: 'live',
    follow: true,
    showRecords: false,
    selectedSensor: null,
    hoverSensor: null,
    hoverPipe: null,
    selectedPipe: null,
    crawlerPipe: null,

    mode: 'live',
    scenarios: [],
    scenarioName: 'heavy',
    scenario: null,
    scenarioLoading: false,
    scenarioError: null,
    frames: null,
    fstep: 0,
    selectedRec: null,
    selectedNode: null,
    liveForecast: null,
    busy: null,

    xrPresenting: false,
    xrMode: 'table',

    room: roomName(),
    me: me(),
    peers: [],
    notes: [],
    roomOnline: false,

    setMode(m) {
      if (m === get().mode) return
      if (m === 'forecast') {
        get().pause()
        set({ mode: 'forecast', view: 'overview' })
        if (!get().scenario && !get().scenarioLoading) void get().loadScenario(get().scenarioName)
        else if (get().scenario && get().meta) {
          const sc = get().scenario!
          set({ frames: framesFrom(sc.series, get().meta!, 'scenario', sc.summary.scenario.title) })
        }
      } else {
        set({ mode: 'live', frames: null, selectedRec: null, selectedNode: null })
      }
    },

    async loadScenario(name) {
      set({ scenarioName: name, scenarioLoading: true, scenarioError: null, selectedRec: null })
      try {
        const sc = await api.scenario(name)
        if (get().scenarioName !== name) return
        const meta = get().meta
        set({
          scenario: sc,
          scenarioLoading: false,
          fstep: Math.min(12, sc.series.times.length - 1),
          frames: meta && get().mode === 'forecast' ? framesFrom(sc.series, meta, 'scenario', sc.summary.scenario.title) : get().frames,
        })
      } catch (e) {
        set({ scenarioLoading: false, scenarioError: (e as Error).message })
      }
    },

    async issueForecast(source) {
      const s = get()
      if (s.cursor < 0) return
      set({ busy: 'forecast' })
      try {
        const lf = await api.issueForecast(key(s), s.cursor, source)
        set({ liveForecast: lf })
        void get().pollForecast()
      } finally {
        set({ busy: null })
      }
    },

    async pollForecast() {
      const s = get()
      if (s.cursor < 0) return
      const lf = await api.liveForecast(key(s), s.cursor)
      set({ liveForecast: lf })
      if ((lf.running?.length ?? 0) > 0) setTimeout(() => void get().pollForecast(), 4000)
    },

    showLiveForecast() {
      const s = get()
      if (!s.liveForecast?.series || !s.meta) return
      s.pause()
      set({
        mode: 'forecast',
        frames: framesFrom(s.liveForecast.series, s.meta, 'live', `forecast from ${s.liveForecast.issued_at?.slice(5, 16).replace('T', ' ')}`),
        fstep: 0,
      })
    },

    async intervene() {
      const s = get()
      if (s.cursor < 0) return
      set({ busy: 'intervene' })
      try {
        const r = await api.intervene(key(s), s.cursor)
        set({ incident: r.incident })
        setTimeout(() => void get().refreshIncident(), 3000)
      } finally {
        set({ busy: null })
      }
    },

    async refreshIncident() {
      const s = get()
      if (s.cursor < 0) return
      const r = await api.incident(key(s), s.cursor)
      set({ incident: r.incident })
      const v = r.incident?.lifecycle?.verification?.result
      if (v === 'running') setTimeout(() => void get().refreshIncident(), 4000)
    },

    async init() {
      if (started) return
      started = true
      try {
        const [{ feeds, reports }, scene, sc] = await Promise.all([
          api.feeds(),
          api.scene(),
          api.scenarios().catch(() => ({ scenarios: [] })),
        ])
        set({ feeds, reports, scene, scenarios: sc.scenarios })
        // a feed still loading on the server is fine: asking for it waits
        const usable = feeds.filter((f) => !f.error)
        const first = usable.find((f) => f.name === 'replay') ?? usable[0]
        if (!first) {
          set({ phase: 'error', error: 'No live feed has been built. Run ./.venv/bin/python scripts/build_live.py' })
          return
        }
        await load(first.name)
        set({ phase: 'ready' })
        get().play()
      } catch (e) {
        set({ phase: 'error', error: (e as Error).message })
      }
    },

    async setFeed(name) {
      if (name === get().feed) return
      await load(name)
      if (name === 'replay') get().play()
    },

    play() {
      const s = get()
      if (!s.meta || s.feed === 'drill' && !s.fault) return
      if (s.ended || s.cursor >= s.meta.samples - 1) {
        // start again from the top
        void get().seek(-1).then(() => get().play())
        return
      }
      set({ playing: true, ended: false })
      open()
    },

    pause() {
      close()
      set({ playing: false, connecting: false })
    },

    toggle() {
      if (get().playing) get().pause()
      else get().play()
    },

    setSpeed(tps) {
      set({ speed: tps })
      if (get().playing) open()
    },

    async seek(i) {
      const s = get()
      if (!s.meta || !s.buf) return
      const was = s.playing
      close()
      epoch++
      const mine = epoch
      const to = Math.max(-1, Math.min(i, s.meta.samples - 1))
      const buf = buffers(s.meta)
      set({ playing: false, cursor: to, buf, latest: null, incident: null, ended: false,
        version: s.version + 1 })
      if (to >= 0) {
        const [h, inc] = await Promise.all([
          api.history(key(s), to, to + 1),
          api.incident(key(s), to),
        ])
        if (mine !== epoch) return
        writeHistory(buf, h)
        set({ incident: inc.incident, latest: h.tick, version: get().version + 1 })
      }
      if (was) get().play()
    },

    async startDrill(fault) {
      const seed = Math.floor(Math.random() * 1000)
      await load('drill', fault, seed)
      get().play()
    },

    async newDrill() {
      await load('drill')
    },

    reveal() {
      set({ revealed: true })
    },

    set(p) {
      set(p)
    },

    openCrawler(pipe) {
      set({ view: 'crawler', crawlerPipe: pipe, selectedPipe: pipe })
    },

    closeCrawler() {
      set({ view: 'overview', crawlerPipe: null })
    },
  }
})
