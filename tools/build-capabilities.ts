/**
 * Descobre, por experimento, o que cada protocolo sabe fazer: gera o sinal com e sem
 * cada função e confere se o resultado muda e se decodifica de volta para o que foi pedido.
 * Saída: data/capabilities.json
 */
import { writeFileSync } from 'node:fs'
import { IrEngine } from '../core/ir/engine.ts'
import { DEFAULT_STATE, FANS, FEATURES, MODES, SWING_H, SWING_V, type AcState, type Capabilities } from '../core/state/types.ts'

const odd: string[] = []
const VARIANTS: Record<string, number[]> = {
  GREE: [1, 2, 3], FUJITSU_AC: [1, 2, 3, 4, 5, 6], PANASONIC_AC: [1, 2, 3, 4, 5, 6], LG: [1, 5], LG2: [2, 3, 4],
  SHARP_AC: [1, 2, 3], TCL112AC: [1, 2], WHIRLPOOL_AC: [1, 2], HITACHI_AC1: [1, 2], HAIER_AC176: [1, 2], HAIER_AC160: [1],
  MIRAGE: [1, 2], ARGO: [1, 2],
}
const ir = await IrEngine.load()
const base: AcState = { ...DEFAULT_STATE, power: true, mode: 'cool', temp: 24, fan: 'auto', light: false, beep: false }
const key = (p: string, model: number, s: AcState, prev: AcState | null, sensorTemp?: number) => {
  try { return ir.encode(p, s, { model, prev, sensorTemp }).pulses.join() } catch { return '' }
}
const back = (p: string, model: number, s: AcState, prev: AcState | null) => {
  try { return ir.decode(ir.encode(p, s, { model, prev }), prev ? { prev: { protocol: p, model, state: prev } } : {}) } catch { return null }
}

function probe(p: string, model: number): { caps: Capabilities; roundTrip: boolean } {
  const ref = key(p, model, base, base)
  const rt = back(p, model, base, null)
  const roundTrip = rt?.protocol === p && !!rt.state
  const distinct = <T extends string>(field: 'mode' | 'fan' | 'swingV' | 'swingH', values: readonly T[]): T[] => {
    const seen = new Map<string, T>()
    for (const v of values) {
      const s = { ...base, [field]: v } as AcState
      const k = key(p, model, s, base)
      if (!k) continue
      const d = roundTrip ? back(p, model, s, base) : null
      const exact = d?.state ? d.state[field] === v : false
      const prior = seen.get(k)
      if (prior === undefined || (exact && (back(p, model, { ...base, [field]: prior } as AcState, base)?.state?.[field] !== prior))) seen.set(k, v)
    }
    const found = new Set(seen.values())
    return values.filter((v) => found.has(v))
  }
  const temps: number[] = []
  let half = false, last = ''
  for (let t = 10; t <= 35; t += 0.5) {
    const k = key(p, model, { ...base, temp: t }, base)
    if (Number.isInteger(t)) { if (k && k !== last) temps.push(t); last = k }
    else if (k && k !== last && k !== key(p, model, { ...base, temp: t + 0.5 }, base)) half = true
  }
  // O primeiro valor repete para tudo abaixo do mínimo; o mínimo real é o último igual a ele.
  const floor = key(p, model, { ...base, temp: 10 }, base)
  let min = 10
  while (min < 35 && key(p, model, { ...base, temp: min + 1 }, base) === floor) min++
  const max = Math.max(...temps)
  const features = FEATURES.filter((f) => {
    if (f === 'windFree') return p === 'SAMSUNG_AC'
    const k = key(p, model, { ...base, [f]: true }, base, f === 'followMe' ? 22 : undefined)
    if (!k || k === ref) return false
    const d = back(p, model, { ...base, [f]: true } as AcState, base)?.state
    if (d && f !== 'followMe' && d[f] !== true) {
      odd.push(`${p}:${model} ${f}`)
      // Só o controle AR-RY4 (modelo 5) tem as teclas Clean e Filter; nos outros o bit é ignorado.
      if (p === 'FUJITSU_AC' && model !== 5 && f !== 'sleep') return false
    }
    return true
  })
  const swingV = distinct('swingV', SWING_V), swingH = distinct('swingH', SWING_H)
  return {
    roundTrip,
    caps: {
      modes: distinct('mode', MODES), fans: distinct('fan', FANS), temp: { min, max, step: half ? 0.5 : 1 },
      swingV: swingV.length > 1 ? swingV : [], swingH: swingH.length > 1 ? swingH : [], features,
    },
  }
}

const out: Record<string, { caps: Capabilities; roundTrip: boolean }> = {}
for (const p of ir.protocols.keys()) {
  for (const model of VARIANTS[p] ?? [-1]) out[model > 0 ? `${p}:${model}` : p] = probe(p, model)
}
writeFileSync(new URL('../data/capabilities.json', import.meta.url),
  '{\n' + Object.entries(out).map(([k, v]) => `${JSON.stringify(k)}: ${JSON.stringify(v)}`).join(',\n') + '\n}\n')
console.log('mudam o sinal mas não voltam na leitura:', odd.join(', '))
const list = Object.values(out)
console.log(`${list.length} variantes de ${ir.protocols.size} protocolos; ida e volta em ${list.filter((x) => x.roundTrip).length}`)
