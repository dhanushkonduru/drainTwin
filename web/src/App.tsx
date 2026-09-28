import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useState } from 'react'
import { joinRoom } from './collab/room'
import { useStore } from './store'
import { Stage } from './three/Overview'
import { ChamberCard } from './ui/ChamberCard'
import { CrawlerHud } from './ui/CrawlerHud'
import { DrillPanel } from './ui/DrillPanel'
import { ForecastPanel } from './ui/ForecastPanel'
import { ForecastTimeline } from './ui/ForecastTimeline'
import { ProvenanceLegend } from './ui/Provenance'
import { Labels } from './ui/Labels'
import { PipeCard } from './ui/PipeCard'
import { Legend, SceneControls } from './ui/SceneControls'
import { SensorRail } from './ui/SensorRail'
import { Timeline } from './ui/Timeline'
import { TopBar } from './ui/TopBar'
import { VerdictPanel } from './ui/VerdictPanel'

function Intro() {
  const feed = useStore((s) => s.feed)
  const [open, setOpen] = useState(() => {
    try {
      return localStorage.getItem('dt-intro') !== 'seen'
    } catch {
      return true
    }
  })
  const close = () => {
    setOpen(false)
    try {
      localStorage.setItem('dt-intro', 'seen')
    } catch {
      /* private mode */
    }
  }
  return (
    <AnimatePresence>
      {open && feed === 'replay' && (
        <motion.div
          initial={{ opacity: 0, y: -6 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -6 }}
          className="glass pointer-events-auto max-w-[560px] rounded-xl p-4"
        >
          <div className="eyebrow">What you are watching</div>
          <p className="mt-1.5 text-[13px] leading-relaxed text-fg-2">
            Eleven days of real readings from ten instruments under Bellinge, Odense, replayed at an hour a second.
            Beside every meter, a healthy twin says what it <em>should</em> read for the rain that fell. When the
            two part company during a storm by more than the meters&apos; own noise, the gate decides whether a
            blocked pipe explains it better than a broken meter, wrong rain or a model out of tune. Only then is a
            crew planned.
          </p>
          <p className="mt-1.5 text-[12px] text-fg-3">
            The city&apos;s records say one pipe was blocked from 23 to 28 July. The detector is never told.
          </p>
          <button type="button" onClick={close} className="mt-3 rounded-lg bg-fg px-3 py-1.5 text-[12.5px] font-medium text-ink-950">
            Got it
          </button>
        </motion.div>
      )}
    </AnimatePresence>
  )
}

function Loading() {
  const phase = useStore((s) => s.phase)
  const error = useStore((s) => s.error)
  if (phase === 'ready') return null
  return (
    <div className="absolute inset-0 z-30 grid place-items-center bg-ink-950">
      <div className="max-w-md px-6 text-center">
        {phase === 'loading' ? (
          <>
            <div className="mx-auto mb-4 h-8 w-8 animate-spin rounded-full border-2 border-water/20 border-t-water" />
            <div className="eyebrow">Loading the twin</div>
            <p className="mt-2 text-[12.5px] text-fg-3">
              Network geometry, the signature library and the evidence thresholds. The first load takes a few seconds.
            </p>
          </>
        ) : (
          <>
            <div className="eyebrow !text-alarm">Could not start</div>
            <p className="mt-2 text-[13px] text-fg-2">{error}</p>
            <p className="mt-2 font-mono text-[11.5px] text-fg-3">./.venv/bin/python scripts/serve.py</p>
          </>
        )}
      </div>
    </div>
  )
}

export default function App() {
  const view = useStore((s) => s.view)
  const feed = useStore((s) => s.feed)
  const mode = useStore((s) => s.mode)
  const phase = useStore((s) => s.phase)
  const init = useStore((s) => s.init)
  useEffect(() => {
    void init()
  }, [init])
  useEffect(() => {
    if (phase === 'ready') joinRoom()
  }, [phase])

  const overview = view === 'overview'

  return (
    <div className="flex min-h-dvh flex-col lg:h-dvh lg:overflow-hidden">
      <TopBar />
      <main className="relative flex flex-col lg:min-h-0 lg:flex-1">
        <div className="relative z-0 h-[58vh] min-h-[340px] lg:absolute lg:inset-0 lg:h-auto">
          <Stage />
          {overview && <Labels />}
          {!overview && <CrawlerHud />}
          {overview && (
            <>
              <div className="pointer-events-none absolute inset-x-3 top-3 z-10 flex flex-col items-center gap-2 lg:left-[324px] lg:right-[404px]">
                <SceneControls />
                <Intro />
              </div>
              <div className="pointer-events-none absolute bottom-3 left-3 z-10 flex flex-col gap-2 lg:left-[324px]">
                <PipeCard />
                <ChamberCard />
              </div>
              <div className="pointer-events-none absolute bottom-3 right-3 z-10 hidden flex-col items-end gap-2 md:flex lg:right-[404px]">
                <ProvenanceLegend
                  only={mode === 'forecast' ? ['simulated_current', 'forecast', 'predicted_risk', 'recommended_action'] : ['measured', 'simulated_current', 'confirmed_incident', 'recommended_action']}
                />
                <Legend />
              </div>
            </>
          )}
          <Loading />
        </div>

        {overview && (
          <>
            <aside className="glass relative m-3 flex max-h-[70vh] flex-col overflow-hidden rounded-2xl lg:absolute lg:bottom-3 lg:left-3 lg:top-3 lg:m-0 lg:max-h-none lg:w-[300px]">
              <SensorRail />
            </aside>
            <aside className="glass scroll-thin relative m-3 mt-0 overflow-y-auto rounded-2xl lg:absolute lg:bottom-3 lg:right-3 lg:top-3 lg:m-0 lg:w-[380px]">
              {mode === 'forecast' ? (
                <ForecastPanel />
              ) : (
                <>
                  {feed === 'drill' && <DrillPanel />}
                  <VerdictPanel />
                </>
              )}
            </aside>
          </>
        )}
      </main>
      <footer className="h-[132px] shrink-0 border-t border-line bg-ink-950/95">
        {mode === 'forecast' ? <ForecastTimeline /> : <Timeline />}
      </footer>
    </div>
  )
}
