import type {
  FeedMeta,
  FeedName,
  FeedStatus,
  History,
  Incident,
  Lifecycle,
  LiveForecast,
  Note,
  Presence,
  Report,
  ScenarioData,
  ScenarioInfo,
  SceneData,
} from './types'

async function reply<T>(r: Response): Promise<T> {
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`
    try {
      msg = (await r.json()).error ?? msg
    } catch {
      /* not json */
    }
    throw new Error(msg)
  }
  return r.json() as Promise<T>
}

async function get<T>(url: string): Promise<T> {
  return reply<T>(await fetch(url))
}

async function post<T>(url: string, body: unknown): Promise<T> {
  return reply<T>(
    await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  )
}

export interface RunKey {
  feed: FeedName
  fault: string
  seed: number
}

function q(k: RunKey, extra: Record<string, string | number> = {}) {
  const p = new URLSearchParams({ feed: k.feed, fault: k.fault, seed: String(k.seed) })
  for (const [a, b] of Object.entries(extra)) p.set(a, String(b))
  return p.toString()
}

export const api = {
  feeds: () => get<{ feeds: FeedStatus[]; reports: Report[] }>('/api/feeds'),
  feed: (name: FeedName) => get<FeedMeta>(`/api/feed/${name}`),
  scene: () => get<SceneData>('/api/scene'),
  history: (k: RunKey, to: number, n: number) => get<History>(`/api/history?${q(k, { to, n })}`),
  incident: (k: RunKey, i: number) =>
    get<{ incident: Incident | null }>(`/api/incident?${q(k, { i })}`),
  lifecycle: (k: RunKey, i: number) => get<Lifecycle>(`/api/lifecycle?${q(k, { i })}`),
  streamUrl: (k: RunKey, from: number, speed: number) =>
    `/api/stream?${q(k, { from, speed })}`,

  scenarios: () => get<{ scenarios: ScenarioInfo[] }>('/api/scenarios'),
  scenario: (name: string) =>
    get<ScenarioData>(`/api/forecast/scenario?name=${encodeURIComponent(name)}`),
  liveForecast: (k: RunKey, i: number) => get<LiveForecast>(`/api/forecast/live?${q(k, { i })}`),
  issueForecast: (k: RunKey, i: number, source: string) =>
    post<LiveForecast>('/api/forecast/issue', { ...k, i, source }),
  intervene: (k: RunKey, i: number, chamber?: string, tool?: string) =>
    post<{ intervention: unknown; incident: Incident | null }>('/api/intervene', {
      ...k,
      i,
      chamber,
      tool,
    }),

  room: (room: string) => get<{ room: string; presence: Presence[]; notes: Note[] }>(
    `/api/room/state?room=${encodeURIComponent(room)}`,
  ),
  roomStreamUrl: (room: string) => `/api/room/stream?room=${encodeURIComponent(room)}`,
  presence: (room: string, p: Omit<Presence, 'seen'>) => post<Presence>('/api/room/presence', { room, ...p }),
  note: (room: string, user: string, name: string, asset: string, text: string) =>
    post<Note>('/api/room/note', { room, user, name, asset, text }),
  deleteNote: (room: string, id: string) => post<{ removed: boolean }>('/api/room/note/delete', { room, id }),
  leave: (room: string, user: string) =>
    navigator.sendBeacon?.('/api/room/leave', new Blob([JSON.stringify({ room, user })], { type: 'application/json' })),
}
