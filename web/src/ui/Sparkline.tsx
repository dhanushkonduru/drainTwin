import { useEffect, useRef } from 'react'

// Measured against modelled over the detector's window, drawn on a canvas so
// ten of them can redraw every tick without touching the DOM.
export function Sparkline({
  observed,
  twin,
  to,
  span,
  color,
  height = 34,
}: {
  observed: Float32Array
  twin: Float32Array
  to: number
  span: number
  color: string
  height?: number
}) {
  const ref = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    const cv = ref.current
    if (!cv) return
    const dpr = Math.min(window.devicePixelRatio || 1, 2)
    const w = cv.clientWidth
    const h = height
    if (cv.width !== w * dpr) cv.width = w * dpr
    if (cv.height !== h * dpr) cv.height = h * dpr
    const g = cv.getContext('2d')!
    g.setTransform(dpr, 0, 0, dpr, 0, 0)
    g.clearRect(0, 0, w, h)
    if (to < 0) return
    const from = Math.max(0, to - span + 1)
    let lo = Infinity
    let hi = -Infinity
    for (let i = from; i <= to; i++) {
      for (const v of [observed[i], twin[i]]) {
        if (Number.isFinite(v)) {
          lo = Math.min(lo, v)
          hi = Math.max(hi, v)
        }
      }
    }
    if (!Number.isFinite(lo)) return
    const pad = Math.max((hi - lo) * 0.15, 0.02)
    lo -= pad
    hi += pad
    const X = (i: number) => ((i - (to - span + 1)) / (span - 1)) * (w - 2) + 1
    const Y = (v: number) => h - 2 - ((v - lo) / (hi - lo)) * (h - 4)

    // the gap between them, shaded
    g.beginPath()
    let open = false
    for (let i = from; i <= to; i++) {
      const o = observed[i]
      if (!Number.isFinite(o)) continue
      if (!open) {
        g.moveTo(X(i), Y(o))
        open = true
      } else g.lineTo(X(i), Y(o))
    }
    for (let i = to; i >= from; i--) {
      const o = observed[i]
      if (!Number.isFinite(o)) continue
      g.lineTo(X(i), Y(twin[i]))
    }
    g.closePath()
    g.fillStyle = color + '26'
    g.fill()

    // the healthy twin, dashed
    g.setLineDash([3, 3])
    g.strokeStyle = 'rgba(69,208,240,0.75)'
    g.lineWidth = 1.2
    g.beginPath()
    for (let i = from; i <= to; i++) {
      const v = twin[i]
      if (i === from) g.moveTo(X(i), Y(v))
      else g.lineTo(X(i), Y(v))
    }
    g.stroke()
    g.setLineDash([])

    // what the instrument read
    g.strokeStyle = '#e8eef4'
    g.lineWidth = 1.4
    g.beginPath()
    open = false
    for (let i = from; i <= to; i++) {
      const v = observed[i]
      if (!Number.isFinite(v)) {
        open = false
        continue
      }
      if (!open) {
        g.moveTo(X(i), Y(v))
        open = true
      } else g.lineTo(X(i), Y(v))
    }
    g.stroke()

    const last = observed[to]
    if (Number.isFinite(last)) {
      g.fillStyle = color
      g.beginPath()
      g.arc(X(to), Y(last), 2.4, 0, Math.PI * 2)
      g.fill()
    }
  })

  return <canvas ref={ref} className="block w-full" style={{ height }} />
}
