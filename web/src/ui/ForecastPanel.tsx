import { pipeName, sentence } from '../lib/format'
import type { NodeRisk, Priority } from '../lib/types'
import { useStore } from '../store'
import { cameraApi, useWorld } from '../three/shared'
import { Chip } from './Provenance'
import { RecommendationCard } from './RecommendationCard'
import * as THREE from 'three'

function t(m: number | null | undefined) {
  if (m == null) return '–'
  const v = Math.round(m)
  return `+${Math.floor(v / 60)}:${String(v % 60).padStart(2, '0')}`
}

function NodeRow({ r }: { r: NodeRisk }) {
  const world = useWorld()
  const set = useStore((s) => s.set)
  return (
    <li>
      <button
        type="button"
        className="grid w-full grid-cols-[1fr_54px_48px] items-center gap-2 rounded-md px-1.5 py-1 text-left text-[11.5px] hover:bg-white/[0.04]"
        onClick={() => {
          set({ selectedNode: r.node, selectedPipe: null })
          const n = world?.nodes.get(r.node)
          if (n && world) cameraApi.focus([new THREE.Vector3(n.x, world.Y(n.ground), -n.y)])
        }}
      >
        <span className="truncate text-fg">{r.node}</span>
        <span className={`num text-right ${r.level.startsWith('flood') ? 'text-[#c4b5fd]' : 'text-fg-2'}`}>
          {r.level.startsWith('flood') ? 'flood' : 'surch.'} {Math.round(Math.max(r.p_flood, r.p_surcharge) * 100)}%
        </span>
        <span className="num text-right text-fg-2">{t(r.minutes_to_critical)}</span>
      </button>
    </li>
  )
}

function PriorityRow({ p }: { p: Priority }) {
  const world = useWorld()
  const set = useStore((s) => s.set)
  return (
    <li>
      <button
        type="button"
        onClick={() => {
          set({ selectedPipe: p.conduit, selectedNode: null })
          const pipe = world?.pipeById.get(p.conduit)
          if (pipe) cameraApi.focus([pipe.a, pipe.b])
        }}
        className="w-full rounded-md px-1.5 py-1 text-left hover:bg-white/[0.04]"
      >
        <div className="flex items-center gap-2 text-[11.5px]">
          <span className="num w-6 text-[#f472b6]">#{p.rank}</span>
          <span className="truncate text-fg">{pipeName(p.conduit)}</span>
          {!p.visible_to_sensors && <span className="ml-auto shrink-0 rounded bg-[#e0925c]/15 px-1 font-mono text-[9.5px] text-[#e0925c]">unseen</span>}
        </div>
        <div className="pl-8 font-mono text-[10px] text-fg-3">
          {p.delta_flood_m3 >= 0 ? '+' : ''}{p.delta_flood_m3.toFixed(0)} m³ · +{p.new_surcharged_chambers.length} surcharged · {p.structural?.flags.length ? p.structural.flags[0] : 'no deposition flag'}
        </div>
      </button>
    </li>
  )
}

export function ForecastPanel() {
  const scenarios = useStore((s) => s.scenarios)
  const name = useStore((s) => s.scenarioName)
  const sc = useStore((s) => s.scenario)
  const loading = useStore((s) => s.scenarioLoading)
  const error = useStore((s) => s.scenarioError)
  const frames = useStore((s) => s.frames)
  const live = useStore((s) => s.liveForecast)
  const { loadScenario, setMode } = useStore.getState()
  const liveView = frames?.source === 'live'
  const summary = liveView ? live?.summary : sc?.summary
  const plan = liveView ? null : sc?.plan
  const priorities = summary?.priorities ?? []

  return (
    <section aria-label="Forecast" className="space-y-4 px-4 py-4" data-testid="forecast-panel">
      <div className="flex flex-wrap items-center gap-1.5">
        <Chip p="forecast" />
        <Chip p="predicted_risk" />
        <Chip p="recommended_action" />
      </div>
      {liveView ? (
        <div className="text-[13px] text-fg">
          Live forecast issued {live?.issued_at?.replace('T', ' ').slice(0, 16)} ({live?.source}).{' '}
          <button type="button" className="text-water underline" onClick={() => setMode('live')}>
            back to live
          </button>
        </div>
      ) : (
        <label className="block">
          <span className="eyebrow">Scenario</span>
          <select
            value={name}
            onChange={(e) => void loadScenario(e.target.value)}
            className="mt-1 w-full rounded-lg border border-line bg-ink-900 px-2.5 py-1.5 text-[12.5px] text-fg"
            data-testid="scenario-select"
          >
            {scenarios.map((s) => (
              <option key={s.name} value={s.name} disabled={!s.built}>
                {s.title}
                {s.built ? '' : ' (not built)'}
              </option>
            ))}
          </select>
        </label>
      )}
      {loading && <p className="text-[12px] text-fg-3">Loading the ensemble and planning visits…</p>}
      {error && <p className="text-[12px] text-alarm">{error}</p>}
      {summary && (
        <>
          <div className="space-y-1.5">
            {summary.scenario.disturbances.map((d) => (
              <p key={d.text} className="text-[12px] text-amber">+ {sentence(d.text)}</p>
            ))}
            <p className="text-[11px] leading-relaxed text-fg-3">{summary.ensemble_note}</p>
          </div>
          <div className="grid grid-cols-2 gap-1.5 font-mono text-[10.5px] text-fg-3">
            <div className="rounded-lg bg-white/[0.03] px-2 py-1.5">chambers flooding<div className="num text-[15px] text-[#c4b5fd]">{summary.counts.chambers_flood_likely}</div></div>
            <div className="rounded-lg bg-white/[0.03] px-2 py-1.5">chambers surcharged<div className="num text-[15px] text-fg">{summary.counts.chambers_surcharge_likely}</div></div>
            <div className="rounded-lg bg-white/[0.03] px-2 py-1.5">pipes running full<div className="num text-[15px] text-fg">{summary.counts.conduits_full}</div></div>
            <div className="rounded-lg bg-white/[0.03] px-2 py-1.5">flood volume, median<div className="num text-[15px] text-fg">{Math.round(summary.flood_volume_m3.median)} m³</div></div>
          </div>
          <p className="text-[10.5px] leading-relaxed text-fg-3">
            &quot;Flooding&quot; is water leaving the network at a cover in a one-dimensional SWMM model with no pervious surface. It
            is not the extent of water on the street, and none of these forecasts has been checked against a flood that was
            later observed.
          </p>

          <div>
            <div className="mb-1 flex items-baseline justify-between">
              <span className="eyebrow">Vulnerable chambers · first critical</span>
              <span className="font-mono text-[10px] text-fg-3">{summary.nodes.length}</span>
            </div>
            <ul className="scroll-thin max-h-44 overflow-y-auto">
              {summary.nodes.slice(0, 40).map((r) => (
                <NodeRow key={r.node} r={r} />
              ))}
            </ul>
          </div>

          {priorities.length > 0 && (
            <div>
              <div className="mb-1 flex items-baseline justify-between">
                <span className="eyebrow">Where a blockage would hurt most</span>
                <Chip p="predicted_risk" />
              </div>
              <ul className="scroll-thin max-h-52 overflow-y-auto">
                {priorities.slice(0, 15).map((p) => (
                  <PriorityRow key={p.conduit} p={p} />
                ))}
              </ul>
              <p className="mt-1 text-[10.5px] leading-relaxed text-fg-3">
                Each pipe was blocked 75% in simulation under this storm. The ranking is harm if blocked, raised a little by
                deposition indicators. It is not a prediction that any pipe is blocked; there is no blockage history to make one.
              </p>
            </div>
          )}

          {plan && (
            <div className="space-y-2">
              <div className="eyebrow">Work before the storm</div>
              {plan.ranking_from !== plan.scenario && (
                <p className="text-[11px] text-fg-3">Pipe ranking borrowed from the {plan.ranking_from} sweep; deadlines are this scenario&apos;s own.</p>
              )}
              {plan.pumps.map((r) => <RecommendationCard key={r.id} rec={r} compact />)}
              {plan.preventive.map((r) => <RecommendationCard key={r.id} rec={r} compact />)}
              {plan.instruments.map((r) => <RecommendationCard key={r.id} rec={r} compact />)}
              {plan.readiness.map((r) => <RecommendationCard key={r.id} rec={r} compact />)}
            </div>
          )}
        </>
      )}
    </section>
  )
}
