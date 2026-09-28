import { useState } from 'react'
import { rename } from '../collab/room'
import { useStore } from '../store'
import { cameraApi } from '../three/shared'

// Who else is in this room, and a way to look from where they are looking.
export function RoomBar() {
  const room = useStore((s) => s.room)
  const peers = useStore((s) => s.peers)
  const me = useStore((s) => s.me)
  const online = useStore((s) => s.roomOnline)
  const [open, setOpen] = useState(false)
  const [name, setName] = useState(me.name)
  return (
    <div className="relative" data-testid="room-bar">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-line px-2.5 py-1.5 text-[12px] text-fg-2 hover:text-fg"
        title="Shared room: operators in the same twin"
      >
        <span className={`h-1.5 w-1.5 rounded-full ${online ? 'bg-crew' : 'bg-fg-3'}`} />
        {room}
        <span className="flex -space-x-1">
          {[me, ...peers].slice(0, 5).map((p) => (
            <i key={p.user} className="inline-block h-3.5 w-3.5 rounded-full border border-ink-950" style={{ background: p.color ?? '#999' }} />
          ))}
        </span>
        <span className="num text-fg-3">{peers.length + 1}</span>
      </button>
      {open && (
        <div className="glass absolute right-0 top-10 z-30 w-72 rounded-xl p-3 text-[12px]">
          <div className="eyebrow mb-1">Shared room · {room}</div>
          <p className="text-[11px] leading-relaxed text-fg-3">
            Everyone with this link sees where the others are looking, what they picked and the notes left on pipes and
            chambers. Notes persist on the server. Add ?room=name to the address for another room.
          </p>
          <form
            className="mt-2 flex gap-1.5"
            onSubmit={(e) => {
              e.preventDefault()
              rename(name)
            }}
          >
            <input value={name} onChange={(e) => setName(e.target.value)} className="min-w-0 flex-1 rounded-md border border-line bg-ink-900 px-2 py-1 text-fg" aria-label="Your name" />
            <button type="submit" className="rounded-md border border-line px-2 py-1 text-fg-2">Rename</button>
          </form>
          <ul className="mt-2 space-y-1">
            {peers.length === 0 && <li className="text-fg-3">Nobody else here yet. Open this address in another window to try it.</li>}
            {peers.map((p) => (
              <li key={p.user} className="flex items-center gap-2">
                <i className="h-2.5 w-2.5 rounded-full" style={{ background: p.color }} />
                <span className="text-fg">{p.name}</span>
                <span className="text-fg-3">{p.mode ?? ''} · {p.selected ? p.selected.replace('chamber:', '⌾ ') : 'nothing picked'}</span>
                {p.camera && p.target && (
                  <button type="button" className="ml-auto font-mono text-[10px] text-water" onClick={() => cameraApi.goto(p.camera!, p.target!)}>
                    their view
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
