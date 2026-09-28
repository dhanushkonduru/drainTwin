import { short, sentence } from '../lib/format'
import { LIFECYCLE } from '../lib/provenance'
import type { Incident, LifecycleState } from '../lib/types'
import { useStore } from '../store'

const MAIN: LifecycleState[] = ['normal', 'anomaly', 'evaluating', 'asserted', 'persistent', 'verifying', 'resolved']

const TONE: Partial<Record<LifecycleState, string>> = {
  anomaly: 'bg-amber text-ink-950',
  evaluating: 'bg-amber text-ink-950',
  asserted: 'bg-alarm text-ink-950',
  persistent: 'bg-alarm/80 text-ink-950',
  verifying: 'bg-[#a78bfa] text-ink-950',
  resolved: 'bg-crew text-ink-950',
  dismissed: 'bg-fg-3 text-ink-950',
  normal: 'bg-water/80 text-ink-950',
}

// Where the incident stands, the path it took, and what closes it.
export function LifecyclePanel({ inc }: { inc: Incident | null }) {
  const tickState = useStore((s) => s.latest?.lifecycle?.state)
  const busy = useStore((s) => s.busy)
  const intervene = useStore((s) => s.intervene)
  const lc = inc?.lifecycle
  const state = (lc?.state ?? tickState ?? 'normal') as LifecycleState
  const dismissed = state === 'dismissed'
  const canReport = !!inc?.dispatch && (state === 'asserted' || state === 'persistent')
  const ver = lc?.verification
  return (
    <div data-testid="lifecycle" data-state={state}>
      <div className="eyebrow mb-2">Incident lifecycle</div>
      <ol className="flex flex-wrap gap-1">
        {MAIN.map((st) => {
          const on = st === state
          const label = LIFECYCLE.find((x) => x.state === st)?.label ?? st
          return (
            <li
              key={st}
              className={`rounded-md px-1.5 py-0.5 font-mono text-[10px] ${on ? TONE[st] : 'bg-white/[0.04] text-fg-3'}`}
              aria-current={on ? 'step' : undefined}
            >
              {label}
            </li>
          )
        })}
        <li className={`rounded-md px-1.5 py-0.5 font-mono text-[10px] ${dismissed ? TONE.dismissed : 'bg-white/[0.04] text-fg-3'}`}>
          Dismissed
        </li>
      </ol>
      {lc && lc.events.length > 0 && (
        <ul className="mt-2 space-y-0.5">
          {lc.events.slice(-5).map((e) => (
            <li key={`${e.tick}-${e.to}`} className="text-[11px] leading-snug text-fg-3">
              <span className="num text-fg-2">{short(e.at)}</span> · <span className="text-fg-2">{e.to}</span> · {e.reason}
            </li>
          ))}
        </ul>
      )}
      {ver && (
        <div className={`mt-2 rounded-lg border px-2.5 py-2 text-[11.5px] leading-relaxed ${
          ver.result === 'pass' ? 'border-crew/40 text-crew' : ver.result === 'fail' ? 'border-alarm/40 text-alarm' : 'border-[#a78bfa]/40 text-[#c4b5fd]'
        }`}>
          <div className="eyebrow !text-current">Verification · {ver.result}</div>
          <div className="text-fg-2">{sentence(ver.reason)}</div>
          {ver.basis && <div className="mt-0.5 text-[10.5px] text-fg-3">Basis: {ver.basis}.{ver.note ? ` ${sentence(ver.note)}` : ''}</div>}
        </div>
      )}
      {canReport && (
        <button
          type="button"
          disabled={busy === 'intervene'}
          onClick={() => void intervene()}
          className="mt-2 w-full rounded-lg border border-crew/40 bg-crew/10 px-3 py-1.5 text-[12px] text-crew hover:bg-crew/15 disabled:opacity-50"
          data-testid="report-work"
        >
          {busy === 'intervene' ? 'Recording…' : 'Crew reports the work done here'}
        </button>
      )}
    </div>
  )
}
