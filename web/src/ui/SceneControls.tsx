import { useStore } from '../store'
import { cameraApi } from '../three/shared'

const btn =
  'rounded-md px-2.5 py-1 text-[11.5px] text-fg-2 transition-colors hover:bg-white/[0.06] hover:text-fg'

export function SceneControls() {
  const lens = useStore((s) => s.lens)
  const follow = useStore((s) => s.follow)
  const incident = useStore((s) => s.incident)
  const set = useStore((s) => s.set)
  const hasIncident = !!incident && incident.status !== 'dismissed'

  return (
    <div className="pointer-events-auto flex flex-wrap items-center gap-2">
      <div className="glass flex items-center gap-0.5 rounded-lg p-0.5">
        <button type="button" className={btn} onClick={() => cameraApi.frame('home')}>Meters</button>
        <button type="button" className={btn} onClick={() => cameraApi.frame('G71')}>G71</button>
        <button type="button" className={btn} onClick={() => cameraApi.frame('G80')}>G80</button>
        <button type="button" className={btn} onClick={() => cameraApi.frame('studied')}>Both districts</button>
        <button type="button" className={btn} onClick={() => cameraApi.frame('all')}>City</button>
        {hasIncident && (
          <button
            type="button"
            className={`${btn} text-alarm`}
            onClick={() => {
              set({ follow: true })
              cameraApi.incident()
            }}
          >
            Incident
          </button>
        )}
      </div>
      <div className="glass flex items-center gap-0.5 rounded-lg p-0.5">
        {(['live', 'coverage'] as const).map((l) => (
          <button
            key={l}
            type="button"
            aria-pressed={lens === l}
            onClick={() => set({ lens: l })}
            className={`${btn} ${lens === l ? 'bg-white/[0.09] text-fg' : ''}`}
            title={l === 'live' ? 'Water and evidence as they happen' : 'Which pipes the meters can see at all'}
          >
            {l === 'live' ? 'Live' : 'Coverage'}
          </button>
        ))}
      </div>
      <button
        type="button"
        aria-pressed={follow}
        onClick={() => set({ follow: !follow })}
        className={`glass rounded-lg px-2.5 py-1.5 text-[11.5px] ${follow ? 'text-water' : 'text-fg-3'}`}
        title="Let the camera frame each new incident"
      >
        {follow ? '● Follow' : '○ Follow'}
      </button>
    </div>
  )
}

export function Legend() {
  const lens = useStore((s) => s.lens)
  const feed = useStore((s) => s.feed)
  const fault = useStore((s) => s.fault)
  const mode = useStore((s) => s.mode)
  const coverage = lens === 'coverage' || (feed === 'drill' && !fault)
  const item = 'flex items-center gap-1.5'
  return (
    <div className="glass pointer-events-auto flex flex-wrap items-center gap-x-4 gap-y-1 rounded-lg px-3 py-2 text-[11px] text-fg-2">
      {mode === 'forecast' ? (
        // the provenance legend above says what the forecast colours mean;
        // the live legend's cyan water would contradict it here
        <span className={item}><i className="h-1.5 w-4 rounded-full bg-[#a78bfa]" /> water, forecast median</span>
      ) : coverage ? (
        <>
          <span className={item}><i className="h-1.5 w-4 rounded-full bg-water" /> a meter would see a blockage</span>
          <span className={item}><i className="h-1.5 w-4 rounded-full bg-[#e0925c]" /> blind spot</span>
        </>
      ) : (
        <>
          <span className={item}><i className="h-1.5 w-4 rounded-full bg-water" /> water, healthy twin</span>
          <span className={item}><i className="h-2 w-2 rounded-full bg-fg" /> measured level</span>
          <span className={item}><i className="h-2 w-2 rounded-full border border-fg" /> twin level</span>
          <span className={item}><i className="h-2 w-2 rounded-full bg-amber" /> residual σ</span>
          <span className={item}><i className="h-1.5 w-4 rounded-full bg-alarm" /> suspected pipe</span>
          <span className={item}><i className="h-1.5 w-4 rounded-full bg-crew" /> crew route</span>
        </>
      )}
      <span className="text-fg-3">heights ×2.5 · pipes ×3.2</span>
    </div>
  )
}
