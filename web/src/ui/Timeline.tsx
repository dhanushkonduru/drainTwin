import { useEffect, useMemo, useRef, useState } from 'react'
import { dayLabel, parts, short } from '../lib/format'
import type { FeedMeta } from '../lib/types'
import { useStore } from '../store'

const STATE_COL: Record<string, string> = {
  dry: '#1a222d',
  storm: '#1b5566',
  anomaly: '#f5b544',
  alarm: '#ff5a3c',
}

function stampAt(meta: FeedMeta, i: number) {
  const [d, t] = meta.start.split(' ')
  const base = new Date(`${d}T${t ?? '00:00:00'}Z`).getTime()
  const iso = new Date(base + i * meta.step_min * 60000).toISOString().slice(0, 19)
  return iso
}

// Storm onsets, from rain alone, as places worth jumping to.
function storms(meta: FeedMeta) {
  const out: number[] = []
  const r = meta.rain
  let last = -Infinity
  for (let i = 0; i < r.length; i++) {
    let s = 0
    for (let k = i; k < Math.min(r.length, i + 12); k++) s += r[k]
    if (s >= 1.0 && i - last > 72) {
      out.push(Math.max(0, i - 6))
      last = i
    }
  }
  return out
}

export function Timeline() {
  const meta = useStore((s) => s.meta)
  const buf = useStore((s) => s.buf)
  const version = useStore((s) => s.version)
  const cursor = useStore((s) => s.cursor)
  const showRecords = useStore((s) => s.showRecords)
  const ended = useStore((s) => s.ended)
  const seek = useStore((s) => s.seek)
  const set = useStore((s) => s.set)
  const ref = useRef<HTMLCanvasElement>(null)
  const wrap = useRef<HTMLDivElement>(null)
  const [hoverI, setHoverI] = useState<number | null>(null)
  const [dragI, setDragI] = useState<number | null>(null)

  const jumps = useMemo(() => (meta ? storms(meta) : []), [meta])
  // day lines for a long feed, two-hour lines for a short one
  const marks = useMemo(() => {
    if (!meta) return []
    const out: { i: number; label: string; strong: boolean }[] = []
    const long = meta.samples > 400
    for (let i = 0; i < meta.samples; i++) {
      const iso = stampAt(meta, i)
      const p = parts(iso)
      if (p.mm !== '00') continue
      if (p.hh === '00') out.push({ i, label: long ? dayLabel(iso) : '00:00', strong: true })
      else if (!long && Number(p.hh) % 2 === 0) out.push({ i, label: `${p.hh}:00`, strong: false })
    }
    return out
  }, [meta])
  const doc = meta?.documented
  const docRange = useMemo(() => {
    if (!meta || !doc) return null
    const toI = (iso: string) => {
      const a = new Date(meta.start.replace(' ', 'T') + 'Z').getTime()
      const b = new Date(iso.replace(' ', 'T') + 'Z').getTime()
      return Math.round((b - a) / (meta.step_min * 60000))
    }
    return [Math.max(0, toI(doc.start)), Math.min(meta.samples - 1, toI(doc.end))] as const
  }, [meta, doc])

  useEffect(() => {
    const cv = ref.current
    if (!cv || !meta || !buf) return
    const dpr = Math.min(window.devicePixelRatio || 1, 2)
    const w = cv.clientWidth
    const h = cv.clientHeight
    if (cv.width !== Math.round(w * dpr)) cv.width = Math.round(w * dpr)
    if (cv.height !== Math.round(h * dpr)) cv.height = Math.round(h * dpr)
    const g = cv.getContext('2d')!
    g.setTransform(dpr, 0, 0, dpr, 0, 0)
    g.clearRect(0, 0, w, h)
    const T = meta.samples
    const X = (i: number) => (i / (T - 1)) * w
    const shown = dragI ?? cursor

    // day grid
    g.font = '10px "Geist Mono", monospace'
    g.textBaseline = 'top'
    for (const mk of marks) {
      g.fillStyle = mk.strong ? 'rgba(148,163,184,0.10)' : 'rgba(148,163,184,0.06)'
      g.fillRect(Math.round(X(mk.i)), 0, 1, h)
      g.fillStyle = 'rgba(154,167,181,0.55)'
      g.fillText(mk.label, X(mk.i) + 4, h - 13)
    }

    // city records, when asked for or once the replay is over
    if (docRange && (showRecords || ended)) {
      const [a, b] = docRange
      g.fillStyle = 'rgba(255,255,255,0.04)'
      g.fillRect(X(a), 0, X(b) - X(a), h - 16)
      g.strokeStyle = 'rgba(255,255,255,0.35)'
      g.setLineDash([3, 3])
      g.strokeRect(X(a) + 0.5, 0.5, X(b) - X(a) - 1, h - 17)
      g.setLineDash([])
      g.fillStyle = 'rgba(232,238,244,0.7)'
      g.fillText('city records: pipe blocked', X(a) + 6, 4)
    }

    // rain, hanging from the top: known ahead, as a forecast would be
    const rainH = 24
    const rmax = Math.max(0.6, ...meta.rain)
    for (let i = 0; i < T; i++) {
      const r = meta.rain[i]
      if (r <= 0) continue
      const bh = Math.max(1, (r / rmax) * rainH)
      g.fillStyle = i <= shown ? 'rgba(69,208,240,0.75)' : 'rgba(69,208,240,0.22)'
      g.fillRect(X(i), 0, Math.max(1, w / T), bh)
    }

    // the evidence trace, only as far as it has been seen
    const top = 30
    const bottom = h - 22
    const emax = Math.max(12, ...Array.from(buf.threshold).filter(Number.isFinite).map((v) => v * 1.9))
    const EY = (e: number) => bottom - (Math.min(e, emax) / emax) * (bottom - top)

    // state strip
    for (let i = 0; i <= Math.min(shown, T - 1); i++) {
      const st = buf.state[i]
      if (!st) continue
      g.fillStyle = STATE_COL[st]
      g.fillRect(X(i), bottom + 2, Math.max(1, w / T + 0.5), 3)
    }

    // threshold
    g.strokeStyle = 'rgba(232,238,244,0.35)'
    g.setLineDash([4, 4])
    g.beginPath()
    let started = false
    for (let i = 0; i < T; i++) {
      const th = buf.threshold[i]
      const y = EY(Number.isFinite(th) ? th : meta.threshold)
      if (!started) {
        g.moveTo(X(i), y)
        started = true
      } else g.lineTo(X(i), y)
    }
    g.stroke()
    g.setLineDash([])

    // energy, coloured by whether it is over the line
    g.lineWidth = 1.6
    for (let i = 1; i <= Math.min(shown, T - 1); i++) {
      const a = buf.energy[i - 1]
      const b = buf.energy[i]
      if (!Number.isFinite(a) || !Number.isFinite(b)) continue
      const over = b >= buf.threshold[i]
      g.strokeStyle = over ? '#ff5a3c' : '#f5b544'
      g.beginPath()
      g.moveTo(X(i - 1), EY(a))
      g.lineTo(X(i), EY(b))
      g.stroke()
    }
    // soft fill under the trace
    g.globalAlpha = 0.12
    g.fillStyle = '#f5b544'
    g.beginPath()
    g.moveTo(0, bottom)
    for (let i = 0; i <= Math.min(shown, T - 1); i++) {
      const e = buf.energy[i]
      if (Number.isFinite(e)) g.lineTo(X(i), EY(e))
    }
    g.lineTo(X(Math.max(0, Math.min(shown, T - 1))), bottom)
    g.closePath()
    g.fill()
    g.globalAlpha = 1

    // not seen yet
    if (shown < T - 1) {
      g.fillStyle = 'rgba(5,7,10,0.55)'
      g.fillRect(X(Math.max(shown, 0)), rainH + 2, w - X(Math.max(shown, 0)), bottom - rainH)
    }

    // the cursor
    if (shown >= 0) {
      g.fillStyle = '#e8eef4'
      g.fillRect(Math.round(X(shown)) - 0.5, 0, 1.5, h - 16)
    }
    if (hoverI != null && dragI == null) {
      g.fillStyle = 'rgba(232,238,244,0.35)'
      g.fillRect(Math.round(X(hoverI)), 0, 1, h - 16)
    }
  }, [meta, buf, version, cursor, showRecords, ended, docRange, hoverI, dragI, marks])

  if (!meta) return null

  const indexAt = (clientX: number) => {
    const r = wrap.current!.getBoundingClientRect()
    const f = Math.max(0, Math.min(1, (clientX - r.left) / r.width))
    return Math.round(f * (meta.samples - 1))
  }

  return (
    <div className="flex h-full min-w-0 flex-col gap-1.5 px-4 pb-2.5 pt-2">
      <div className="flex items-center gap-2 overflow-x-auto whitespace-nowrap text-[11px]">
        <span className="eyebrow mr-1">Timeline</span>
        <span className="flex items-center gap-1 text-fg-3">
          <i className="inline-block h-2 w-2 rounded-sm bg-water/70" /> rain
        </span>
        <span className="flex items-center gap-1 text-fg-3">
          <i className="inline-block h-[2px] w-3 bg-amber" /> evidence
        </span>
        <span className="flex items-center gap-1 text-fg-3">
          <i className="inline-block h-0 w-3 border-t border-dashed border-fg-2" /> threshold
        </span>
        <span className="mx-1 h-3 w-px bg-line-strong" />
        {jumps.map((i) => (
          <button
            key={i}
            type="button"
            onClick={() => void seek(i)}
            className="rounded-full border border-line px-2 py-0.5 font-mono text-[10.5px] text-fg-2 hover:border-water/50 hover:text-water"
            title="jump to just before this storm"
          >
            storm {short(stampAt(meta, i + 6))}
          </button>
        ))}
        {doc && (
          <label className="ml-auto flex cursor-pointer items-center gap-1.5 text-fg-3 hover:text-fg-2">
            <input
              type="checkbox"
              className="accent-[#e8eef4]"
              checked={showRecords}
              onChange={(e) => set({ showRecords: e.target.checked })}
            />
            show city records
          </label>
        )}
      </div>
      <div
        ref={wrap}
        className="relative min-h-0 flex-1 cursor-ew-resize touch-none select-none"
        onPointerDown={(e) => {
          ;(e.target as HTMLElement).setPointerCapture(e.pointerId)
          setDragI(indexAt(e.clientX))
        }}
        onPointerMove={(e) => {
          const i = indexAt(e.clientX)
          setHoverI(i)
          if (dragI != null) setDragI(i)
        }}
        onPointerUp={(e) => {
          if (dragI != null) void seek(indexAt(e.clientX))
          setDragI(null)
        }}
        onPointerLeave={() => setHoverI(null)}
        role="slider"
        aria-label="Feed position"
        aria-valuemin={0}
        aria-valuemax={meta.samples - 1}
        aria-valuenow={Math.max(cursor, 0)}
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === 'ArrowRight') void seek(cursor + 12)
          if (e.key === 'ArrowLeft') void seek(cursor - 12)
        }}
      >
        <canvas ref={ref} className="absolute inset-0 h-full w-full" />
        {hoverI != null && (
          <div
            className="pointer-events-none absolute -top-1 -translate-x-1/2 -translate-y-full rounded border border-line-strong bg-ink-900 px-1.5 py-0.5 font-mono text-[10.5px] text-fg"
            style={{ left: `${(hoverI / (meta.samples - 1)) * 100}%` }}
          >
            {short(stampAt(meta, dragI ?? hoverI))}
          </div>
        )}
      </div>
    </div>
  )
}
