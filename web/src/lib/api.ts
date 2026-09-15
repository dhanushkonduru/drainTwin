import type { FeedMeta, FeedName, FeedStatus, History, Incident, Report, SceneData } from './types'

async function get<T>(url: string): Promise<T> {
  const r = await fetch(url)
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
  streamUrl: (k: RunKey, from: number, speed: number) =>
    `/api/stream?${q(k, { from, speed })}`,
}
