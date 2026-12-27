import { CommError } from '../platform/types.ts'
import type { IrSignal } from '../ir/pulses.ts'
import { FEATURES, type AcState, type Capabilities, type Mode } from '../state/types.ts'
import type { LearnedSet } from './types.ts'

/**
 * Controle montado a partir de sinais aprendidos.
 * Teclas: power | on | off | temp+ | temp- | mode | fan | swingV | swingH | <função>, ou um estado inteiro: set:cool:24
 */
export const LEARN_KEYS = ['power', 'on', 'off', 'temp+', 'temp-', 'mode', 'fan', 'swingV', 'swingH', 'sleep', 'turbo', 'eco', 'quiet', 'light', 'ionizer', 'clean'] as const
const CYCLE: Mode[] = ['auto', 'cool', 'dry', 'fan', 'heat']

export function learnedCaps(set: LearnedSet): Capabilities {
  const k = Object.keys(set.commands), sets = k.filter((x) => x.startsWith('set:')).map((x) => x.split(':')), temps = sets.map((s) => +s[2])
  const relative = k.includes('temp+') && k.includes('temp-')
  return {
    modes: k.includes('mode') ? [...CYCLE] : ([...new Set(sets.map((s) => s[1]))] as Mode[]).concat(sets.length ? [] : ['cool']), fans: k.includes('fan') ? ['auto', 'low', 'medium', 'high'] : [],
    temp: temps.length && !relative ? { min: Math.min(...temps), max: Math.max(...temps, Math.min(...temps) + 1), step: 1 } : { min: 16, max: 30, step: 1 },
    swingV: k.includes('swingV') ? ['off', 'auto'] : [], swingH: k.includes('swingH') ? ['off', 'auto'] : [], features: FEATURES.filter((f) => k.includes(f)),
  }
}
const steps = <T>(list: readonly T[], from: T, to: T) => (list.indexOf(to) - Math.max(0, list.indexOf(from)) + list.length) % list.length

/** Sequência de sinais que leva de um estado ao outro. */
export function learnedSignals(set: LearnedSet, next: AcState, prev: AcState, caps: Capabilities): IrSignal[] {
  const c = set.commands, out: IrSignal[] = []
  const add = (key: string, times = 1) => {
    if (!c[key]) throw new CommError('unsupported', `O comando "${key}" ainda não foi aprendido`)
    for (let i = 0; i < times; i++) out.push(c[key])
  }
  if (next.power !== prev.power) {
    if (!next.power) { add(c.off ? 'off' : 'power'); return out }
    if (c.on || c.power) add(c.on ? 'on' : 'power')
  } else if (!next.power) return out
  const whole = `set:${next.mode}:${next.temp}`
  if (c[whole]) { if (next.mode !== prev.mode || next.temp !== prev.temp || !prev.power) out.push(c[whole]) }
  else {
    if (next.mode !== prev.mode) add('mode', steps(caps.modes, prev.mode, next.mode))
    const d = Math.round(next.temp - prev.temp)
    if (d) add(d > 0 ? 'temp+' : 'temp-', Math.abs(d))
  }
  if (next.fan !== prev.fan && caps.fans.length) add('fan', steps(caps.fans, prev.fan, next.fan))
  if (next.swingV !== prev.swingV) add('swingV')
  if (next.swingH !== prev.swingH) add('swingH')
  for (const f of FEATURES) if (next[f] !== prev[f] && c[f]) add(f)
  return out
}
