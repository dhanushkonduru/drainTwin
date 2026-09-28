import { useState } from 'react'
import { sentence, short } from '../lib/format'
import { useStore } from '../store'
import { Chip } from './Provenance'

const SOURCES = [
  { v: 'oracle', label: 'Recorded rain (oracle)', note: 'the rain that later fell, perturbed per member; a pseudo-forecast that knows the future, for replay only' },
  { v: 'dry', label: 'No more rain', note: 'persistence of dry weather' },
  { v: 'heavy', label: '25 mm storm in 1 h', note: 'a design storm arriving an hour from now' },
]

// Issue a forecast from the current tick, then watch the instruments against it.
export function LiveForecastCard() {
  const lf = useStore((s) => s.liveForecast)
  const cursor = useStore((s) => s.cursor)
  const busy = useStore((s) => s.busy)
  const { issueForecast, pollForecast, showLiveForecast } = useStore.getState()
  const [src, setSrc] = useState('oracle')
  const running = (lf?.running?.length ?? 0) > 0
  const tr = lf?.tracking
  return (
    <div className="rounded-xl border border-[#a78bfa]/25 bg-[#a78bfa]/[0.04] p-3" data-testid="live-forecast">
      <div className="flex items-center justify-between">
        <Chip p="forecast" />
        <button type="button" className="font-mono text-[10px] text-fg-3 hover:text-fg" onClick={() => void pollForecast()}>
          refresh
        </button>
      </div>
      <p className="mt-1.5 text-[11.5px] leading-relaxed text-fg-2">
        Spin the forecast twin up on the rain recorded so far, then drive it forward. Detection keeps using the
        measured-rain twin; this one only looks ahead.
      </p>
      <div className="mt-2 flex gap-1.5">
        <select
          value={src}
          onChange={(e) => setSrc(e.target.value)}
          className="min-w-0 flex-1 rounded-md border border-line bg-ink-900 px-2 py-1 text-[11.5px] text-fg"
          aria-label="Forecast rain"
        >
          {SOURCES.map((s) => (
            <option key={s.v} value={s.v}>
              {s.label}
            </option>
          ))}
        </select>
        <button
          type="button"
          disabled={cursor < 0 || busy === 'forecast'}
          onClick={() => void issueForecast(src)}
          className="rounded-md bg-[#a78bfa] px-2.5 py-1 text-[11.5px] font-medium text-ink-950 disabled:opacity-40"
          data-testid="issue-forecast"
        >
          Issue now
        </button>
      </div>
      <p className="mt-1 text-[10.5px] text-fg-3">{SOURCES.find((s) => s.v === src)?.note}</p>
      {running && <p className="mt-2 text-[11.5px] text-[#c4b5fd]">Running {lf!.running!.length} forecast{lf!.running!.length > 1 ? 's' : ''} (six SWMM members, about a minute)…</p>}
      {lf?.status === 'failed' && <p className="mt-2 text-[11.5px] text-alarm">Forecast failed: {lf.error}</p>}
      {lf?.status === 'ready' && lf.summary && (
        <div className="mt-2 space-y-1.5 border-t border-line pt-2">
          <div className="text-[12px] text-fg">
            Issued {lf.issued_at ? short(lf.issued_at) : ''} · {lf.source}
          </div>
          <div className="grid grid-cols-3 gap-1 font-mono text-[10px] text-fg-3">
            <div className="rounded bg-white/[0.03] px-1.5 py-1">flood<div className="num text-[12px] text-fg">{lf.summary.counts.chambers_flood_likely}</div></div>
            <div className="rounded bg-white/[0.03] px-1.5 py-1">surcharge<div className="num text-[12px] text-fg">{lf.summary.counts.chambers_surcharge_likely}</div></div>
            <div className="rounded bg-white/[0.03] px-1.5 py-1">full pipes<div className="num text-[12px] text-fg">{lf.summary.counts.conduits_full}</div></div>
          </div>
          {tr && (
            <p className={`text-[11.5px] leading-relaxed ${tr.superseded ? 'text-amber' : 'text-fg-2'}`}>
              <Chip p="measured" /> vs forecast: {sentence(tr.advice)}
              {tr.inside_share != null && ` ${Math.round(tr.inside_share * 100)}% of ${tr.ticks_compared} readings inside the envelope.`}
            </p>
          )}
          <button type="button" onClick={showLiveForecast} className="w-full rounded-md border border-[#a78bfa]/40 px-2 py-1 text-[11.5px] text-[#c4b5fd] hover:bg-[#a78bfa]/10">
            Show this forecast in 3D
          </button>
        </div>
      )}
    </div>
  )
}
