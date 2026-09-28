import { useEffect, useState } from 'react'
import { stamp } from '../lib/format'
import { useStore } from '../store'
import { useCrawlerTarget } from '../three/crawlerTarget'
import { crawlerState } from '../three/shared'

// Laid out like the overlay on a sewer CCTV survey, because that is what a
// crew would be looking at: where the camera is, how far in, what it sees.
export function CrawlerHud() {
  const { pipe, blocked, reason } = useCrawlerTarget()
  const latest = useStore((s) => s.latest)
  const closeCrawler = useStore((s) => s.closeCrawler)
  const [, force] = useState(0)

  useEffect(() => {
    let raf = 0
    let last = 0
    const loop = (t: number) => {
      if (t - last > 90) {
        last = t
        force((n) => n + 1)
      }
      raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && closeCrawler()
    window.addEventListener('keydown', esc)
    return () => {
      cancelAnimationFrame(raf)
      window.removeEventListener('keydown', esc)
    }
  }, [closeCrawler])

  if (!pipe) return null
  const l = pipe.link
  const c = crawlerState
  const d = Math.round(l.d * 1000)

  return (
    <div className="pointer-events-none absolute inset-0 font-mono text-[12px] text-[#f4f1e6]">
      <div
        className="absolute inset-0"
        style={{
          background:
            'repeating-linear-gradient(0deg, rgba(0,0,0,0.12) 0 1px, transparent 1px 3px), radial-gradient(ellipse at center, transparent 55%, rgba(0,0,0,0.65) 100%)',
        }}
      />
      <div className="absolute left-5 top-4 space-y-0.5 [text-shadow:0_1px_2px_#000]">
        <div className="flex items-center gap-2">
          <span className="live-dot text-alarm" /> <span className="tracking-[0.18em]">CRAWLER CAM 1</span>
        </div>
        <div>{l.us} → {l.ds}</div>
        <div>DN {d} · {l.len.toFixed(1)} m · FALL {(l.slope * 1000).toFixed(1)}‰</div>
      </div>
      <div className="absolute right-5 top-4 text-right [text-shadow:0_1px_2px_#000]">
        <div>{c.source === 'forecast' ? c.label.toUpperCase() : latest ? stamp(latest.t) : ''}</div>
        <div className={c.source === 'forecast' ? 'text-[#c4b5fd]' : 'text-[#cfd6c4]'}>
          {c.source === 'forecast' ? 'FORECAST' : 'TWIN NOW (SIMULATED)'} water {(c.water * 100).toFixed(0)} cm · {Math.abs(c.velocity).toFixed(2)} m/s
        </div>
        <div className="text-[10.5px] text-[#9aa39a]">not a camera: drawn from the {c.source === 'forecast' ? 'forecast' : 'healthy'} twin</div>
      </div>
      <div className="absolute bottom-16 left-5 [text-shadow:0_1px_2px_#000]">
        <div className="text-[28px] leading-none tracking-tight">{c.distance.toFixed(2)} m</div>
        <div className="mt-1 text-[#cfd6c4]">from {l.us} · pan {Math.round((c.yaw * 180) / Math.PI)}° tilt {Math.round((c.pitch * 180) / Math.PI)}°</div>
      </div>
      <div className="absolute left-1/2 top-1/2 h-5 w-5 -translate-x-1/2 -translate-y-1/2 opacity-60">
        <div className="absolute left-1/2 top-0 h-full w-px bg-[#f4f1e6]" />
        <div className="absolute left-0 top-1/2 h-px w-full bg-[#f4f1e6]" />
      </div>
      {blocked && (
        <div className="absolute bottom-16 right-5 max-w-[320px] rounded-md border border-alarm/50 bg-black/60 p-2.5 text-right text-[11.5px] leading-relaxed">
          <div className="text-alarm">{reason}</div>
          <div className="text-[#cfd6c4]">
            Drawn part way along because the twin names the pipe, not the metre. The mound is sized to the estimated
            severity; its look is illustrative.
          </div>
        </div>
      )}
      <div className="pointer-events-auto absolute bottom-4 left-1/2 flex -translate-x-1/2 items-center gap-2 font-sans">
        <button
          type="button"
          onClick={() => (crawlerState.moving = !crawlerState.moving)}
          className="rounded-lg border border-white/20 bg-black/50 px-3 py-1.5 text-[12px] backdrop-blur hover:bg-black/70"
        >
          {c.moving ? 'Stop crawler' : 'Crawl'}
        </button>
        <span className="rounded-lg bg-black/40 px-2.5 py-1.5 text-[11px] text-[#cfd6c4] backdrop-blur">
          W / S move · drag to look · space stop
        </span>
        <button
          type="button"
          onClick={closeCrawler}
          className="rounded-lg bg-[#f4f1e6] px-3 py-1.5 text-[12px] font-medium text-black hover:bg-white"
        >
          Back to overview (Esc)
        </button>
      </div>
    </div>
  )
}
