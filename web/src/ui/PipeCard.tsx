import { motion } from 'motion/react'
import { fixed, pipeName } from '../lib/format'
import { hydroNow, useStore } from '../store'
import { Notes } from './Notes'
import { Chip } from './Provenance'
import { useWorld } from '../three/shared'

// What is known about one pipe, and what can be done with it.
export function PipeCard() {
  const id = useStore((s) => s.selectedPipe)
  const meta = useStore((s) => s.meta)
  const latest = useStore((s) => s.latest)
  const feed = useStore((s) => s.feed)
  const fault = useStore((s) => s.fault)
  const incident = useStore((s) => s.incident)
  const mode = useStore((s) => s.mode)
  useStore((s) => s.fstep)
  const { openCrawler, startDrill, set } = useStore.getState()
  const world = useWorld()
  const pipe = id && world ? world.pipeById.get(id) : undefined
  if (!pipe || !meta) return null
  const l = pipe.link
  const visible = meta.observable.includes(l.id)
  void latest
  const h = hydroNow()
  const du = h && pipe.usIndex >= 0 ? h.depth[pipe.usIndex] : null
  const dd = h && pipe.dsIndex >= 0 ? h.depth[pipe.dsIndex] : null
  const q = h && pipe.flowIndex >= 0 ? h.flow[pipe.flowIndex] : null
  const sc = useStore.getState().scenario
  const prio = mode === 'forecast' ? sc?.summary.priorities?.find((p) => p.conduit === l.id) : undefined
  const depth = du != null && dd != null ? (du + dd) / 2 : null
  const cand = incident?.status !== 'dismissed'
    ? incident?.latest.candidates.find((c) => c.conduit === l.id) : undefined

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      className="glass pointer-events-auto w-[300px] rounded-xl p-3.5"
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="eyebrow">Pipe</div>
          <div className="mt-0.5 text-[14px] font-medium text-fg">{pipeName(l.id)}</div>
        </div>
        <button
          type="button"
          onClick={() => set({ selectedPipe: null })}
          className="text-fg-3 hover:text-fg"
          aria-label="Close"
        >
          ✕
        </button>
      </div>
      <div className="mt-2.5 grid grid-cols-3 gap-1.5 font-mono text-[10.5px] text-fg-3">
        <div className="rounded-md bg-white/[0.03] px-2 py-1">DN<div className="num text-[12px] text-fg">{Math.round(l.d * 1000)}</div></div>
        <div className="rounded-md bg-white/[0.03] px-2 py-1">length<div className="num text-[12px] text-fg">{fixed(l.len, 1)} m</div></div>
        <div className="rounded-md bg-white/[0.03] px-2 py-1">slope<div className="num text-[12px] text-fg">{fixed(l.slope * 1000, 1)}‰</div></div>
        <div className="rounded-md bg-white/[0.03] px-2 py-1">{h?.kind === 'forecast' ? 'fcst depth' : 'twin depth'}<div className="num text-[12px] text-fg">{depth != null ? `${depth.toFixed(2)} m` : '–'}</div></div>
        <div className="rounded-md bg-white/[0.03] px-2 py-1">{h?.kind === 'forecast' ? 'fcst flow' : 'twin flow'}<div className="num text-[12px] text-fg">{q != null ? `${(q * 1000).toFixed(0)} l/s` : '–'}</div></div>
        <div className="rounded-md bg-white/[0.03] px-2 py-1">full<div className="num text-[12px] text-fg">{(l.qfull * 1000).toFixed(0)} l/s</div></div>
      </div>
      <div className="mt-2">
        <Chip p={h?.kind === 'forecast' ? 'forecast' : 'simulated_current'} extra={h?.kind === 'forecast' ? h.label.split('·').pop() : undefined} />
      </div>
      {prio && (
        <div className="mt-2 rounded-lg border border-[#f472b6]/30 bg-[#f472b6]/[0.05] p-2 text-[11.5px] leading-relaxed text-fg-2">
          <Chip p="predicted_risk" extra={`#${prio.rank}`} />
          <p className="mt-1">
            Blocked 75% in this storm: {prio.delta_flood_m3 >= 0 ? '+' : ''}{prio.delta_flood_m3.toFixed(0)} m³ flooding,{' '}
            {prio.new_surcharged_chambers.length} more chambers surcharged
            {prio.minutes_to_first_new_critical != null ? `, first at +${Math.round(prio.minutes_to_first_new_critical)} min` : ''}.{' '}
            {prio.visible_to_sensors ? 'The meters would see it.' : 'No meter would see it.'}
          </p>
          {prio.structural?.flags.map((f) => <p key={f} className="text-fg-3">· {f}</p>)}
        </div>
      )}
      <p className={`mt-2.5 text-[12px] leading-relaxed ${visible ? 'text-water' : 'text-[#e0925c]'}`}>
        {visible
          ? 'A blockage here would move the meters by more than the model is already wrong by.'
          : 'Blind spot: a blockage here would not show at any meter this city has.'}
        {cand && <span className="text-alarm"> On the current shortlist at {(cand.probability * 100).toFixed(0)}%.</span>}
      </p>
      <div className="mt-3 flex gap-2">
        <button
          type="button"
          onClick={() => openCrawler(l.id)}
          className="flex-1 rounded-lg bg-fg px-3 py-1.5 text-[12.5px] font-medium text-ink-950 hover:bg-white"
        >
          Look inside
        </button>
        {feed === 'drill' && !fault && (
          <button
            type="button"
            onClick={() => void startDrill(l.id)}
            className="flex-1 rounded-lg border border-water/40 bg-water/10 px-3 py-1.5 text-[12.5px] text-water hover:bg-water/15"
          >
            Block this pipe
          </button>
        )}
      </div>
      <Notes asset={`pipe:${l.id}`} />
    </motion.div>
  )
}
