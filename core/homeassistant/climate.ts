import { DEFAULT_STATE, FANS, SWING_V, type AcState, type Capabilities, type Fan, type Feature, type Mode, type SwingV } from '../state/types.ts'
import type { HaClimate, HaEntity, HomeAssistantClient } from './client.ts'

/** Traduz uma entidade climate para o vocabulário do aplicativo, e de volta. */
const HVAC: Record<string, Mode> = { cool: 'cool', heat: 'heat', dry: 'dry', fan_only: 'fan', auto: 'auto', heat_cool: 'auto' }
const norm = (s: unknown) => String(s).toLowerCase().replace(/[\s_-]/g, '')
const FAN: Record<string, Fan> = {
  auto: 'auto', min: 'min', lowest: 'min', '1': 'min', level1: 'min', low: 'low', '2': 'low', level2: 'low', mediumlow: 'low', medium: 'medium', mid: 'medium', middle: 'medium', '3': 'medium', level3: 'medium',
  mediumhigh: 'mediumHigh', high: 'high', '4': 'high', level4: 'high', highest: 'max', max: 'max', '5': 'max', level5: 'max', full: 'max',
}
const SWING: Record<string, SwingV> = {
  off: 'off', stop: 'off', fixed: 'off', default: 'off', on: 'auto', auto: 'auto', swing: 'auto', vertical: 'auto', both: 'auto', full: 'auto', fullswing: 'auto', highest: 'highest', top: 'highest', '1': 'highest',
  high: 'high', up: 'high', '2': 'high', middle: 'middle', mid: 'middle', '3': 'middle', low: 'low', down: 'low', '4': 'low', lowest: 'lowest', bottom: 'lowest', '5': 'lowest',
}
const PRESET: Record<string, Feature> = {
  eco: 'eco', econo: 'eco', boost: 'turbo', turbo: 'turbo', powerful: 'turbo', fastturbo: 'turbo', sleep: 'sleep', goodsleep: 'sleep', quiet: 'quiet', silent: 'quiet', windfree: 'windFree',
}
const FAN_PRESET: Record<string, Feature> = { quiet: 'quiet', silent: 'quiet', silence: 'quiet', turbo: 'turbo', powerful: 'turbo' }
const QUIET_NONE = ['none', 'off', 'normal', 'home', 'comfort']

const f2c = (f: number) => Math.round(((f - 32) / 1.8) * 2) / 2
const c2f = (c: number) => Math.round(c * 1.8 + 32)
const pick = <T extends string>(names: unknown[] | undefined, map: Record<string, T>) => {
  const out = new Map<T, string>()
  for (const n of names ?? []) { const v = map[norm(n)]; if (v && !out.has(v)) out.set(v, String(n)) }
  return out
}

export function haCaps(e: HaEntity, fahrenheit = false): Capabilities {
  const a = e.attributes, bits: number = a.supported_features ?? 0
  const fan = pick(a.fan_modes, FAN), swing = pick(a.swing_modes, SWING), preset = pick(a.preset_modes, PRESET), fp = pick(a.fan_modes, FAN_PRESET)
  const t = (v: number | undefined, d: number) => (v === undefined ? d : fahrenheit ? Math.round(f2c(v)) : v)
  const modes = [...new Set((a.hvac_modes ?? []).map((m: string) => HVAC[m]).filter(Boolean))] as Mode[]
  return {
    modes, fans: FANS.filter((f) => fan.has(f)), temp: { min: t(a.min_temp, 16), max: t(a.max_temp, 30), step: fahrenheit ? 0.5 : (a.target_temp_step ?? 1) },
    swingV: swing.size > 1 ? SWING_V.filter((s) => swing.has(s)) : [], swingH: bits & 512 && (a.swing_horizontal_modes ?? []).length > 1 ? ['off', 'auto'] : [],
    features: [...new Set([...preset.keys(), ...fp.keys()])],
  }
}

export interface HaReading { state: AcState; confidence: 'confirmed' | 'estimated' | 'unknown' }
export function haState(e: HaEntity, fahrenheit = false, last: AcState = DEFAULT_STATE): HaReading {
  const a = e.attributes, t = (v: any) => (typeof v === 'number' ? (fahrenheit ? f2c(v) : v) : null)
  if (e.state === 'unavailable' || e.state === 'unknown') return { state: { ...last }, confidence: 'unknown' }
  const preset = PRESET[norm(a.preset_mode)], fp = FAN_PRESET[norm(a.fan_mode)]
  const has = (f: Feature) => preset === f || fp === f
  const hOff = ['off', 'stop', 'fixed', 'default', 'undefined'].includes(norm(a.swing_horizontal_mode))
  return {
    // assumed_state: a própria integração avisa que não recebe retorno do aparelho.
    confidence: a.assumed_state ? 'estimated' : 'confirmed',
    state: {
      ...DEFAULT_STATE, light: true, power: e.state !== 'off', mode: HVAC[e.state] ?? last.mode, temp: t(a.temperature) ?? last.temp,
      fan: FAN[norm(a.fan_mode)] ?? last.fan, swingV: SWING[norm(a.swing_mode)] ?? 'off', swingH: hOff ? 'off' : 'auto', roomTemp: t(a.current_temperature),
      eco: has('eco'), turbo: has('turbo'), sleep: has('sleep'), quiet: has('quiet'), windFree: has('windFree'),
    },
  }
}

/** Envia apenas o que mudou. */
export async function haApply(ha: HomeAssistantClient, id: string, next: AcState, prev: AcState): Promise<void> {
  const e = ha.entities.get(id)
  if (!e) throw new Error(`A entidade ${id} não existe mais no Home Assistant`)
  const a = e.attributes
  if (!next.power) { await ha.service('climate', 'set_hvac_mode', id, { hvac_mode: 'off' }); return }
  if (!prev.power || next.mode !== prev.mode) {
    const mode = (a.hvac_modes as string[]).find((m) => HVAC[m] === next.mode)
    if (mode) await ha.service('climate', 'set_hvac_mode', id, { hvac_mode: mode })
  }
  if (next.temp !== prev.temp) await ha.service('climate', 'set_temperature', id, { temperature: ha.fahrenheit ? c2f(next.temp) : next.temp })
  const presets = pick(a.preset_modes, PRESET), fps = pick(a.fan_modes, FAN_PRESET)
  let fanDone = false
  for (const f of ['eco', 'turbo', 'sleep', 'quiet', 'windFree'] as const) {
    if (next[f] === prev[f]) continue
    if (presets.has(f)) {
      const none = (a.preset_modes as string[]).find((p) => QUIET_NONE.includes(norm(p)))
      if (next[f] || none) await ha.service('climate', 'set_preset_mode', id, { preset_mode: next[f] ? presets.get(f) : none })
    } else if (fps.has(f)) {
      const back = pick(a.fan_modes, FAN).get(next.fan)
      if (next[f] || back) await ha.service('climate', 'set_fan_mode', id, { fan_mode: next[f] ? fps.get(f) : back })
      fanDone = true
    }
  }
  if (next.fan !== prev.fan && !fanDone) { const m = pick(a.fan_modes, FAN).get(next.fan); if (m) await ha.service('climate', 'set_fan_mode', id, { fan_mode: m }) }
  if (next.swingV !== prev.swingV) { const m = pick(a.swing_modes, SWING).get(next.swingV); if (m) await ha.service('climate', 'set_swing_mode', id, { swing_mode: m }) }
  if (next.swingH !== prev.swingH) {
    const list = (a.swing_horizontal_modes ?? []) as string[]
    const m = list.find((x) => (next.swingH === 'off') === ['off', 'stop', 'fixed', 'default'].includes(norm(x)))
    if (m) await ha.service('climate', 'set_swing_horizontal_mode', id, { swing_horizontal_mode: m })
  }
}

/** Palavras em comum entre o aparelho cadastrado e a entidade, de 0 a 1. */
const words = (s: string) => new Set(s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().split(/[^a-z0-9]+/).filter((w) => w.length > 1 && !['ar', 'ac', 'do', 'da', 'de', 'condicionado', 'climate', 'split'].includes(w)))
export function matchScore(dev: { name: string; room: string; brand: string }, c: HaClimate): number {
  const mine = words(`${dev.name} ${dev.room}`), theirs = words(`${c.name} ${c.area ?? ''} ${c.entity.entity_id}`)
  const both = [...mine].filter((w) => theirs.has(w)).length
  const brand = words(dev.brand), maker = words(`${c.manufacturer ?? ''} ${c.name}`)
  const sameBrand = [...brand].some((w) => maker.has(w))
  if (c.manufacturer && !sameBrand && both === 0) return 0
  return Math.min(1, (mine.size ? (both / mine.size) * 0.7 : 0) + (sameBrand ? 0.3 : 0))
}
export function suggestLinks<T extends { id: string; name: string; room: string; brand: string }>(devices: T[], climates: HaClimate[]) {
  const all = devices.flatMap((d) => climates.map((c) => ({ device: d, climate: c, score: matchScore(d, c) }))).filter((x) => x.score >= 0.45).sort((a, b) => b.score - a.score)
  const dev = new Set<string>(), ent = new Set<string>()
  return all.filter((x) => { const id = x.climate.entity.entity_id; if (dev.has(x.device.id) || ent.has(id)) return false; dev.add(x.device.id); ent.add(id); return true })
}
