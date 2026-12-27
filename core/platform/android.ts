import { fromBase64, toBase64 } from '../ir/pulses.ts'
import { CommError, type Platform } from './types.ts'

/** Conversa com a casca Android (android/…/Bridge.kt). Cada chamada tem um número; a resposta chega por window.__smartac. */
interface Native { call(id: number, method: string, args: string): void }
declare global { interface Window { SmartACNative?: Native; __smartac?: (id: number, ok: boolean, json: string) => void; __smartacEvent?: (name: string, json: string) => boolean } }

export const hasAndroid = () => typeof window !== 'undefined' && !!window.SmartACNative
let seq = 1
const waiting = new Map<number, { ok: (v: any) => void; fail: (e: Error) => void }>()
const listeners = new Map<string, Set<(v: any) => void>>()
function install() {
  if (window.__smartac) return
  window.__smartac = (id, ok, json) => {
    const w = waiting.get(id); if (!w) return
    waiting.delete(id)
    const v = JSON.parse(json)
    if (ok) w.ok(v); else w.fail(new CommError(v.code ?? 'protocol', v.message ?? 'Falha no sistema'))
  }
  window.__smartacEvent = (name, json) => { const v = JSON.parse(json), l = listeners.get(name); for (const f of l ?? []) f(v); return !!l?.size }
}
export function native<T = any>(method: string, args: object = {}): Promise<T> {
  install()
  return new Promise((ok, fail) => { const id = seq++; waiting.set(id, { ok, fail }); window.SmartACNative!.call(id, method, JSON.stringify(args)) })
}
export function on(name: string, cb: (v: any) => void): () => void {
  install()
  let s = listeners.get(name); if (!s) listeners.set(name, (s = new Set()))
  s.add(cb)
  return () => void s!.delete(cb)
}

let alarmOff: (() => void) | null = null
/** Só uma instância do núcleo atende os alarmes; na casa virtual, nenhuma. */
export function dropAlarms() { alarmOff?.(); alarmOff = null }

export async function androidPlatform(): Promise<Platform> {
  const i = await native<{ label: string; ble: boolean; vault: string }>('info')
  return {
    kind: 'android', label: i.label,
    ir: { info: () => native('ir.info'), transmit: (s) => native('ir.transmit', { frequency: s.frequency, pulses: s.pulses.map(Math.round) }) },
    udp: {
      network: () => native('net.info'),
      async open(opt = {}) {
        const { id } = await native<{ id: number }>('udp.open', opt)
        let off: (() => void) | null = null
        return {
          send: (data, host, port) => native('udp.send', { id, data: toBase64(data), host, port }),
          onMessage: (cb) => { off = on('udp', (m) => { if (m.id === id) cb({ data: fromBase64(m.data), host: m.host, port: m.port }) }) },
          close: () => { off?.(); void native('udp.close', { id }) },
        }
      },
    },
    http: (r) => native('http', r),
    socket: (url) => new WebSocket(url) as any,
    ...(i.ble ? {
      ble: {
        async scan(service, ms, found) { const off = on('ble', found); try { await native('ble.scan', { service, ms }) } finally { off() } },
        exchange: async (id, service, write, notify, chunks, timeoutMs) => fromBase64((await native<{ data: string }>('ble.exchange', { id, service, write, notify, chunks: chunks.map(toBase64), timeoutMs })).data),
      },
    } : {}),
    secrets: {
      level: i.vault,
      get: async (name) => (await native<{ value: string | null }>('secret.get', { name })).value,
      set: (name, value) => native('secret.set', { name, value }), remove: (name) => native('secret.remove', { name }),
    },
    alarms: { sync: (alarms) => native('alarm.sync', { alarms }), onAlarm: (cb) => { dropAlarms(); alarmOff = on('alarm', async (v) => { try { await cb(v.id) } finally { void native('alarm.done') } }) } },
    requestDiscoveryPermission: async () => (await native<{ granted: boolean }>('permission.discovery')).granted,
  }
}
