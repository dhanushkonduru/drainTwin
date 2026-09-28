import { useLayoutEffect, useMemo, type ReactNode } from 'react'
import * as THREE from 'three'
import { dayLabel, pct, pipeName, signed, TOOL } from '../lib/format'
import { useStore } from '../store'
import { anchors, elements } from '../three/labels'
import { residualColor, useWorld } from '../three/shared'
import { sensorPins } from '../three/world'

type Tone = 'alarm' | 'amber' | 'crew' | 'plain'

interface Label {
  id: string
  at: THREE.Vector3
  body: ReactNode
}

const TONE: Record<Tone, string> = {
  alarm: 'text-alarm border-alarm/45',
  amber: 'text-amber border-amber/45',
  crew: 'text-crew border-crew/45',
  plain: 'text-fg border-line-strong',
}

function Tag({ tone, title, lines }: { tone: Tone; title: string; lines?: string[] }) {
  return (
    <div className={`min-w-max rounded-md border bg-ink-900/92 px-2.5 py-1.5 shadow-xl backdrop-blur-sm ${TONE[tone]}`}>
      <div className="font-mono text-[10.5px] font-medium uppercase tracking-[0.12em]">{title}</div>
      {lines?.filter(Boolean).map((l) => (
        <div key={l} className="mt-0.5 font-mono text-[10.5px] text-fg-2">{l}</div>
      ))}
    </div>
  )
}

export function Labels() {
  const world = useWorld()
  const meta = useStore((s) => s.meta)
  const latest = useStore((s) => s.latest)
  const incident = useStore((s) => s.incident)
  const hoverSensor = useStore((s) => s.hoverSensor)
  const selectedSensor = useStore((s) => s.selectedSensor)
  const showRecords = useStore((s) => s.showRecords)
  const ended = useStore((s) => s.ended)
  const truth = useStore((s) => s.truth)
  const revealed = useStore((s) => s.revealed)
  const fault = useStore((s) => s.fault)
  // In forecast mode the scene shows the future; present-tense measurements
  // and the live incident are left to the panels so they are not read as part
  // of the forecast picture.
  const forecast = useStore((s) => s.mode === 'forecast')

  const pins = useMemo(() => (world && meta ? sensorPins(world, meta) : []), [world, meta])

  const labels: Label[] = []
  if (world && meta && !forecast) {
    for (const pin of pins) {
      const z = latest?.z[pin.index] ?? 0
      const missing = latest ? latest.observed[pin.index] == null && pin.kind === 'level' : false
      const focus = hoverSensor === pin.channel || selectedSensor === pin.channel
      if (!(focus || (!missing && Math.abs(z) >= 3))) continue
      const c = '#' + residualColor(missing ? NaN : z).getHexString()
      labels.push({
        id: `s:${pin.channel}`,
        at: pin.top.clone().add(new THREE.Vector3(0, 9, 0)),
        body: (
          <div className="whitespace-nowrap rounded-md border border-line-strong bg-ink-900/90 px-2 py-1 font-mono text-[10.5px] shadow-lg">
            <span className="text-fg-2">{pin.label}</span>{' '}
            <span style={{ color: c }}>{missing ? 'no data' : `${signed(z)}σ ${z > 0 ? '↑' : '↓'}`}</span>
          </div>
        ),
      })
    }

    const inc = incident && incident.status !== 'dismissed' ? incident : null
    const asserted = inc?.status === 'asserted'
    const cands = inc?.latest.candidates ?? []
    const top = cands.length ? world.pipeById.get(cands[0].conduit) : undefined
    if (inc && top) {
      labels.push({
        id: 'cand',
        at: top.mid.clone().add(new THREE.Vector3(0, 28, 0)),
        body: (
          <Tag
            tone={asserted ? 'alarm' : 'amber'}
            title={asserted ? 'Blockage · shortlist' : 'Evaluating'}
            lines={cands.slice(0, 3).map((c) => `${pct(c.probability)}  ${pipeName(c.conduit)}`)}
          />
        ),
      })
    }
    const a = inc?.dispatch?.access
    const rec = inc?.recommendation
    const chamberId = rec?.chamber ?? a?.open_chamber
    const ch = chamberId ? world.nodes.get(chamberId) : undefined
    if (asserted && ch && (rec || a)) {
      const tool = rec?.tool ?? a!.tool
      const total = rec?.minutes.total ?? a!.minutes.total
      const cover = rec?.covered_probability ?? a!.probability_covered
      labels.push({
        id: 'crew',
        at: new THREE.Vector3(ch.x, world.Y(ch.ground) + 64, -ch.y),
        body: (
          <Tag
            tone={rec?.status === 'refused' ? 'plain' : 'crew'}
            title={rec?.status === 'refused' ? 'No safe plan' : `Open ${chamberId}`}
            lines={[`${TOOL[tool ?? ''] ?? tool} · ${Math.round(total ?? 0)} min`,
              `covers ${pct(cover)} of the shortlist`,
              rec?.safety ? (rec.safety.allowed ? 'safety check passed' : 'safety check refused') : '']}
          />
        ),
      })
    }

    const doc = meta.documented
    const docPipe = doc ? world.pipeById.get(doc.conduit) : undefined
    if (doc && docPipe && (showRecords || ended)) {
      labels.push({
        id: 'doc',
        at: docPipe.mid.clone().add(new THREE.Vector3(-26, 50, 0)),
        body: <Tag tone="plain" title="City records" lines={[`blocked ${dayLabel(doc.start)} to ${dayLabel(doc.end)}`]} />,
      })
    }
    const truthVisible = !!truth && (revealed || ended || fault !== 'random')
    const tp = truthVisible && truth ? world.pipeById.get(truth) : undefined
    if (tp) {
      labels.push({
        id: 'truth',
        at: tp.mid.clone().add(new THREE.Vector3(22, 44, 0)),
        body: <Tag tone="plain" title="Hidden blockage" lines={[pipeName(tp.id), 'never shown to the detector']} />,
      })
    }
  }

  const ids = labels.map((l) => l.id).join('|')
  useLayoutEffect(() => {
    const keep = new Set(labels.map((l) => l.id))
    for (const l of labels) anchors.set(l.id, l.at)
    for (const k of [...anchors.keys()]) if (!keep.has(k)) anchors.delete(k)
  })

  return (
    <div className="pointer-events-none absolute inset-0 overflow-hidden" data-labels={ids}>
      {labels.map((l) => (
        <div
          key={l.id}
          ref={(el) => {
            if (el) elements.set(l.id, el)
            else elements.delete(l.id)
          }}
          className="absolute left-0 top-0 will-change-transform"
          style={{ visibility: 'hidden' }}
        >
          {l.body}
        </div>
      ))}
    </div>
  )
}
