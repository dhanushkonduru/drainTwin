import { residualColor } from '../three/shared'
import { signed } from '../lib/format'
import { useStore } from '../store'
import { Sparkline } from './Sparkline'

function hex(z: number) {
  return '#' + residualColor(z).getHexString()
}

export function SensorRail() {
  const meta = useStore((s) => s.meta)
  const buf = useStore((s) => s.buf)
  useStore((s) => s.version) // redraw on every tick
  const cursor = useStore((s) => s.cursor)
  const selected = useStore((s) => s.selectedSensor)
  const hover = useStore((s) => s.hoverSensor)
  const set = useStore((s) => s.set)
  if (!meta || !buf) return null

  const span = meta.window_samples
  const rows = meta.sensors.map((s, k) => {
    const z = cursor >= 0 ? buf.z[k][cursor] : NaN
    const obs = cursor >= 0 ? buf.observed[k][cursor] : NaN
    const missing = cursor >= 0 && !Number.isFinite(obs)
    return { s, k, z, obs, missing }
  })

  return (
    <section aria-label="Instruments" className="flex min-h-0 flex-col">
      <header className="flex items-baseline justify-between px-4 pb-2 pt-4">
        <h2 className="eyebrow">Instruments</h2>
        <span className="font-mono text-[10.5px] text-fg-3">{meta.sensors.length} channels</span>
      </header>
      <div className="flex items-center gap-3 px-4 pb-3 text-[11px] text-fg-3">
        <span className="flex items-center gap-1.5">
          <i className="inline-block h-[2px] w-4 bg-fg" /> measured
        </span>
        <span className="flex items-center gap-1.5">
          <i className="inline-block h-0 w-4 border-t border-dashed border-water" /> healthy twin
        </span>
        <span className="ml-auto font-mono">last 12 h</span>
      </div>
      <ul className="scroll-thin min-h-0 flex-1 space-y-1 overflow-y-auto px-2 pb-3">
        {rows.map(({ s, k, z, obs, missing }) => {
          const active = selected === s.channel
          const c = hex(missing ? NaN : z)
          return (
            <li key={s.channel}>
              <button
                type="button"
                onClick={() => set({ selectedSensor: active ? null : s.channel })}
                onMouseEnter={() => set({ hoverSensor: s.channel })}
                onMouseLeave={() => set({ hoverSensor: null })}
                className={`group w-full rounded-lg border px-2.5 py-2 text-left transition-colors ${
                  active
                    ? 'border-water/40 bg-water/[0.06]'
                    : hover === s.channel
                      ? 'border-line-strong bg-white/[0.03]'
                      : 'border-transparent hover:bg-white/[0.03]'
                }`}
              >
                <div className="flex items-baseline gap-2">
                  <span className="font-medium text-fg">{s.label}</span>
                  <span className="truncate font-mono text-[10.5px] text-fg-3">
                    {s.kind === 'flow' ? 'pump flow' : s.label !== s.node ? `reads ${s.node}` : 'level'}
                  </span>
                  <span
                    className="num ml-auto rounded px-1.5 py-0.5 text-[11px]"
                    style={{ color: c, background: c + '1a' }}
                    title="how far the instrument is from the twin, in its own measured spread"
                  >
                    {missing ? 'no data' : `${signed(z)}σ`}
                  </span>
                </div>
                <div className="mt-1.5">
                  <Sparkline
                    observed={buf.observed[k]}
                    twin={buf.twin[k]}
                    to={cursor}
                    span={span}
                    color={c}
                  />
                </div>
                <div className="mt-1 flex justify-between font-mono text-[10.5px] text-fg-3">
                  <span>
                    {Number.isFinite(obs) ? `${obs.toFixed(s.kind === 'flow' ? 3 : 2)} ${s.unit}` : '–'}
                    <span className="text-fg-3/70"> read</span>
                  </span>
                  <span>σ {s.sigma.toFixed(s.kind === 'flow' ? 3 : 2)} {s.unit}</span>
                </div>
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
