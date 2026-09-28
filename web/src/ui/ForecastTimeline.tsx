import { useEffect, useRef, useState } from 'react'
import { useStore } from '../store'

// The forecast clock. Scrubbing it moves the violet water and brings in each
// chamber's marker when the forecast says it reaches its critical state.
export function ForecastTimeline() {
  const frames = useStore((s) => s.frames)
  const fstep = useStore((s) => s.fstep)
  const sc = useStore((s) => s.scenario)
  const set = useStore((s) => s.set)
  const [play, setPlay] = useState(false)
  const timer = useRef<number | null>(null)
  useEffect(() => {
    if (!play || !frames) return
    timer.current = window.setInterval(() => {
      const s = useStore.getState()
      const n = s.frames ? s.frames.times.length : 0
      if (s.fstep >= n - 1) setPlay(false)
      else s.set({ fstep: s.fstep + 1 })
    }, 350)
    return () => {
      if (timer.current) window.clearInterval(timer.current)
    }
  }, [play, frames])
  if (!frames) return <div className="grid h-full place-items-center text-[12px] text-fg-3">Pick a scenario to load its forecast.</div>
  const n = frames.times.length
  const m = frames.times[fstep] ?? 0
  const nodes = frames.source === 'scenario' ? sc?.summary.nodes ?? [] : useStore.getState().liveForecast?.summary?.nodes ?? []
  const firsts = nodes.map((r) => r.minutes_to_critical).filter((v): v is number => v != null)
  const horizon = frames.times[n - 1] || 1
  const crit = firsts.filter((v) => v <= m).length
  return (
    <div className="flex h-full flex-col justify-center gap-2 px-4" data-testid="forecast-timeline">
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={() => setPlay((p) => !p)}
          className="grid h-8 w-8 place-items-center rounded-full bg-[#a78bfa] text-ink-950"
          aria-label={play ? 'Pause forecast' : 'Play forecast'}
        >
          {play ? '❚❚' : '▶'}
        </button>
        <div className="font-mono text-[11px] text-[#c4b5fd]">
          FORECAST +{Math.floor(m / 60)}h{String(Math.round(m % 60)).padStart(2, '0')} · {frames.label}
        </div>
        <div className="ml-auto font-mono text-[11px] text-fg-2">
          {crit} of {firsts.length} vulnerable chambers critical by now
        </div>
      </div>
      <div className="relative">
        <div className="pointer-events-none absolute inset-x-0 top-0 h-3">
          {firsts.map((v, k) => (
            <i key={k} className="absolute top-0 h-3 w-px bg-[#a78bfa]/40" style={{ left: `${(v / horizon) * 100}%` }} />
          ))}
        </div>
        <input
          type="range"
          min={0}
          max={n - 1}
          value={fstep}
          onChange={(e) => set({ fstep: Number(e.target.value) })}
          className="mt-3 w-full accent-[#a78bfa]"
          aria-label="Forecast time"
          data-testid="forecast-slider"
        />
      </div>
      <div className="font-mono text-[10px] text-fg-3">
        ticks mark when each chamber first surcharges or floods in any member · water shows the ensemble median
      </div>
    </div>
  )
}
