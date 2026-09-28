import { motion } from 'motion/react'
import type { Incident, State, Verdict } from '../lib/types'
import { fixed, HYPOTHESIS, pct, pipeName, sentence, short, TOOL } from '../lib/format'
import { useStore } from '../store'
import { cameraApi } from '../three/shared'
import { LifecyclePanel } from './LifecyclePanel'
import { LiveForecastCard } from './LiveForecastCard'
import { Chip } from './Provenance'
import { RecommendationCard } from './RecommendationCard'
import { WorkList } from './WorkList'

type Tone = 'quiet' | 'water' | 'amber' | 'alarm' | 'crew'

const TONE: Record<Tone, { text: string; bg: string; dot: string }> = {
  quiet: { text: 'text-fg-2', bg: 'bg-white/[0.04]', dot: 'text-fg-3' },
  water: { text: 'text-water', bg: 'bg-water/10', dot: 'text-water' },
  amber: { text: 'text-amber', bg: 'bg-amber/10', dot: 'text-amber' },
  alarm: { text: 'text-alarm', bg: 'bg-alarm/10', dot: 'text-alarm' },
  crew: { text: 'text-crew', bg: 'bg-crew/10', dot: 'text-crew' },
}

function headline(state: State | undefined, inc: Incident | null): { tone: Tone; title: string; body: string } {
  if (inc?.status === 'asserted') {
    return inc.live
      ? { tone: 'alarm', title: 'Blockage', body: 'The gate is satisfied. A crew plan is ready below.' }
      : { tone: 'alarm', title: 'Blockage · awaiting crew', body: 'The storm has passed and the pipes have gone quiet, but a blockage does not clear when the rain stops. The plan stands until the crew reports back.' }
  }
  if (inc?.status === 'evaluating') {
    return { tone: 'amber', title: 'Checking the evidence', body: 'The meters have disagreed with the twin for 15 minutes. Before anyone is sent, the blockage has to beat a faulty meter, wrong rain and a model out of tune.' }
  }
  switch (state) {
    case 'anomaly':
      return { tone: 'amber', title: 'Anomaly', body: 'Over the threshold. One reading over the line is what noise does now and then, so it has to hold for 15 minutes.' }
    case 'alarm':
      return { tone: 'amber', title: 'Anomaly', body: 'Holding over the threshold.' }
    case 'storm':
      return { tone: 'water', title: 'Storm · watching', body: 'Rain is in the pipes, which is when a blockage shows. The meters agree with the healthy twin within their measured noise.' }
    case 'dry':
      return { tone: 'quiet', title: 'Dry weather', body: 'Only sewage in the pipes. In the evaluation no blockage anywhere produced a signature without rain, so silence here proves nothing. Waiting for a storm.' }
    default:
      return { tone: 'quiet', title: 'Connecting', body: 'Waiting for the first reading.' }
  }
}

function EvidenceMeter({ energy, threshold }: { energy: number; threshold: number }) {
  const max = Math.max(20, energy * 1.1, threshold * 1.6)
  const over = energy >= threshold
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <span className="eyebrow">Evidence</span>
        <span className="num text-[12px] text-fg-2">
          <span className={over ? 'text-alarm' : 'text-fg'}>{fixed(energy)}σ</span>
          <span className="text-fg-3"> / needs {fixed(threshold)}σ</span>
        </span>
      </div>
      <div className="relative mt-2 h-2 overflow-hidden rounded-full bg-white/[0.06]">
        <motion.div
          className={`absolute inset-y-0 left-0 rounded-full ${over ? 'bg-alarm' : 'bg-water'}`}
          animate={{ width: `${Math.min(100, (energy / max) * 100)}%` }}
          transition={{ type: 'spring', stiffness: 160, damping: 26 }}
        />
      </div>
      <div className="relative h-3">
        <div
          className="absolute top-0 h-3 w-px bg-fg-2"
          style={{ left: `${(threshold / max) * 100}%` }}
          title="detection threshold"
        />
      </div>
      <p className="text-[11px] leading-relaxed text-fg-3">
        How far the meters sit from the healthy twin over the last 12 hours, in units of their own measured
        noise, all channels together.
      </p>
    </div>
  )
}

function Shortlist({ v, asserted }: { v: Verdict; asserted: boolean }) {
  const set = useStore((s) => s.set)
  const openCrawler = useStore((s) => s.openCrawler)
  return (
    <div>
      <div className="eyebrow mb-2">Where · {v.candidates.length} pipe{v.candidates.length === 1 ? '' : 's'}</div>
      <ul className="space-y-1.5">
        {v.candidates.map((c, k) => (
          <li
            key={c.conduit}
            onMouseEnter={() => set({ hoverPipe: c.conduit })}
            onMouseLeave={() => set({ hoverPipe: null })}
            className="rounded-lg border border-line bg-white/[0.02] px-2.5 py-2"
          >
            <div className="flex items-center gap-2">
              <span className={`num w-10 text-[12px] ${k === 0 && asserted ? 'text-alarm' : 'text-amber'}`}>
                {pct(c.probability)}
              </span>
              <span className="truncate text-[12.5px] text-fg">{pipeName(c.conduit)}</span>
              <button
                type="button"
                onClick={() => openCrawler(c.conduit)}
                className="ml-auto shrink-0 rounded-md border border-line-strong px-2 py-0.5 font-mono text-[10.5px] text-fg-2 hover:border-water/50 hover:text-water"
                title="Look inside this pipe with the crawler camera"
              >
                Look inside
              </button>
            </div>
            <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-white/[0.06]">
              <div
                className={`h-full rounded-full ${k === 0 && asserted ? 'bg-alarm' : 'bg-amber'}`}
                style={{ width: `${Math.max(3, c.probability * 100)}%` }}
              />
            </div>
            <div className="mt-1 font-mono text-[10.5px] text-fg-3">
              {c.length_m} m · DN {c.diameter_mm ?? '–'}
              {c.midpoint ? ` · ${c.midpoint.lat.toFixed(5)}, ${c.midpoint.lon.toFixed(5)}` : ''}
            </div>
          </li>
        ))}
      </ul>
      {v.candidates.length > 1 && (
        <p className="mt-2 text-[11px] leading-relaxed text-fg-3">
          These pipes give the meters the same signature. Another meter between them would separate them;
          more computing would not.
        </p>
      )}
    </div>
  )
}

// Which meters carry the evidence, and which way they moved. A restriction
// holds water back upstream and starves the pipe below it, so a meter high
// next to a meter low is the shape a blockage leaves.
function Signature({ v }: { v: Verdict }) {
  const meta = useStore((s) => s.meta)
  const label = (ch: string) => meta?.sensors.find((s) => s.channel === ch)?.label ?? ch
  const rows = Object.entries(v.residuals)
    .filter(([, z]) => Math.abs(z) >= 2)
    .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
    .slice(0, 4)
  if (!rows.length) return null
  const up = rows.filter(([, z]) => z > 0)
  const down = rows.filter(([, z]) => z < 0)
  return (
    <div>
      <div className="eyebrow mb-2">What the meters say</div>
      <div className="flex flex-wrap gap-1.5">
        {rows.map(([ch, z]) => (
          <span
            key={ch}
            className={`num rounded-md px-2 py-1 text-[11.5px] ${z > 0 ? 'bg-alarm/10 text-alarm' : 'bg-water/10 text-water'}`}
          >
            {label(ch)} {z > 0 ? '↑' : '↓'} {Math.abs(z).toFixed(1)}σ
          </span>
        ))}
      </div>
      {up.length > 0 && down.length > 0 && (
        <p className="mt-2 text-[11.5px] leading-relaxed text-fg-2">
          {label(up[0][0])} reads high and {label(down[0][0])} reads low. Water held back above a restriction and
          missing below it looks like this.
        </p>
      )}
    </div>
  )
}

function Gate({ v }: { v: Verdict }) {
  const g = v.gate
  const blocks = g.hypotheses.filter((h) => h.kind === 'blockage')
  const others = g.hypotheses.filter((h) => h.kind !== 'blockage')
  const rows = [...blocks.slice(0, 1), ...others]
  const say = g.decision === 'assert' ? 'Asserted' : g.decision === 'insufficient' ? 'Held back' : 'Nothing'
  return (
    <div>
      <div className="mb-2 flex items-baseline justify-between">
        <span className="eyebrow">The gate · {say}</span>
        <span className="font-mono text-[10.5px] text-fg-3">fit to the evidence</span>
      </div>
      <ul className="space-y-1">
        {rows.map((h) => {
          const w = Math.max(0, Math.min(1, (h.similarity + 1) / 2))
          const isB = h.kind === 'blockage'
          return (
            <li key={h.name} className="grid grid-cols-[1fr_88px_40px] items-center gap-2 text-[12px]">
              <span className={isB ? 'text-fg' : 'text-fg-2'}>
                {HYPOTHESIS[h.kind] ?? h.kind}
                {h.kind === 'calibration' || h.kind === 'rainfall' ? (
                  <span className="font-mono text-[10.5px] text-fg-3"> {h.name.split(':')[1]}</span>
                ) : null}
              </span>
              <span className="h-1 overflow-hidden rounded-full bg-white/[0.06]">
                <span
                  className={`block h-full rounded-full ${isB ? 'bg-alarm' : 'bg-fg-3'}`}
                  style={{ width: `${w * 100}%` }}
                />
              </span>
              <span className="num text-right text-[11px] text-fg-2">{h.similarity.toFixed(2)}</span>
            </li>
          )
        })}
      </ul>
      <p className="mt-2 text-[11.5px] leading-relaxed text-fg-2">{sentence(g.reason)}</p>
      {g.requested_evidence.length > 0 && (
        <p className="mt-1 text-[11px] leading-relaxed text-fg-3">
          To settle it: {g.requested_evidence.join('; ')}.
        </p>
      )}
    </div>
  )
}

function Crew({ v }: { v: Verdict }) {
  const a = v.access
  if (!a) return null
  const sw = v.safety
  const m = a.minutes
  return (
    <div className="rounded-xl border border-crew/25 bg-crew/[0.05] p-3">
      <div className="flex items-baseline justify-between">
        <span className="eyebrow !text-crew">Send a crew</span>
        <span className="num text-[12px] text-fg">{Math.round(m.total)} min</span>
      </div>
      <div className="mt-1.5 text-[14px] font-medium text-fg">
        Open {a.open_chamber} with a {(TOOL[a.tool] ?? a.tool).toLowerCase()}
      </div>
      <div className="mt-2 grid grid-cols-3 gap-1 font-mono text-[10.5px] text-fg-3">
        {[
          ['drive', m.travel],
          ['set up', m.setup],
          ['work', m.work],
        ].map(([k, val]) => (
          <div key={k as string} className="rounded-md bg-white/[0.03] px-2 py-1">
            <div>{k}</div>
            <div className="num text-[12px] text-fg">{Math.round(val as number)} min</div>
          </div>
        ))}
      </div>
      <p className="mt-2 text-[11.5px] leading-relaxed text-fg-2">
        One visit reaches {a.clears_candidates.length} of the shortlisted pipes with {a.hose_run_m} m of hose, which
        is {pct(a.probability_covered)} of the probability. The cover is chosen for that, not for being nearest.
      </p>
      {a.difficulties.length > 0 && (
        <p className="mt-1 text-[11px] text-fg-3">{a.difficulties.join('; ')}</p>
      )}
      {sw && (
        <div className="mt-2 border-t border-line pt-2 text-[11.5px]">
          <span className={sw.plan_allowed ? 'text-crew' : 'text-alarm'}>
            {a.confined_space_entry
              ? sw.entry_allowed ? `Safe to enter for ${Math.round(sw.minutes_available)} min` : 'Do not enter'
              : 'No one goes down'}
          </span>
          <span className="text-fg-3">
            {' '}· the twin predicts {sw.peak_depth_m.toFixed(2)} m peak in the chamber over the next hours
          </span>
        </div>
      )}
    </div>
  )
}

function IncidentCard({ inc }: { inc: Incident }) {
  const v = inc.latest
  const asserted = inc.status === 'asserted'
  const d = inc.dispatch
  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-4">
      <div className="flex items-baseline justify-between">
        <span className="eyebrow">Incident · opened {short(inc.opened_at)}</span>
        <button
          type="button"
          onClick={() => {
            useStore.getState().set({ follow: true })
            cameraApi.incident()
          }}
          className="font-mono text-[10.5px] text-fg-3 hover:text-water"
        >
          show ↗
        </button>
      </div>
      {v.severity.band && (
        <div className="grid grid-cols-2 gap-2">
          <div className="rounded-lg bg-white/[0.03] px-2.5 py-2">
            <div className="eyebrow">Severity</div>
            <div className="mt-0.5 text-[14px] font-medium capitalize text-fg">{v.severity.band}</div>
            <div className="font-mono text-[10.5px] text-fg-3">~{v.severity.flow_area_left_pct}% of flow area left</div>
          </div>
          <div className="rounded-lg bg-white/[0.03] px-2.5 py-2">
            <div className="eyebrow">Judged at</div>
            <div className="mt-0.5 text-[14px] font-medium text-fg">{short(v.at)}</div>
            <div className="font-mono text-[10.5px] text-fg-3">revised every 30 min</div>
          </div>
        </div>
      )}
      <Signature v={v} />
      {v.candidates.length > 0 && <Shortlist v={v} asserted={asserted} />}
      <Gate v={v} />
      {asserted && inc.recommendation ? (
        <div className="space-y-1.5">
          <div className="flex items-center gap-1.5">
            <Chip p="confirmed_incident" />
            <span className="text-[11px] text-fg-3">asserted from measured readings</span>
          </div>
          <RecommendationCard rec={inc.recommendation} />
        </div>
      ) : (
        asserted && d && <Crew v={d} />
      )}
      {asserted && d && d.tick !== v.tick && (
        <p className="text-[11px] text-fg-3">Crew plan from {short(d.at)}, when the gate first asserted.</p>
      )}
    </motion.div>
  )
}

export function VerdictPanel() {
  const latest = useStore((s) => s.latest)
  const incident = useStore((s) => s.incident)
  const meta = useStore((s) => s.meta)
  const hd = headline(latest?.state, incident)
  const t = TONE[hd.tone]
  const past = incident?.past ?? []

  return (
    <section aria-label="Verdict" className="space-y-5 px-4 py-4">
      <div>
        <div className={`inline-flex items-center gap-2 rounded-full px-2.5 py-1 ${t.bg}`}>
          <span className={`live-dot ${t.dot}`} />
          <span className={`font-mono text-[10.5px] font-medium uppercase tracking-[0.14em] ${t.text}`}>
            {hd.title}
          </span>
        </div>
        <motion.p
          key={hd.title}
          initial={{ opacity: 0.4 }}
          animate={{ opacity: 1 }}
          className="mt-2.5 text-[13px] leading-relaxed text-fg-2"
        >
          {hd.body}
        </motion.p>
      </div>

      {latest && meta && <EvidenceMeter energy={latest.energy} threshold={latest.threshold} />}

      <LifecyclePanel inc={incident && incident.status !== 'dismissed' ? incident : incident?.lifecycle?.state === 'dismissed' ? incident : null} />

      {/* keyed by incident, so a new incident replaces the card rather than
          animating out an old one that a seek has already discarded */}
      {incident && incident.status !== 'dismissed' && <IncidentCard key={incident.id} inc={incident} />}

      {incident?.status === 'dismissed' && (
        <div className="rounded-lg border border-line bg-white/[0.02] p-3 text-[12px] text-fg-2">
          <div className="eyebrow mb-1">Last anomaly · dismissed</div>
          {short(incident.opened_at)} to {incident.closed_at ? short(incident.closed_at) : '–'}.{' '}
          {sentence(incident.latest.gate.reason)} Nobody was sent.
        </div>
      )}
      {latest && <WorkList />}
      {latest && <LiveForecastCard />}
      {past.length > 0 && (
        <div>
          <div className="eyebrow mb-1.5">Earlier</div>
          <ul className="space-y-1.5">
            {past.map((p) => (
              <li key={p.opened_at} className="text-[11.5px] leading-relaxed text-fg-3">
                <span className="text-fg-2">{short(p.opened_at)}</span> · {p.status === 'asserted' ? 'blockage asserted' : 'anomaly dismissed'}. {sentence(p.reason)}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
