// Six kinds of statement the console makes, and one look for each. The point
// is that a prediction never borrows the look of a measurement: a forecast is
// violet and translucent, a predicted risk is hatched magenta, and only what an
// instrument recorded is drawn solid white.

export type Provenance =
  | 'measured'
  | 'simulated_current'
  | 'forecast'
  | 'predicted_risk'
  | 'confirmed_incident'
  | 'recommended_action'

export const PROVENANCE: Record<
  Provenance,
  { label: string; short: string; color: string; mark: 'solid' | 'hollow' | 'soft' | 'hatched' | 'pulse' | 'dashed'; says: string }
> = {
  measured: {
    label: 'Measured',
    short: 'MEASURED',
    color: '#e8eef4',
    mark: 'solid',
    says: 'what an instrument recorded',
  },
  simulated_current: {
    label: 'Twin now (simulated)',
    short: 'TWIN · NOW',
    color: '#45d0f0',
    mark: 'hollow',
    says: 'the healthy twin on the rain that fell; not a reading',
  },
  forecast: {
    label: 'Forecast',
    short: 'FORECAST',
    color: '#a78bfa',
    mark: 'soft',
    says: 'the forecast twin on rain that has not fallen yet',
  },
  predicted_risk: {
    label: 'Predicted risk',
    short: 'PREDICTED RISK',
    color: '#f472b6',
    mark: 'hatched',
    says: 'a consequence ranking under the forecast; not a known fault',
  },
  confirmed_incident: {
    label: 'Confirmed incident',
    short: 'CONFIRMED',
    color: '#ff5a3c',
    mark: 'pulse',
    says: 'the evidence gate asserted a blockage from measured readings',
  },
  recommended_action: {
    label: 'Recommended action',
    short: 'RECOMMENDED',
    color: '#b4f062',
    mark: 'dashed',
    says: 'what the planner proposes; nothing has been done until a crew reports it',
  },
}

export const ACTION: Record<string, string> = {
  jetting: 'Jetting',
  cctv_inspection: 'CCTV inspection',
  vacuum: 'Vacuum eduction',
  hand_rodding: 'Hand rodding',
  level_logger: 'Temporary level logger',
  readiness: 'Pre-storm readiness',
  pump_check: 'Pump station check',
}

export const LIFECYCLE: { state: string; label: string }[] = [
  { state: 'normal', label: 'Normal' },
  { state: 'anomaly', label: 'Anomaly' },
  { state: 'evaluating', label: 'Evaluating' },
  { state: 'asserted', label: 'Asserted' },
  { state: 'persistent', label: 'Persistent' },
  { state: 'verifying', label: 'Verifying' },
  { state: 'resolved', label: 'Resolved' },
  { state: 'dismissed', label: 'Dismissed' },
]
