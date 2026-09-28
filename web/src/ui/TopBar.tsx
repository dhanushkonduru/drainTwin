import { useState } from 'react'
import { stamp } from '../lib/format'
import type { FeedName } from '../lib/types'
import { SPEEDS, useStore } from '../store'
import { XRButton } from '../xr/XRButton'
import { RoomBar } from './RoomBar'

function Segmented<T extends string | number>({
  value,
  options,
  onChange,
  label,
}: {
  value: T
  options: { value: T; label: string; title?: string; disabled?: boolean }[]
  onChange: (v: T) => void
  label: string
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex rounded-lg border border-line bg-white/[0.02] p-0.5">
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          disabled={o.disabled}
          title={o.title}
          onClick={() => onChange(o.value)}
          className={`whitespace-nowrap rounded-md px-2.5 py-1 text-[12px] transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
            value === o.value ? 'bg-white/[0.09] text-fg' : 'text-fg-2 hover:text-fg'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

function Mark() {
  return (
    <svg width="22" height="22" viewBox="0 0 32 32" aria-hidden>
      <rect width="32" height="32" rx="8" fill="#0d1117" stroke="rgba(148,163,184,0.2)" />
      <path d="M6 20c3 0 3-3 6-3s3 3 6 3 3-3 6-3" fill="none" stroke="#45D0F0" strokeWidth="2.4" strokeLinecap="round" />
      <circle cx="16" cy="10" r="3" fill="#FF5A3C" />
    </svg>
  )
}

export function TopBar() {
  const feed = useStore((s) => s.feed)
  const feeds = useStore((s) => s.feeds)
  const meta = useStore((s) => s.meta)
  const latest = useStore((s) => s.latest)
  const playing = useStore((s) => s.playing)
  const connecting = useStore((s) => s.connecting)
  const speed = useStore((s) => s.speed)
  const fault = useStore((s) => s.fault)
  const view = useStore((s) => s.view)
  const selectedPipe = useStore((s) => s.selectedPipe)
  const reports = useStore((s) => s.reports)
  const mode = useStore((s) => s.mode)
  const { setFeed, toggle, setSpeed, seek, openCrawler, closeCrawler, setMode } = useStore.getState()
  const [menu, setMenu] = useState(false)

  const canPlay = !(feed === 'drill' && !fault) && mode === 'live'
  const ready = (n: FeedName) => feeds.find((f) => f.name === n && !f.error)

  return (
    <header className="relative z-20 flex h-14 shrink-0 items-center gap-3 border-b border-line bg-ink-950/80 px-4 backdrop-blur">
      <div className="flex shrink-0 items-center gap-2.5 pr-2">
        <Mark />
        <div className="leading-tight">
          <div className="text-[14px] font-semibold tracking-tight">HYDROLOCATE</div>
          <div className="hidden whitespace-nowrap font-mono text-[10px] text-fg-3 xl:block">DrainTwin engine · Bellinge DK</div>
        </div>
      </div>

      <Segmented<'live' | 'forecast'>
        label="Mode"
        value={mode}
        onChange={(v) => setMode(v)}
        options={[
          { value: 'live', label: 'Live', title: 'Readings judged against the healthy twin as they arrive' },
          { value: 'forecast', label: 'Forecast', title: 'The forecast twin: scenarios, risk and work before the storm' },
        ]}
      />

      <Segmented<FeedName>
        label="Feed"
        value={feed}
        onChange={(v) => void setFeed(v)}
        options={[
          { value: 'replay', label: 'Real · July 2020', title: 'Recorded instruments around a documented blockage', disabled: !ready('replay') },
          { value: 'drill', label: 'Drill · block a pipe', title: 'Hide a blockage in any pipe and see if the twin finds it', disabled: !ready('drill') },
        ]}
      />

      <div className="mx-auto flex shrink-0 items-center gap-3">
        <button
          type="button"
          onClick={() => void seek(-1)}
          disabled={!canPlay}
          className="grid h-8 w-8 place-items-center rounded-lg border border-line text-fg-2 hover:text-fg disabled:opacity-40"
          aria-label="Back to the start"
          title="Back to the start"
        >
          <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden><path d="M2 1v10M10 1 4 6l6 5z" fill="currentColor" stroke="currentColor" strokeWidth="1.2" strokeLinejoin="round" /></svg>
        </button>
        <button
          type="button"
          onClick={toggle}
          disabled={!canPlay}
          className="grid h-9 w-9 place-items-center rounded-full bg-fg text-ink-950 transition-transform hover:scale-105 disabled:opacity-40"
          aria-label={playing ? 'Pause' : 'Play'}
        >
          {playing ? (
            <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden><rect x="2" y="1" width="3" height="10" rx="0.8" fill="currentColor" /><rect x="7" y="1" width="3" height="10" rx="0.8" fill="currentColor" /></svg>
          ) : (
            <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden><path d="M3 1.2v9.6L10.5 6z" fill="currentColor" /></svg>
          )}
        </button>
        <div className="min-w-[170px]">
          <div className="flex items-center gap-2">
            <span className={`live-dot ${playing ? (connecting ? 'text-amber' : 'text-alarm') : 'text-fg-3'}`} />
            <span className="font-mono text-[10px] uppercase tracking-[0.16em] text-fg-3">
              {playing ? (meta?.synthetic ? 'drill · streaming' : 'replay · streaming') : 'paused'}
            </span>
          </div>
          <div className="num text-[15px] font-medium text-fg">
            {latest ? stamp(latest.t) : meta ? stamp(meta.start.replace(' ', 'T')) : '–'}
          </div>
        </div>
        <div className="hidden 2xl:block">
        <Segmented<number>
          label="Speed"
          value={speed}
          onChange={setSpeed}
          options={SPEEDS.map((s) => ({ value: s.tps, label: s.label }))}
        />
        </div>
        <select
          aria-label="Speed"
          value={speed}
          onChange={(e) => setSpeed(Number(e.target.value))}
          className="rounded-lg border border-line bg-ink-900 px-2 py-1 text-[12px] text-fg-2 2xl:hidden"
        >
          {SPEEDS.map((s) => (
            <option key={s.tps} value={s.tps}>{s.label}</option>
          ))}
        </select>
      </div>

      <Segmented<'overview' | 'crawler'>
        label="Camera"
        value={view}
        onChange={(v) => (v === 'overview' ? closeCrawler() : selectedPipe && openCrawler(selectedPipe))}
        options={[
          { value: 'overview', label: 'Overview', title: 'Third person: the network, the meters and the crew' },
          { value: 'crawler', label: 'Crawler cam', title: selectedPipe ? 'First person, inside the selected pipe' : 'Select a pipe first', disabled: !selectedPipe && view !== 'crawler' },
        ]}
      />

      <XRButton />
      <RoomBar />
      <div className="relative">
        <button
          type="button"
          onClick={() => setMenu((m) => !m)}
          className="whitespace-nowrap rounded-lg border border-line px-2.5 py-1.5 text-[12px] text-fg-2 hover:text-fg"
          aria-expanded={menu}
        >
          Reports ▾
        </button>
        {menu && (
          <div className="glass absolute right-0 top-10 w-72 rounded-xl p-1.5" onMouseLeave={() => setMenu(false)}>
            {reports.map((r) => (
              <a
                key={r.file}
                href={`/reports/${r.file}`}
                target="_blank"
                rel="noreferrer"
                className="block rounded-lg px-3 py-2 hover:bg-white/[0.05]"
              >
                <div className="text-[12.5px] text-fg">{r.title}</div>
                <div className="text-[11px] leading-snug text-fg-3">{r.blurb}</div>
              </a>
            ))}
          </div>
        )}
      </div>
    </header>
  )
}
