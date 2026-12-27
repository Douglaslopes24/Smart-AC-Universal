import { describe, expect, it } from 'vitest'
import caps from '../data/capabilities.json'
import { broadlinkToSignal, prontoToSignal, signalToBroadlink } from '../core/ir/pulses.ts'
import { codesetSignal, packSignal } from '../core/ir/codeset.ts'
import { DEFAULT_STATE, clampState, type AcState, type Capabilities } from '../core/state/types.ts'
import { catalogFile, ir, readCodeset } from './setup.ts'

const TWIN: Record<string, string> = { KELON168: 'WHIRLPOOL_AC', TEKNOPOINT: 'TCL112AC' }
const variants = Object.entries(catalogFile().protocols)
const parts = (k: string) => { const [protocol, model] = k.split(':'); return { protocol, model: model ? +model : undefined } }

describe('protocolos infravermelhos', () => {
  it('cobre dezenas de protocolos', () => { expect(variants.length).toBeGreaterThan(80); expect(Object.keys(caps).length).toBeGreaterThan(0) })
  it.each(variants)('%s: gera, atravessa um Broadlink e é lido de volta igual', async (k, c) => {
    const e = await ir(), { protocol, model } = parts(k), cap = c as Capabilities
    for (const mode of cap.modes) for (const temp of [cap.temp.min, cap.temp.max - 1]) {
      const want = clampState({ ...DEFAULT_STATE, power: true, mode, temp }, cap)
      const sig = broadlinkToSignal(signalToBroadlink(e.encode(protocol, want, { model, prev: { ...want, power: false } })))
      const got = e.decode(sig, { prev: { protocol, model, state: { ...want, power: false } } })
      expect(got, `${k} ${mode} ${temp}`).not.toBeNull()
      expect([protocol, TWIN[protocol]]).toContain(got!.protocol)
      expect(got!.state!.power).toBe(true)
      expect(got!.state!.mode).toBe(mode)
      if (mode === 'cool' || mode === 'heat') expect(got!.state!.temp).toBe(want.temp)
    }
  })
  it('desligar é reconhecido em todos', async () => {
    const e = await ir(), bad: string[] = []
    for (const [k, c] of variants) {
      const { protocol, model } = parts(k), on = clampState({ ...DEFAULT_STATE, power: true, mode: 'cool' }, c as Capabilities)
      const d = e.decode(e.encode(protocol, { ...on, power: false }, { model, prev: on }), { prev: { protocol, model, state: on } })
      if (!d?.state || d.state.power) bad.push(k)
    }
    expect(bad).toEqual([])
  })
  it('recusa protocolo inexistente', async () => { const e = await ir(); expect(() => e.encode('NADA', DEFAULT_STATE)).toThrow('não suportado') })
  it('ruído não vira comando', async () => { const e = await ir(); expect(e.decode({ frequency: 38000, pulses: Array.from({ length: 99 }, (_, i) => 200 + ((i * 7919) % 900)) })).toBeNull() })
  it('converte Pronto', () => { const s = prontoToSignal('0000 006D 0002 0000 0157 00AC 0015 0016'); expect(s.pulses.length).toBe(4); expect(s.pulses[0]).toBeGreaterThan(8500); expect(s.pulses[0]).toBeLessThan(9500) })
})

describe('códigos capturados', () => {
  const ids = [...new Set(catalogFile().models.flatMap((m) => (m.control.kind === 'codeset' ? [m.control.id] : [])))]
  it.each(ids)('%s: todo estado oferecido tem sinal íntegro', async (id) => {
    const set = await readCodeset(id), c: Capabilities = set.caps
    expect(codesetSignal(set, DEFAULT_STATE).pulses.length).toBeGreaterThan(10)
    for (const mode of c.modes) for (let temp = c.temp.min; temp <= c.temp.max; temp += c.temp.step) for (const fan of c.fans.length ? c.fans : (['auto'] as const)) {
      const s: AcState = { ...DEFAULT_STATE, power: true, mode, temp, fan }, sig = codesetSignal(set, s)
      expect(sig.pulses.every((p) => p > 0 && p < 200000)).toBe(true)
    }
    const sig = codesetSignal(set, { ...DEFAULT_STATE, power: true, mode: c.modes[0], temp: c.temp.min + c.temp.step })
    expect(packSignal(broadlinkToSignal(signalToBroadlink(sig)).pulses, set.pairs.map((p: number[]) => [...p]))).toBe(packSignal(sig.pulses, set.pairs.map((p: number[]) => [...p])))
  })
})
