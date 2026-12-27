import type { AcState, Capabilities } from '../state/types.ts'
import type { IrSignal } from './pulses.ts'

/**
 * Conjunto de códigos capturados (formato compacto).
 * Cada sinal é uma sequência de pares marca+espaço de um pequeno dicionário:
 *   0-9 a-f  quatro pares seguidos, cada um sendo o par 0 ou o par 1
 *   A-Z      um par isolado, pelo índice no dicionário
 */
export interface CodeSet {
  id: string
  frequency: number
  pairs: [number, number][]
  off: string
  on?: string
  /** modo → chave de ventilação → chave de oscilação → lista por temperatura (ou um só código). */
  codes: Record<string, Record<string, Record<string, (string | null)[]>>>
  caps: Capabilities
}

export function packSignal(pulses: number[], pairs: [number, number][], tolerance = 0.22): string | null {
  const list = pulses.length % 2 ? [...pulses, 40000] : pulses
  const near = (a: number, b: number) => Math.abs(a - b) <= Math.max(140, b * tolerance)
  const ids: number[] = []
  for (let i = 0; i < list.length; i += 2) {
    const m = list[i], s = list[i + 1]
    let at = pairs.findIndex((p) => near(m, p[0]) && near(s, p[1]))
    if (at < 0) { if (pairs.length >= 26) return null; at = pairs.push([m, s]) - 1 }
    ids.push(at)
  }
  let out = ''
  for (let i = 0; i < ids.length; ) {
    const n = ids.slice(i, i + 4)
    if (n.length === 4 && n.every((x) => x < 2)) { out += parseInt(n.join(''), 2).toString(16); i += 4 }
    else out += String.fromCharCode(65 + ids[i++])
  }
  return out
}

export function unpackSignal(code: string, set: Pick<CodeSet, 'pairs' | 'frequency'>): IrSignal {
  const pulses: number[] = []
  const add = (i: number) => { const p = set.pairs[i]; if (!p) throw new Error('Código corrompido'); pulses.push(p[0], p[1]) }
  for (const ch of code) {
    if (ch >= 'A' && ch <= 'Z') add(ch.charCodeAt(0) - 65)
    else for (const b of parseInt(ch, 16).toString(2).padStart(4, '0')) add(+b)
  }
  return { frequency: set.frequency, pulses }
}

/**
 * Acha o sinal gravado mais próximo do pedido e diz qual estado ele representa.
 * Alguns controles têm faixas de temperatura ou ventilações diferentes por modo.
 */
export function resolveCodeset(set: CodeSet, s: AcState): { state: AcState; signal: IrSignal } {
  if (!s.power) return { state: s, signal: unpackSignal(set.off, set) }
  const byFan = set.codes[s.mode]
  if (!byFan) throw new Error('Este conjunto de códigos não tem esse modo')
  const { min, step } = set.caps.temp, special = (['turbo', 'quiet', 'eco'] as const).find((f) => s[f] && byFan[f])
  const wanted = special ?? s.fan, order = [wanted, 'auto', ...Object.keys(byFan)]
  let best: { d: number; code: string; fan: string; swing: string; temp: number } | null = null
  order.forEach((fan, i) => {
    for (const [swing, list] of Object.entries(byFan[fan] ?? {})) list.forEach((code, at) => {
      if (!code) return
      const temp = list.length === 1 ? s.temp : min + at * step
      const d = Math.abs(temp - s.temp) * 100 + (swing === s.swingV ? 0 : swing === 'off' ? 5 : 6) + (fan === wanted ? 0 : 10 + i)
      if (!best || d < best.d) best = { d, code, fan, swing, temp }
    })
  })
  if (!best) throw new Error('Não há código gravado neste modo')
  const b = best as { code: string; fan: string; swing: string; temp: number }
  const isSpecial = ['turbo', 'quiet', 'eco'].includes(b.fan)
  return {
    signal: unpackSignal(b.code, set),
    state: { ...s, temp: b.temp, swingV: b.swing as AcState['swingV'], turbo: b.fan === 'turbo', quiet: b.fan === 'quiet', eco: b.fan === 'eco', ...(isSpecial || !(b.fan in FAN_KEYS) ? {} : { fan: b.fan as AcState['fan'] }) },
  }
}
const FAN_KEYS = { auto: 1, min: 1, low: 1, medium: 1, mediumHigh: 1, high: 1, max: 1 }
export const codesetSignal = (set: CodeSet, s: AcState): IrSignal => resolveCodeset(set, s).signal
