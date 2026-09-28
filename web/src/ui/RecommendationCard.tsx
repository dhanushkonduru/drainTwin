import { useState } from 'react'
import { pipeName, sentence, TOOL } from '../lib/format'
import { ACTION } from '../lib/provenance'
import type { Recommendation } from '../lib/types'
import { useStore } from '../store'
import { Chip } from './Provenance'

function mins(v: number | null | undefined) {
  if (v == null) return '–'
  const m = Math.round(v)
  return m >= 90 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')}` : `${m} min`
}

export function SafetyChecks({ rec }: { rec: Recommendation }) {
  const s = rec.safety
  if (!s) return null
  return (
    <div className="mt-2 border-t border-line pt-2">
      <div className="flex items-baseline justify-between">
        <span className={`text-[12px] font-medium ${s.allowed ? 'text-crew' : 'text-alarm'}`}>
          {s.entry_required
            ? s.allowed
              ? `Entry permitted · ${Math.round(s.window_min)} min safe window`
              : 'Entry refused'
            : s.allowed
              ? 'No entry needed · surface work'
              : 'Work refused at this chamber'}
        </span>
        <span className="font-mono text-[10px] text-fg-3">safety check</span>
      </div>
      <ul className="mt-1 space-y-0.5">
        {s.checks.map((c) => (
          <li key={c.check} className="flex gap-1.5 text-[11px] leading-snug">
            <span className={c.ok ? 'text-crew' : 'text-alarm'}>{c.ok ? '✓' : '✕'}</span>
            <span className="text-fg-2">{sentence(c.detail)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-1 text-[10.5px] leading-snug text-fg-3">
        Depth basis: {s.basis}. {s.disclaimer}
      </p>
    </div>
  )
}

export function RecommendationCard({ rec, compact = false }: { rec: Recommendation; compact?: boolean }) {
  const [open, setOpen] = useState(!compact)
  const selected = useStore((s) => s.selectedRec === rec.id)
  const set = useStore((s) => s.set)
  const m = rec.minutes
  const refused = rec.status === 'refused'
  const title = ACTION[rec.action] ?? rec.action
  return (
    <div
      className={`rounded-xl border p-3 transition-colors ${
        refused ? 'border-line bg-white/[0.02]' : selected ? 'border-crew/60 bg-crew/[0.08]' : 'border-crew/25 bg-crew/[0.04]'
      }`}
      data-rec={rec.id}
    >
      <button
        type="button"
        className="w-full text-left"
        onClick={() => {
          set({ selectedRec: selected ? null : rec.id, selectedPipe: rec.targets[0]?.includes('_') ? rec.targets[0] : null })
          setOpen(true)
        }}
      >
        <div className="flex flex-wrap items-center gap-1.5">
          <Chip p="recommended_action" />
          <Chip p={rec.derived_from === 'confirmed_incident' ? 'confirmed_incident' : rec.derived_from === 'predicted_risk' ? 'predicted_risk' : 'forecast'} extra={rec.trigger} />
        </div>
        <div className="mt-1.5 text-[13.5px] font-medium text-fg">
          {refused ? `${title}: no safe plan` : rec.chamber ? `${title} from ${rec.chamber}` : title}
          {rec.tool && !refused ? <span className="text-fg-3"> · {TOOL[rec.tool] ?? rec.tool}</span> : null}
        </div>
        <div className="mt-0.5 text-[11.5px] text-fg-2">
          {rec.targets.slice(0, 3).map((t) => (t.includes('_') ? pipeName(t) : t)).join(', ')}
          {rec.targets.length > 3 ? ` +${rec.targets.length - 3}` : ''}
        </div>
      </button>
      {!refused && m.total != null && (
        <div className="mt-2 grid grid-cols-4 gap-1 font-mono text-[10px] text-fg-3">
          {[
            ['drive', m.travel],
            ['set up', m.setup],
            ['work', m.work],
            ['total', m.total],
          ].map(([k, v]) => (
            <div key={k as string} className="rounded-md bg-white/[0.03] px-1.5 py-1">
              <div>{k}</div>
              <div className="num text-[11.5px] text-fg">{mins(v as number)}</div>
            </div>
          ))}
        </div>
      )}
      <p className={`mt-2 text-[11.5px] leading-relaxed ${rec.urgency.startsWith('too late') || refused ? 'text-alarm' : rec.urgency.startsWith('immediate') ? 'text-amber' : 'text-fg-2'}`}>
        {sentence(rec.urgency)}
        {rec.deadline_min != null && <span className="text-fg-3"> Deadline +{mins(rec.deadline_min)}: {rec.deadline_basis}.</span>}
      </p>
      {open && (
        <>
          <p className="mt-1.5 text-[11.5px] leading-relaxed text-fg-2">{sentence(rec.does)}</p>
          {rec.covers.length > 0 && (
            <p className="mt-1 text-[11px] text-fg-3">
              Reaches {rec.covers.length} pipe{rec.covers.length === 1 ? '' : 's'}
              {rec.hose_run_m ? ` with ${rec.hose_run_m} m of hose` : ''}
              {rec.covered_probability != null && rec.trigger === 'confirmed' ? `, ${Math.round(rec.covered_probability * 100)}% of the shortlist's probability` : ''}.
            </p>
          )}
          <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-[11px] leading-snug text-fg-3">
            {rec.rationale.map((r) => (
              <li key={r}>{sentence(r)}</li>
            ))}
          </ul>
          <SafetyChecks rec={rec} />
          {rec.refused.length > 0 && (
            <details className="mt-2 text-[11px]">
              <summary className="cursor-pointer text-fg-3">
                {rec.refused.length} option{rec.refused.length === 1 ? '' : 's'} refused before this one
              </summary>
              <ul className="mt-1 space-y-1">
                {rec.refused.map((r, k) => (
                  <li key={k} className="rounded-md bg-alarm/[0.06] px-2 py-1 leading-snug text-fg-2">
                    <span className="text-alarm">✕</span> {ACTION[r.action] ?? r.action} from {r.chamber ?? '–'}: {sentence(r.reason)}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
      {compact && (
        <button type="button" onClick={() => setOpen((o) => !o)} className="mt-1 font-mono text-[10px] text-fg-3 hover:text-fg">
          {open ? 'less' : 'why, and is it safe?'}
        </button>
      )}
    </div>
  )
}
