import { useEffect, useState } from 'react'
import { pipeName } from '../lib/format'
import { ACTION } from '../lib/provenance'
import type { Recommendation } from '../lib/types'
import { useStore } from '../store'
import { Chip } from './Provenance'

type Item = Recommendation & { superseded_by?: string; supersedes?: string[]; note?: string }

// The crew's list: the confirmed clearance first, then the forecast's
// preventive visits. Where a forecast target is now on a confirmed shortlist,
// the preventive visit is marked superseded instead of being sent twice.
export function WorkList() {
  const feed = useStore((s) => s.feed)
  const fault = useStore((s) => s.fault)
  const seed = useStore((s) => s.seed)
  const cursor = useStore((s) => s.cursor)
  const scenarioName = useStore((s) => s.scenarioName)
  const dispatchTick = useStore((s) => s.incident?.dispatch?.tick ?? null)
  const [w, setW] = useState<{ items: Item[]; transition: boolean; overlap: string[] } | null>(null)
  useEffect(() => {
    if (cursor < 0) return
    const p = new URLSearchParams({ feed, fault, seed: String(seed), i: String(cursor), scenario: scenarioName })
    let live = true
    fetch(`/api/worklist?${p}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => live && setW(d))
      .catch(() => live && setW(null))
    return () => {
      live = false
    }
    // refetch when the incident's dispatch changes or the scenario does, not every tick
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dispatchTick, scenarioName, feed, fault, seed])
  if (!w || !w.items.length) return null
  return (
    <div data-testid="worklist">
      <div className="eyebrow mb-1.5">Work list · with the {scenarioName} forecast</div>
      {w.transition && (
        <p className="mb-1.5 text-[11.5px] leading-relaxed text-amber">
          The forecast had ranked {w.overlap.map(pipeName).join(', ')} for a preventive visit. It is now on the confirmed
          shortlist, so that visit becomes the clearance.
        </p>
      )}
      <ul className="space-y-1">
        {w.items.slice(0, 7).map((it) => (
          <li
            key={it.id}
            className={`flex items-center gap-2 rounded-md px-2 py-1 text-[11.5px] ${it.status === 'superseded' ? 'opacity-50 line-through' : 'bg-white/[0.03]'}`}
            title={it.note ?? it.urgency}
          >
            <Chip p={it.trigger === 'confirmed' ? 'confirmed_incident' : 'predicted_risk'} />
            <span className="truncate text-fg">{ACTION[it.action] ?? it.action}</span>
            <span className="truncate text-fg-3">{it.targets.slice(0, 1).map(pipeName).join('')}</span>
            <span className="ml-auto shrink-0 font-mono text-[10px] text-fg-3">
              {it.status === 'superseded' ? 'superseded' : it.start_by_min != null ? `start by +${Math.round(it.start_by_min)}m` : it.status}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}
