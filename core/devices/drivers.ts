import type { Catalog } from '../catalog/catalog.ts'
import type { IrControl } from '../catalog/types.ts'
import type { Emitter } from '../emitters/types.ts'
import type { HomeAssistantClient } from '../homeassistant/client.ts'
import { haApply, haState } from '../homeassistant/climate.ts'
import { resolveCodeset } from '../ir/codeset.ts'
import type { IrEngine } from '../ir/engine.ts'
import type { IrSignal } from '../ir/pulses.ts'
import { CommError, sleep, type Platform } from '../platform/types.ts'
import type { Channel } from '../history/history.ts'
import type { AcState, Capabilities, Confidence } from '../state/types.ts'
import { DaikinClient } from '../wifi/daikin.ts'
import { GreeClient, type GreeAuth } from '../wifi/gree.ts'
import { learnedSignals } from './learned.ts'
import type { LearnedSet, Link } from './types.ts'

export interface Reading { state: AcState; confidence: Confidence }
export interface Driver {
  channel: Channel
  via: string
  /** Existe canal de retorno? Sem ele, nada vira "confirmado". */
  feedback: boolean
  apply(next: AcState, prev: AcState | null): Promise<Reading>
  read?(): Promise<Reading>
  watch?(cb: (r: Reading) => void): () => void
  pollMs?: number
}
export interface DriverServices {
  platform: Platform
  catalog: Catalog
  ir: IrEngine
  emitter(id: string): Promise<{ emitter: Emitter; name: string; ble: boolean }>
  homeAssistant(): HomeAssistantClient | null
  learned(deviceId: string): Promise<LearnedSet | undefined>
  secret(name: string): Promise<string | null>
  saveSecret(name: string, value: string): Promise<void>
}
type Factory = (link: any, s: DriverServices, dev: { id: string; caps: Capabilities }) => Promise<Driver>
const registry = new Map<string, Factory>()
/** Ponto de extensão: uma tecnologia nova só precisa se registrar aqui. */
export const registerDriver = (type: string, f: Factory) => { registry.set(type, f) }
export async function createDriver(link: Link, s: DriverServices, dev: { id: string; caps: Capabilities }): Promise<Driver> {
  const f = registry.get(link.type)
  if (!f) throw new CommError('unsupported', `Conexão desconhecida: ${link.type}`)
  return f(link, s, dev)
}

export async function buildSignals(control: IrControl, s: DriverServices, dev: { id: string; caps: Capabilities }, next: AcState, prev: AcState | null): Promise<{ signals: IrSignal[]; state: AcState }> {
  if (control.kind === 'irremote') return { state: next, signals: [s.ir.encode(control.protocol, next, { model: control.model, prev, sensorTemp: next.followMe ? next.roomTemp : null })] }
  if (control.kind === 'codeset') { const r = resolveCodeset(await s.catalog.codeset(control.id), next); return { state: r.state, signals: [r.signal] } }
  const set = await s.learned(dev.id)
  if (!set) throw new CommError('unsupported', 'Este controle ainda não tem comandos aprendidos')
  return { state: next, signals: learnedSignals(set, next, prev ?? { ...next, power: !next.power }, dev.caps) }
}

registerDriver('ir', async (link: Extract<Link, { type: 'ir' }>, s, dev) => {
  const { emitter, name, ble } = await s.emitter(link.emitterId)
  return {
    channel: ble ? 'Bluetooth' : 'Infravermelho', via: name, feedback: false,
    async apply(next, prev) {
      const { signals, state } = await buildSignals(link.control, s, dev, next, prev)
      for (const [i, sig] of signals.entries()) { if (i) await sleep(350); await emitter.send(sig, { control: link.control, state, prev }) }
      return { state, confidence: 'estimated' }
    },
  }
})

const agrees = (a: AcState, b: AcState, tempMatters = true) =>
  a.power === b.power && (!a.power || (a.mode === b.mode && (!tempMatters || Math.abs(a.temp - b.temp) < 0.26)))
/** Lê de volta até o aparelho refletir o pedido. Se ele responder outra coisa, mostra o que ele disse. */
async function readBack(read: () => Promise<AcState>, want: AcState): Promise<Reading> {
  let got = await read()
  for (let i = 0; i < 3 && !agrees(want, got, want.mode !== 'dry' && want.mode !== 'fan'); i++) { await sleep(500); got = await read() }
  return { state: got, confidence: 'confirmed' }
}

registerDriver('daikin', async (link: Extract<Link, { type: 'daikin' }>, s) => {
  if (!s.platform.http) throw new CommError('unsupported', 'O navegador não acessa aparelhos da rede local. Use o aplicativo Android.')
  const c = new DaikinClient(s.platform.http, link.host)
  return {
    channel: 'Wi-Fi', via: `Daikin ${link.host}`, feedback: true, pollMs: 20000,
    async apply(next) { await c.write(next); return readBack(() => c.read(), next) },
    async read() { return { state: await c.read(), confidence: 'confirmed' } },
  }
})

registerDriver('gree', async (link: Extract<Link, { type: 'gree' }>, s, dev) => {
  if (!s.platform.udp) throw new CommError('unsupported', 'O navegador não acessa aparelhos da rede local. Use o aplicativo Android.')
  const name = `gree:${dev.id}`, saved = await s.secret(name)
  const c = new GreeClient(s.platform.udp, link, saved ? (JSON.parse(saved) as GreeAuth) : null)
  let bound = !!saved
  const ready = async () => { if (!bound) { await s.saveSecret(name, JSON.stringify(await c.bind())); bound = true } }
  return {
    channel: 'Wi-Fi', via: `Gree ${link.host}`, feedback: true, pollMs: 20000,
    async apply(next) { await ready(); await c.write(next); return readBack(() => c.read(), next) },
    async read() { await ready(); return { state: await c.read(), confidence: 'confirmed' } },
  }
})

registerDriver('ha', async (link: Extract<Link, { type: 'ha' }>, s) => {
  const need = () => { const h = s.homeAssistant(); if (!h || h.status !== 'online') throw new CommError('offline', 'Home Assistant desconectado'); return h }
  // Desligado, o Home Assistant não informa o modo; guarda-se o último visto.
  let last: AcState | undefined
  const now = (h: HomeAssistantClient): Reading => {
    const e = h.entities.get(link.entityId)
    if (!e) throw new CommError('unsupported', `A entidade ${link.entityId} não existe mais no Home Assistant`)
    const r = haState(e, h.fahrenheit, last)
    if (r.confidence !== 'unknown') last = r.state
    return r
  }
  return {
    channel: 'Home Assistant', via: link.entityId, feedback: true,
    async apply(next, prev) {
      const h = need()
      if (prev && !last) last = prev
      const before = now(h)
      // Compara com o que o aparelho está fazendo agora, não com o que o aplicativo lembrava.
      await haApply(h, link.entityId, next, before.state)
      // O serviço responde antes de a entidade mudar; espera o evento.
      for (let i = 0; i < 24 && !agrees(next, now(h).state, next.mode !== 'dry' && next.mode !== 'fan'); i++) await sleep(125)
      return now(h)
    },
    async read() { return now(need()) },
    watch(cb) {
      const h = s.homeAssistant()
      return h ? h.onEntity((e) => { if (e.entity_id === link.entityId) cb(now(h)) }) : () => {}
    },
  }
})
