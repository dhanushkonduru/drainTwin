import { pct, pipeName } from '../lib/format'
import { useStore } from '../store'

// The drill: hide a blockage in a pipe, play the storm, and see whether the
// twin finds it. The blockage comes from the signature library at the severity
// it was simulated at, with measured noise added, and the detector is never
// told which pipe it is in.
export function DrillPanel() {
  const meta = useStore((s) => s.meta)
  const fault = useStore((s) => s.fault)
  const truth = useStore((s) => s.truth)
  const revealed = useStore((s) => s.revealed)
  const ended = useStore((s) => s.ended)
  const incident = useStore((s) => s.incident)
  const selectedPipe = useStore((s) => s.selectedPipe)
  const { startDrill, set, reveal, newDrill } = useStore.getState()
  if (!meta) return null
  const visible = meta.observable

  if (!fault) {
    return (
      <section className="space-y-3 px-4 py-4">
        <div className="eyebrow">Drill · 29 June 2012 storm</div>
        <p className="text-[13px] leading-relaxed text-fg-2">
          Pick a pipe to block. The storm then plays with a {pct(meta.library_severity)} blockage hidden in it, and the
          detector has to find it from the meters alone.
        </p>
        <div className="rounded-lg border border-line bg-white/[0.02] p-3 text-[12px] leading-relaxed text-fg-2">
          <span className="text-water">Teal pipes</span> would change a meter reading if they blocked.{' '}
          <span className="text-[#e0925c]">Orange pipes</span> would not: a blockage there goes unseen. Only{' '}
          {visible.length} of {meta.conduits.length} pipes here are teal. Click any pipe on the map to pick it.
        </div>
        <button
          type="button"
          onClick={() => void startDrill('random')}
          className="w-full rounded-lg bg-fg px-3 py-2 text-[13px] font-medium text-ink-950 hover:bg-white"
        >
          Hide one in a random teal pipe
        </button>
        {selectedPipe && (
          <button
            type="button"
            onClick={() => void startDrill(selectedPipe)}
            className="w-full rounded-lg border border-water/40 bg-water/10 px-3 py-2 text-[13px] text-water hover:bg-water/15"
          >
            Block {pipeName(selectedPipe)}
          </button>
        )}
        <div>
          <div className="eyebrow mb-1.5">Teal pipes</div>
          <ul className="space-y-0.5">
            {visible.map((c) => (
              <li key={c}>
                <button
                  type="button"
                  onClick={() => set({ selectedPipe: c })}
                  onMouseEnter={() => set({ hoverPipe: c })}
                  onMouseLeave={() => set({ hoverPipe: null })}
                  className={`w-full rounded-md px-2 py-1 text-left font-mono text-[11.5px] ${
                    selectedPipe === c ? 'bg-water/10 text-water' : 'text-fg-2 hover:bg-white/[0.04]'
                  }`}
                >
                  {pipeName(c)}
                </button>
              </li>
            ))}
          </ul>
        </div>
      </section>
    )
  }

  const hidden = fault === 'random' && !revealed && !ended
  const inc = incident && incident.status !== 'dismissed' ? incident.latest : null
  const found = truth && inc ? inc.candidates.find((c) => c.conduit === truth) : undefined
  const rank = truth && inc ? inc.ranked.findIndex((r) => r.conduit === truth) + 1 : 0
  const blind = truth ? !visible.includes(truth) : false

  return (
    <section className="space-y-3 border-t border-line px-4 py-4">
      <div className="flex items-baseline justify-between">
        <span className="eyebrow">Drill</span>
        <button
          type="button"
          onClick={() => void newDrill()}
          className="font-mono text-[10.5px] text-fg-3 hover:text-water"
        >
          new drill ↺
        </button>
      </div>
      <div className="text-[13px] text-fg-2">
        A {pct(meta.library_severity)} blockage is hidden in{' '}
        {hidden ? <span className="text-fg">a teal pipe you have not been told</span> : <span className="text-fg">{truth ? pipeName(truth) : '…'}</span>}.
      </div>
      {hidden && (
        <button type="button" onClick={reveal} className="rounded-md border border-line-strong px-2.5 py-1 text-[12px] text-fg-2 hover:text-fg">
          Reveal it now
        </button>
      )}
      {!hidden && truth && ended && (
        <div
          className={`rounded-lg border p-3 text-[12.5px] leading-relaxed ${
            found ? 'border-crew/30 bg-crew/[0.06] text-fg' : 'border-line bg-white/[0.02] text-fg-2'
          }`}
        >
          {found
            ? `Found. The hidden pipe was on the shortlist at ${pct(found.probability)}, ranked ${rank} of ${inc!.candidates.length}.`
            : inc
              ? `The alarm went off, but the hidden pipe was not on the shortlist${rank ? ` (ranked ${rank})` : ''}.`
              : blind
                ? 'Nothing was reported, which is the right answer: no meter can see this pipe. The coverage report says where one would.'
                : 'Nothing was reported. The storm was not strong enough to separate this blockage from ordinary model error.'}
        </div>
      )}
    </section>
  )
}
