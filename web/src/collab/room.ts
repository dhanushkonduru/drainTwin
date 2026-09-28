import { api } from '../lib/api'
import type { Note, Presence } from '../lib/types'
import { useStore } from '../store'
import { cameraApi } from '../three/shared'

// The shared room. Presence is reported about once a second and forgotten by
// the server after a quiet spell; notes are kept on disk by the server and
// arrive here as they are written. Nothing is sent that the other viewers do
// not need to see where this one is looking and what it has picked.

let es: EventSource | null = null
let beat: number | null = null
let started = false

function mergePresence(list: Presence[]) {
  const s = useStore.getState()
  const byUser = new Map(s.peers.map((p) => [p.user, p]))
  for (const p of list) byUser.set(p.user, p)
  byUser.delete(s.me.user)
  useStore.getState().set({ peers: [...byUser.values()] })
}

function connect() {
  const s = useStore.getState()
  es?.close()
  es = new EventSource(api.roomStreamUrl(s.room))
  es.addEventListener('snapshot', (e) => {
    const d = JSON.parse((e as MessageEvent).data) as { presence: Presence[]; notes: Note[] }
    useStore.getState().set({ notes: d.notes, peers: d.presence.filter((p) => p.user !== useStore.getState().me.user), roomOnline: true })
  })
  es.addEventListener('presence', (e) => mergePresence(JSON.parse((e as MessageEvent).data) as Presence[]))
  es.addEventListener('left', (e) => {
    const { user } = JSON.parse((e as MessageEvent).data) as { user: string }
    useStore.getState().set({ peers: useStore.getState().peers.filter((p) => p.user !== user) })
  })
  es.addEventListener('note', (e) => {
    const n = JSON.parse((e as MessageEvent).data) as Note
    const notes = useStore.getState().notes
    if (!notes.some((x) => x.id === n.id)) useStore.getState().set({ notes: [...notes, n] })
  })
  es.addEventListener('removed', (e) => {
    const { id } = JSON.parse((e as MessageEvent).data) as { id: string }
    useStore.getState().set({ notes: useStore.getState().notes.filter((x) => x.id !== id) })
  })
  es.onerror = () => useStore.getState().set({ roomOnline: false })
}

async function report() {
  const s = useStore.getState()
  const pose = cameraApi.pose()
  try {
    await api.presence(s.room, {
      user: s.me.user,
      name: s.me.name,
      color: s.me.color,
      camera: pose ? (pose[0] as [number, number, number]) : undefined,
      target: pose ? (pose[1] as [number, number, number]) : undefined,
      selected: s.selectedPipe ?? (s.selectedNode ? `chamber:${s.selectedNode}` : null),
      view: s.view,
      mode: s.mode,
      tick: s.cursor,
    })
  } catch {
    useStore.getState().set({ roomOnline: false })
  }
}

export function joinRoom() {
  if (started) return
  started = true
  connect()
  void report()
  beat = window.setInterval(() => void report(), 1000)
  window.addEventListener('pagehide', () => {
    const s = useStore.getState()
    api.leave(s.room, s.me.user)
  })
}

export function leaveRoom() {
  if (beat) window.clearInterval(beat)
  es?.close()
  started = false
}

export async function addNote(asset: string, text: string) {
  const s = useStore.getState()
  const n = await api.note(s.room, s.me.user, s.me.name, asset, text)
  const notes = useStore.getState().notes
  if (!notes.some((x) => x.id === n.id)) useStore.getState().set({ notes: [...notes, n] })
}

export async function removeNote(id: string) {
  await api.deleteNote(useStore.getState().room, id)
}

export function rename(name: string) {
  const clean = name.trim().slice(0, 40)
  if (!clean) return
  try {
    localStorage.setItem('hl-name', clean)
  } catch {
    /* private mode */
  }
  useStore.getState().set({ me: { ...useStore.getState().me, name: clean } })
  void report()
}
