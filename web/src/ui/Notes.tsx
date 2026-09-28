import { useMemo, useState } from 'react'
import { addNote, removeNote } from '../collab/room'
import { useStore } from '../store'

// Notes on an asset, shared with everyone in the room and kept by the server.
export function Notes({ asset }: { asset: string }) {
  // select the stable array and filter outside the selector: a selector that
  // returns a fresh array every call re-renders forever
  const all = useStore((s) => s.notes)
  const notes = useMemo(() => all.filter((n) => n.asset === asset), [all, asset])
  const online = useStore((s) => s.roomOnline)
  const me = useStore((s) => s.me)
  const [text, setText] = useState('')
  const [err, setErr] = useState<string | null>(null)
  return (
    <div className="mt-3 border-t border-line pt-2" data-testid="notes">
      <div className="eyebrow mb-1">Team notes {online ? '' : '· room offline'}</div>
      <ul className="space-y-1">
        {notes.map((n) => (
          <li key={n.id} className="rounded-md bg-white/[0.03] px-2 py-1 text-[11.5px] leading-snug text-fg-2">
            <span className="text-fg">{n.name}</span>: {n.text}
            {n.user === me.user && (
              <button type="button" className="ml-1 text-fg-3 hover:text-alarm" onClick={() => void removeNote(n.id)} aria-label="Delete note">
                ✕
              </button>
            )}
          </li>
        ))}
      </ul>
      <form
        className="mt-1.5 flex gap-1.5"
        onSubmit={(e) => {
          e.preventDefault()
          if (!text.trim()) return
          setErr(null)
          addNote(asset, text)
            .then(() => setText(''))
            .catch((x: Error) => setErr(x.message))
        }}
      >
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          maxLength={500}
          placeholder="Leave a note for the team"
          className="min-w-0 flex-1 rounded-md border border-line bg-ink-900 px-2 py-1 text-[11.5px] text-fg placeholder:text-fg-3"
          aria-label="Note"
        />
        <button type="submit" className="rounded-md border border-line px-2 py-1 text-[11.5px] text-fg-2 hover:text-fg">
          Add
        </button>
      </form>
      {err && <p className="mt-1 text-[11px] text-alarm">{err}</p>}
    </div>
  )
}
