import { useStore } from '../store'
import { useWorld } from './shared'

// Which pipe the crawler is in, and whether there is reason to draw a
// blockage in it: a shortlisted pipe, the drill's hidden one once it is
// revealed, or the one the city's records name.
export function useCrawlerTarget() {
  const pipeId = useStore((s) => s.crawlerPipe)
  const incident = useStore((s) => s.incident)
  const truth = useStore((s) => s.truth)
  const revealed = useStore((s) => s.revealed)
  const ended = useStore((s) => s.ended)
  const fault = useStore((s) => s.fault)
  const meta = useStore((s) => s.meta)
  const showRecords = useStore((s) => s.showRecords)
  const world = useWorld()
  const pipe = pipeId && world ? world.pipeById.get(pipeId) ?? null : null
  const cand = incident && incident.status !== 'dismissed'
    ? incident.latest.candidates.find((c) => c.conduit === pipeId) : undefined
  const isTruth = !!truth && truth === pipeId && (revealed || ended || fault !== 'random')
  const isDoc = !!meta?.documented && meta.documented.conduit === pipeId && (showRecords || ended)
  const blocked = !!cand || isTruth || isDoc
  const severity = incident?.latest.severity.estimate ?? meta?.library_severity ?? 0.75
  const reason = cand
    ? `On the shortlist at ${(cand.probability * 100).toFixed(0)}%`
    : isTruth ? 'The hidden blockage' : isDoc ? 'Blocked in the city records' : null
  return { pipe, blocked, severity: isTruth && fault ? meta?.library_severity ?? 0.75 : severity, reason }
}
