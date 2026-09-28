import { motion } from 'motion/react'
import { useStore } from '../store'
import { useWorld } from '../three/shared'
import { Notes } from './Notes'
import { Chip } from './Provenance'

// A manhole: what it is, what the twin says is in it, and what the forecast says.
export function ChamberCard() {
  const id = useStore((s) => s.selectedNode)
  const meta = useStore((s) => s.meta)
  const latest = useStore((s) => s.latest)
  const mode = useStore((s) => s.mode)
  const sc = useStore((s) => s.scenario)
  const live = useStore((s) => s.liveForecast)
  const frames = useStore((s) => s.frames)
  const set = useStore((s) => s.set)
  const world = useWorld()
  const n = id && world ? world.nodes.get(id) : undefined
  if (!n || !meta) return null
  const k = meta.nodes.indexOf(n.id)
  const now = latest && k >= 0 ? latest.depth[k] : null
  const sensor = meta.sensors.find((s) => s.node === n.id)
  const summary = frames?.source === 'live' ? live?.summary : sc?.summary
  const risk = mode === 'forecast' ? summary?.nodes.find((r) => r.node === n.id) : undefined
  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="glass pointer-events-auto w-[300px] rounded-xl p-3.5" data-testid="chamber-card">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="eyebrow">Manhole</div>
          <div className="mt-0.5 text-[14px] font-medium text-fg">{n.id}</div>
        </div>
        <button type="button" onClick={() => set({ selectedNode: null })} className="text-fg-3 hover:text-fg" aria-label="Close">
          ✕
        </button>
      </div>
      <div className="mt-2.5 grid grid-cols-3 gap-1.5 font-mono text-[10.5px] text-fg-3">
        <div className="rounded-md bg-white/[0.03] px-2 py-1">depth<div className="num text-[12px] text-fg">{n.depth.toFixed(2)} m</div></div>
        <div className="rounded-md bg-white/[0.03] px-2 py-1">cover<div className="num text-[12px] text-fg">{n.ground.toFixed(2)}</div></div>
        <div className="rounded-md bg-white/[0.03] px-2 py-1">invert<div className="num text-[12px] text-fg">{n.invert.toFixed(2)}</div></div>
      </div>
      {now != null && (
        <div className="mt-2 flex items-center justify-between text-[12px] text-fg-2">
          <Chip p="simulated_current" /> <span className="num text-fg">{now.toFixed(2)} m of water</span>
        </div>
      )}
      {sensor && <p className="mt-1.5 text-[11.5px] text-fg-2">Instrumented: {sensor.label} ({sensor.kind}), measured spread {sensor.sigma} {sensor.unit}.</p>}
      {mode === 'forecast' && (
        <div className="mt-2 rounded-lg border border-[#a78bfa]/30 bg-[#a78bfa]/[0.05] p-2 text-[11.5px] leading-relaxed text-fg-2">
          <Chip p="forecast" />
          {risk ? (
            <p className="mt-1">
              {risk.level.startsWith('flood') ? 'Floods' : 'Surcharges'} in {Math.round(Math.max(risk.p_flood, risk.p_surcharge) * 100)}% of members,
              first at +{Math.round(risk.minutes_to_critical ?? 0)} min. Peak {risk.peak_depth_m.toFixed(2)} m of {risk.chamber_depth_m.toFixed(2)} m;
              {risk.flood_m3_max > 0 ? ` up to ${risk.flood_m3_max.toFixed(0)} m³ leaves at the cover.` : ' nothing leaves at the cover.'}
            </p>
          ) : (
            <p className="mt-1">Neither surcharges nor floods in any member of this forecast.</p>
          )}
        </div>
      )}
      <Notes asset={`chamber:${n.id}`} />
    </motion.div>
  )
}
