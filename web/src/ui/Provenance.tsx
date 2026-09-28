import { PROVENANCE, type Provenance } from '../lib/provenance'

function Mark({ p }: { p: Provenance }) {
  const d = PROVENANCE[p]
  const style: React.CSSProperties = { borderColor: d.color }
  if (d.mark === 'solid') return <i className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: d.color }} />
  if (d.mark === 'hollow') return <i className="inline-block h-2.5 w-2.5 rounded-full border-2" style={style} />
  if (d.mark === 'soft') return <i className="inline-block h-2.5 w-4 rounded-full opacity-70" style={{ background: d.color }} />
  if (d.mark === 'hatched')
    return (
      <i
        className="inline-block h-2.5 w-4 rounded-sm"
        style={{ background: `repeating-linear-gradient(135deg, ${d.color} 0 3px, transparent 3px 6px)` }}
      />
    )
  if (d.mark === 'pulse') return <span className="live-dot inline-block" style={{ color: d.color }} />
  return <i className="inline-block h-0 w-4 border-t-2 border-dashed" style={style} />
}

// A small tag saying what kind of statement a number is.
export function Chip({ p, extra }: { p: Provenance; extra?: string }) {
  const d = PROVENANCE[p]
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 font-mono text-[9.5px] tracking-[0.12em]"
      style={{ borderColor: `${d.color}55`, color: d.color }}
      title={d.says}
      data-provenance={p}
    >
      <Mark p={p} />
      {d.short}
      {extra ? <span className="text-fg-3">{extra}</span> : null}
    </span>
  )
}

export function ProvenanceLegend({ only }: { only?: Provenance[] }) {
  const keys = only ?? (Object.keys(PROVENANCE) as Provenance[])
  return (
    <div className="glass pointer-events-auto rounded-lg px-3 py-2" aria-label="What each colour means">
      <div className="eyebrow mb-1.5">What you are looking at</div>
      <ul className="grid grid-cols-2 gap-x-4 gap-y-1">
        {keys.map((k) => (
          <li key={k} className="flex items-center gap-2 text-[11px] text-fg-2" title={PROVENANCE[k].says}>
            <Mark p={k} />
            <span className="text-fg">{PROVENANCE[k].label}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
