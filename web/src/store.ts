import { create } from 'zustand'
import { api, type RunKey } from './lib/api'
import type {
  FeedMeta,
  FeedName,
  FeedStatus,
  History,
  Incident,
  Report,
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

  init: () => Promise<void>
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
      view: 'overview' })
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

    async init() {
      if (started) return
      started = true
      try {
        const [{ feeds, reports }, scene] = await Promise.all([api.feeds(), api.scene()])
        set({ feeds, reports, scene })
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
