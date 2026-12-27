/** Vocabulário comum a todos os canais (IR, Wi-Fi, Bluetooth, Home Assistant). */
export const MODES = ['auto', 'cool', 'heat', 'dry', 'fan'] as const
export const FANS = ['auto', 'min', 'low', 'medium', 'mediumHigh', 'high', 'max'] as const
export const SWING_V = ['off', 'auto', 'highest', 'high', 'upperMiddle', 'middle', 'low', 'lowest'] as const
export const SWING_H = ['off', 'auto', 'leftMax', 'left', 'middle', 'right', 'rightMax', 'wide'] as const
export const FEATURES = [
  'sleep', 'turbo', 'eco', 'quiet', 'light', 'ionizer', 'clean', 'beep', 'followMe', 'windFree',
] as const

export type Mode = (typeof MODES)[number]
export type Fan = (typeof FANS)[number]
export type SwingV = (typeof SWING_V)[number]
export type SwingH = (typeof SWING_H)[number]
export type Feature = (typeof FEATURES)[number]

export interface AcState extends Record<Feature, boolean> {
  power: boolean
  mode: Mode
  temp: number
  fan: Fan
  swingV: SwingV
  swingH: SwingH
  /** Temperatura medida no ambiente, quando algum sensor informa. */
  roomTemp: number | null
}

export interface Capabilities {
  modes: Mode[]
  fans: Fan[]
  temp: { min: number; max: number; step: number }
  swingV: SwingV[]
  swingH: SwingH[]
  features: Feature[]
}

/**
 * confirmed: o aparelho ou a integração informou este estado.
 * estimated: o comando saiu, mas não há canal de retorno.
 * unknown:   não há informação suficiente.
 */
export type Confidence = 'confirmed' | 'estimated' | 'unknown'

export const DEFAULT_STATE: AcState = {
  power: false, mode: 'cool', temp: 24, fan: 'auto', swingV: 'off', swingH: 'off',
  sleep: false, turbo: false, eco: false, quiet: false, light: true, ionizer: false,
  clean: false, beep: false, followMe: false, windFree: false, roomTemp: null,
}

const nearest = <T extends string>(list: readonly T[], value: T, order: readonly T[]): T => {
  if (list.includes(value)) return value
  const at = order.indexOf(value)
  return [...list].sort((a, b) => Math.abs(order.indexOf(a) - at) - Math.abs(order.indexOf(b) - at))[0] ?? value
}

/** Ajusta um estado ao que o modelo realmente aceita. */
export function clampState(s: AcState, c: Capabilities): AcState {
  const out = { ...s }
  if (c.modes.length && !c.modes.includes(out.mode)) out.mode = c.modes.includes('cool') ? 'cool' : c.modes[0]
  const steps = Math.round((Math.min(c.temp.max, Math.max(c.temp.min, out.temp)) - c.temp.min) / c.temp.step)
  out.temp = Math.min(c.temp.max, c.temp.min + steps * c.temp.step)
  if (c.fans.length) out.fan = nearest(c.fans, out.fan, FANS)
  if (!c.swingV.includes(out.swingV)) out.swingV = 'off'
  if (!c.swingH.includes(out.swingH)) out.swingH = 'off'
  for (const f of FEATURES) if (!c.features.includes(f)) out[f] = DEFAULT_STATE[f]
  return out
}

/** Regras que valem em qualquer controle: recursos que se anulam. */
export function applyPatch(s: AcState, patch: Partial<AcState>): AcState {
  const out = { ...s, ...patch }
  if (patch.turbo) { out.eco = false; out.quiet = false; out.sleep = false; out.windFree = false }
  if (patch.eco) { out.turbo = false; out.windFree = false }
  if (patch.quiet) out.turbo = false
  if (patch.sleep) out.turbo = false
  if (patch.windFree) { out.turbo = false; out.eco = false; out.quiet = false }
  if (patch.fan || patch.mode) { out.turbo = patch.turbo ?? false; out.quiet = patch.quiet ?? false; out.windFree = patch.windFree ?? false }
  return out
}

export const sameState = (a: AcState, b: AcState) =>
  (Object.keys(DEFAULT_STATE) as (keyof AcState)[]).every((k) => k === 'roomTemp' || a[k] === b[k])
