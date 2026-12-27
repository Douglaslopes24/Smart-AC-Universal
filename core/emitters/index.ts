import { CommError, sleep, type HttpRequest, type Platform } from '../platform/types.ts'
import { signalDuration, type IrSignal } from '../ir/pulses.ts'
import { BroadlinkClient } from './broadlink.ts'
import { BLE, bleFrames, parseBleReply } from '../bluetooth/bridge.ts'
import type { AcState } from '../state/types.ts'
import type { Emitter, EmitterConfig, EmitterType, EmitContext } from './types.ts'

type Factory = (cfg: EmitterConfig, p: Platform, secret: string | null) => Emitter
const registry = new Map<string, Factory>()
/** Ponto de extensão: um emissor novo só precisa se registrar aqui. */
export const registerEmitter = (type: EmitterType | string, f: Factory) => { registry.set(type, f) }
export function createEmitter(cfg: EmitterConfig, p: Platform, secret: string | null): Emitter {
  const f = registry.get(cfg.type)
  if (!f) throw new CommError('unsupported', `Tipo de emissor desconhecido: ${cfg.type}`)
  return f(cfg, p, secret)
}

registerEmitter('phone', (_c, p) => {
  const need = async (freq = 0) => {
    const i = await p.ir?.info()
    if (!p.ir || !i?.available) throw new CommError('unsupported', 'Este celular não tem emissor infravermelho. Use um Broadlink ou ESP32.')
    // Alguns celulares só aceitam frequências fixas. O receptor do ar tolera um desvio pequeno, então vale a mais próxima.
    const near = i.ranges.map(([a, b]) => Math.min(b, Math.max(a, freq))).sort((a, b) => Math.abs(a - freq) - Math.abs(b - freq))[0] ?? freq
    if (freq && Math.abs(near - freq) > 2500) throw new CommError('unsupported', `O emissor do celular não alcança ${freq} Hz`)
    return { ir: p.ir, frequency: near }
  }
  return {
    async send(s) {
      const { ir, frequency } = await need(s.frequency)
      if (signalDuration(s) > 2_000_000) throw new CommError('unsupported', 'Sinal longo demais para o emissor do celular')
      await ir.transmit({ ...s, frequency })
    },
    async test() { await need(); return 'Emissor infravermelho presente' },
  }
})

registerEmitter('broadlink', (c, p) => {
  if (!p.udp) throw new CommError('unsupported', 'O navegador não acessa o Broadlink. Use o aplicativo Android.')
  const b = new BroadlinkClient(p.udp, { host: c.host!, port: c.port, mac: c.mac!, type: c.devType! })
  return {
    send: (s) => b.sendIr(s),
    async test() { await b.auth(); return 'Broadlink respondeu e autorizou a sessão' },
    learn: (ms, aborted) => b.learn(ms, aborted),
    temperature: () => b.temperature(),
  }
})

const httpOf = (p: Platform) => {
  if (!p.http) throw new CommError('unsupported', 'O navegador não acessa aparelhos da rede local. Use o aplicativo Android.')
  return p.http
}

/** Ponte ESP32 deste projeto (firmware/esp32-ir-bridge), por Wi-Fi. */
registerEmitter('esp32', (c, p, token) => {
  const base = `http://${c.host}${c.port && c.port !== 80 ? `:${c.port}` : ''}`
  const call = async (r: Omit<HttpRequest, 'url'> & { path: string }) => {
    const res = await httpOf(p)({ ...r, url: base + r.path, headers: { 'Content-Type': 'application/json', ...(token ? { 'X-Bridge-Token': token } : {}) } })
    if (res.status === 401) throw new CommError('auth', 'A ponte ESP32 recusou a senha')
    if (res.status === 408) return null
    if (res.status !== 200) throw new CommError('protocol', `A ponte ESP32 respondeu com o código ${res.status}`)
    return JSON.parse(res.body)
  }
  return {
    async send(s) { await call({ path: '/ir/send', method: 'POST', body: JSON.stringify(s) }) },
    async test() { const i = await call({ path: '/info' }); return `Ponte ${i?.name ?? ''} · versão ${i?.version ?? '?'}` },
    async learn(ms, aborted) {
      await call({ path: '/ir/learn', method: 'POST', body: JSON.stringify({ timeoutMs: ms }) })
      for (const end = Date.now() + ms; Date.now() < end && !aborted(); ) {
        await sleep(700)
        const r = await call({ path: '/ir/learned' })
        if (r?.pulses?.length) return { frequency: r.frequency ?? 38000, pulses: r.pulses }
      }
      throw new CommError('timeout', 'Nenhum sinal foi captado')
    },
  }
})

registerEmitter('esp32-ble', (c, p, token) => {
  const ble = () => { if (!p.ble) throw new CommError('unsupported', 'Bluetooth indisponível neste dispositivo'); return p.ble }
  const run = async (msg: object, ms = 6000) =>
    parseBleReply(await ble().exchange(c.bleId!, BLE.service, BLE.write, BLE.notify, bleFrames({ ...msg, token: token ?? '' }), ms))
  return {
    async send(s) { await run({ op: 'send', ...s }) },
    async test() { const r = await run({ op: 'info' }); return `Ponte ${r.name ?? ''} · versão ${r.version ?? '?'}` },
    async learn(ms) {
      const r = await run({ op: 'learn', timeoutMs: ms }, ms + 2000)
      if (!r.pulses?.length) throw new CommError('timeout', 'Nenhum sinal foi captado')
      return { frequency: r.frequency ?? 38000, pulses: r.pulses }
    },
  }
})

const cap = (s: string) => s[0].toUpperCase() + s.slice(1)
const TAS_FAN: Record<string, string> = { auto: 'Auto', min: 'Min', low: 'Low', medium: 'Medium', mediumHigh: 'Medium', high: 'High', max: 'Max' }
/** JSON IRHVAC da Tasmota: o próprio emissor gera o sinal, com a mesma biblioteca. */
export function tasmotaHvac(protocol: string, model: number | undefined, s: AcState) {
  const on = (b: boolean) => (b ? 'On' : 'Off')
  const sw = (v: string) => ({ leftMax: 'Left max', rightMax: 'Right max', upperMiddle: 'Middle' })[v] ?? cap(v)
  return {
    Vendor: protocol, Model: model ?? -1, Power: on(s.power), Mode: cap(s.mode), Celsius: 'On', Temp: s.temp, FanSpeed: TAS_FAN[s.fan], SwingV: sw(s.swingV), SwingH: sw(s.swingH),
    Quiet: on(s.quiet), Turbo: on(s.turbo), Econo: on(s.eco), Light: on(s.light), Filter: on(s.ionizer), Clean: on(s.clean), Beep: on(s.beep), Sleep: s.sleep ? 0 : -1,
  }
}
registerEmitter('tasmota', (c, p, secret) => {
  const cmd = async (cmnd: string) => {
    const [user, password] = (secret ?? '').includes(':') ? secret!.split(/:(.*)/s) : ['admin', secret ?? '']
    const auth = secret ? `user=${encodeURIComponent(user)}&password=${encodeURIComponent(password)}&` : ''
    const r = await httpOf(p)({ url: `http://${c.host}/cm?${auth}cmnd=${encodeURIComponent(cmnd)}` })
    if (r.status !== 200) throw new CommError('protocol', `A Tasmota respondeu com o código ${r.status}`)
    const o = JSON.parse(r.body)
    if (o.WARNING) throw new CommError('auth', 'A Tasmota pede usuário e senha')
    if (o.Command === 'Unknown' || o.Command === 'Error') throw new CommError('unsupported', 'Esta Tasmota não tem o módulo de infravermelho completo (tasmota32-ir)')
    return o
  }
  return {
    async send(s: IrSignal, ctx?: EmitContext) {
      const k = ctx?.control
      if (k?.kind === 'irremote' && !['KELON', 'KELON168', 'YORK'].includes(k.protocol) && !ctx!.state.windFree) {
        await cmd('IRHVAC ' + JSON.stringify(tasmotaHvac(k.protocol, k.model, ctx!.state)))
      } else await cmd(`IRsend 0,${s.pulses.map(Math.round).join(',')}`)
    },
    async test() { const r = await cmd('Status 2'); return `Tasmota ${r.StatusFWR?.Version ?? ''}` },
  }
})
