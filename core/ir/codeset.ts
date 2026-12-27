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

export function codesetSignal(set: CodeSet, s: AcState): IrSignal {
  if (!s.power) return unpackSignal(set.off, set)
  const byFan = set.codes[s.mode]
  if (!byFan) throw new Error('Este conjunto de códigos não tem esse modo')
  const fanKey = s.turbo && byFan.turbo ? 'turbo' : s.quiet && byFan.quiet ? 'quiet' : s.eco && byFan.eco ? 'eco' : s.fan
  const bySwing = byFan[fanKey] ?? byFan.auto ?? Object.values(byFan)[0]
  const list = bySwing[s.swingV] ?? bySwing.off ?? Object.values(bySwing)[0]
  const at = list.length === 1 ? 0 : Math.round((s.temp - set.caps.temp.min) / set.caps.temp.step)
  const code = list[at]
  if (!code) throw new Error(`Não há código gravado para ${s.temp} °C neste modo`)
  return unpackSignal(code, set)
}
