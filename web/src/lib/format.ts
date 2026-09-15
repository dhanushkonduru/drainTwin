const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

// Feed times are local wall-clock times at the site, written without a zone,
// so they are read as parts rather than through Date, which would shift them
// into the viewer's own time zone.
export function parts(iso: string) {
  const [d, t = '00:00:00'] = iso.split('T')
  const [y, m, day] = d.split('-').map(Number)
  const [hh, mm] = t.split(':')
  return { y, m, day, hh, mm }
}

export function clock(iso: string) {
  const p = parts(iso)
  return `${p.hh}:${p.mm}`
}

export function dayLabel(iso: string) {
  const p = parts(iso)
  return `${p.day} ${MONTHS[p.m - 1]}`
}

export function stamp(iso: string) {
  const p = parts(iso)
  return `${p.day} ${MONTHS[p.m - 1]} ${p.y} · ${p.hh}:${p.mm}`
}

export function short(iso: string) {
  const p = parts(iso)
  return `${p.day} ${MONTHS[p.m - 1]} ${p.hh}:${p.mm}`
}

export function pct(v: number | undefined | null, digits = 0) {
  return v == null ? '–' : `${(v * 100).toFixed(digits)}%`
}

export function fixed(v: number | undefined | null, digits = 1) {
  return v == null || !Number.isFinite(v) ? '–' : v.toFixed(digits)
}

export function signed(v: number | undefined | null, digits = 1) {
  if (v == null || !Number.isFinite(v)) return '–'
  const s = v.toFixed(digits)
  return v > 0 ? `+${s}` : s
}

// Pipe identifiers in the model are long; the manholes at either end are what
// a person reads.
export function pipeName(id: string) {
  const m = id.match(/^(.+?)_(.+?)_l\d+$/)
  return m ? `${m[1]} → ${m[2]}` : id
}

export const TOOL: Record<string, string> = {
  jet_truck: 'Jetting truck',
  cctv_crawler: 'Camera crawler',
  vacuum_truck: 'Vacuum truck',
  manual_rodding: 'Hand rodding',
}

export const HYPOTHESIS: Record<string, string> = {
  blockage: 'Blocked pipe',
  sensor: 'One faulty instrument',
  rainfall: 'Wrong rainfall',
  calibration: 'Model out of tune',
}

// the gate writes its reasons as clauses; the console shows them as sentences
export function sentence(s: string) {
  const t = s.trim()
  return t ? t[0].toUpperCase() + t.slice(1) + (/[.!?]$/.test(t) ? '' : '.') : ''
}
