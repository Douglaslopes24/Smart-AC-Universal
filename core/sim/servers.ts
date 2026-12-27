import { bleFrames, joinFrames } from '../bluetooth/bridge.ts'
import { checksum } from '../emitters/broadlink.ts'
import { encodeMdnsAnswer } from '../discovery/dns.ts'
import { broadlinkToSignal, signalToBroadlink, type IrSignal } from '../ir/pulses.ts'
import { Aes128, hexBytes } from '../security/aes.ts'
import type { AcState, Fan, Mode } from '../state/types.ts'
import type { HttpRequest, HttpResponse } from '../platform/types.ts'
import { greeOpen, greeSeal, type GreeCipher } from '../wifi/gree.ts'
import type { Host } from './network.ts'
import type { VirtualUnit } from './unit.ts'

/** Aparelhos virtuais que falam os protocolos reais, byte a byte. */
export interface IrPort { emit(s: IrSignal): void; learning: boolean; captured: IrSignal | null }
const u16 = (b: Uint8Array, i: number) => b[i] | (b[i + 1] << 8)
const put16 = (b: Uint8Array, i: number, v: number) => { b[i] = v & 255; b[i + 1] = (v >> 8) & 255 }

export function broadlinkServer(o: { ip: string; mac: string; type: number; name: string; port: IrPort; online: () => boolean; temperature: () => number }): Host {
  const IV = hexBytes('562e17996d093d28ddb3ba695a2e6f58'), first = new Aes128(hexBytes('097628343fe99e23765c1513accf8b02'))
  let session: Aes128 | null = null, id = 0
  const mac = hexBytes(o.mac).reverse()
  return {
    ip: o.ip, online: o.online,
    udp: {
      80: (d, reply) => {
        if (d.length === 0x30 && d[0x26] === 6) {
          const r = new Uint8Array(0x80)
          r.set(hexBytes('5aa5aa555aa5aa55')); put16(r, 0x34, o.type); r.set(mac, 0x3a); r.set(new TextEncoder().encode(o.name), 0x40)
          return reply(r)
        }
        if (d.length < 0x38) return
        const copy = d.slice(); copy[0x20] = copy[0x21] = 0
        if (checksum(copy) !== u16(d, 0x20)) return
        const cmd = u16(d, 0x26), aes = cmd === 0x65 ? first : session
        const answer = (err: number, body: Uint8Array | null) => {
          const pad = body ? new Uint8Array(Math.ceil(body.length / 16) * 16) : new Uint8Array(0)
          if (body) pad.set(body)
          const enc = body ? (cmd === 0x65 ? first : session!).encryptCbc(pad, IV) : pad, r = new Uint8Array(0x38 + enc.length)
          r.set(d.subarray(0, 0x38)); put16(r, 0x20, 0); put16(r, 0x22, err & 0xffff); r.set(enc, 0x38); put16(r, 0x20, checksum(r))
          reply(r)
        }
        if (!aes || (cmd !== 0x65 && new DataView(d.buffer, d.byteOffset).getUint32(0x30, true) !== id)) return answer(-7, null)
        const p = aes.decryptCbc(d.slice(0x38), IV)
        if (cmd === 0x65) {
          const key = crypto.getRandomValues(new Uint8Array(16)), body = new Uint8Array(20)
          id = 1 + Math.floor(Math.random() * 1e6)
          new DataView(body.buffer).setUint32(0, id, true); body.set(key, 4)
          answer(0, body); session = new Aes128(key)
          return
        }
        const len = u16(p, 0), op = p[2], data = p.slice(6, 2 + len)
        const ok = (extra: Uint8Array = new Uint8Array(0)) => { const b = new Uint8Array(6 + extra.length); put16(b, 0, extra.length + 4); b[2] = op; b.set(extra, 6); answer(0, b) }
        if (op === 2) { ok(); o.port.emit(broadlinkToSignal(data)) }
        else if (op === 3) { o.port.learning = true; o.port.captured = null; ok() }
        else if (op === 4) { if (!o.port.captured) answer(-5, null); else { ok(signalToBroadlink(o.port.captured)); o.port.captured = null } }
        else if (op === 0x24) { const t = o.temperature(); ok(Uint8Array.from([Math.trunc(t), Math.round((t % 1) * 100), 50, 0])) } else answer(-3, null)
      },
    },
  }
}

export function daikinServer(o: { ip: string; mac: string; name: string; unit: VirtualUnit; online: () => boolean }): Host {
  const M: Record<Mode, string> = { auto: '1', dry: '2', cool: '3', heat: '4', fan: '6' }, MI: Record<string, Mode> = { 0: 'auto', 1: 'auto', 7: 'auto', 2: 'dry', 3: 'cool', 4: 'heat', 6: 'fan' }
  const F: Partial<Record<Fan, string>> = { auto: 'A', min: '3', low: '4', medium: '5', high: '6', max: '7' }, FI = Object.fromEntries(Object.entries(F).map(([k, v]) => [v, k])) as Record<string, Fan>
  const info = `ret=OK,type=aircon,reg=eu,dst=0,ver=3_3_9,rev=203DE8C,pow=${0},err=0,location=0,name=${encodeURIComponent(o.name)},icon=0,method=home only,port=30050,id=,pw=,lpw_flag=0,adp_kind=3,pv=2,cpv=2,mac=${o.mac.toUpperCase()},adp_mode=run,en_hol=0,ssid1=Casa`
  return {
    ip: o.ip, online: o.online,
    udp: { 30050: (d, reply) => { if (new TextDecoder().decode(d) === 'DAIKIN_UDP/common/basic_info') reply(new TextEncoder().encode(info)) } },
    http: (_r, path, q) => {
      const s = o.unit.state, ok = (b: string) => ({ status: 200, body: `ret=OK${b ? ',' + b : ''}` })
      if (path === '/common/basic_info') return { status: 200, body: info }
      if (path === '/aircon/get_model_info') return ok('model=0ABB,type=N,pv=2,cpv=2,mid=NA,humd=0,s_humd=0,acled=0,land=0,elec=0,temp=1,temp_rng=0,m_dtct=1,ac_dst=--,disp_dry=0,dmnd=0,en_scdltmr=1,en_frate=1,en_fdir=1,s_fdir=3,en_rtemp_a=0,en_spmode=7,en_ipw_sep=0,en_mompow=0')
      if (path === '/aircon/get_sensor_info') return ok(`htemp=${(s.roomTemp ?? 25).toFixed(1)},hhum=-,otemp=31.0,err=0,cmpfreq=${s.power ? 40 : 0}`)
      if (path === '/aircon/get_control_info') {
        const dir = (s.swingV !== 'off' ? 1 : 0) + (s.swingH !== 'off' ? 2 : 0), t = s.temp.toFixed(1), st = s.mode === 'dry' ? 'M' : s.mode === 'fan' ? '--' : t
        return ok(`pow=${+s.power},mode=${M[s.mode]},adv=${s.turbo ? '2' : s.eco ? '12' : ''},stemp=${st},shum=0,dt1=${t},dt2=M,dt3=${t},dt4=${t},dt5=${t},dt7=${t},dh1=0,dh2=50,dh3=0,dh4=0,dh5=0,dh7=0,dhh=50,b_mode=${M[s.mode]},b_stemp=${st},b_shum=0,alert=255,f_rate=${s.quiet ? 'B' : F[s.fan] ?? 'A'},f_dir=${dir}`)
      }
      if (path === '/aircon/set_control_info') {
        for (const k of ['pow', 'mode', 'stemp', 'shum', 'f_rate', 'f_dir']) if (!q.has(k)) return { status: 200, body: 'ret=PARAM NG,msg=404 Not Found' }
        const t = parseFloat(q.get('stemp')!), dir = +q.get('f_dir')!, fr = q.get('f_rate')!
        o.unit.set({ power: q.get('pow') === '1', mode: MI[q.get('mode')!], ...(Number.isFinite(t) ? { temp: t } : {}), quiet: fr === 'B', fan: FI[fr] ?? o.unit.state.fan, swingV: dir & 1 ? 'auto' : 'off', swingH: dir & 2 ? 'auto' : 'off' })
        return ok('adv=')
      }
      if (path === '/aircon/set_special_mode') { const on = q.get('set_spmode') === '1'; o.unit.set(q.get('spmode_kind') === '1' ? { turbo: on, ...(on ? { eco: false } : {}) } : { eco: on, ...(on ? { turbo: false } : {}) }); return ok(`adv=${on ? (q.get('spmode_kind') === '1' ? 2 : 12) : ''}`) }
      return { status: 404, body: '' }
    },
  }
}

export function greeServer(o: { ip: string; mac: string; name: string; unit: VirtualUnit; online: () => boolean; cipher?: GreeCipher }): Host {
  const kind = o.cipher ?? 'ecb', key = 'St8Vw1Yz4Bc7Ef0H'
  const MODE: Mode[] = ['auto', 'cool', 'dry', 'fan', 'heat'], FAN: Fan[] = ['auto', 'min', 'low', 'medium', 'high', 'max']
  const SV = ['off', 'auto', 'highest', 'high', 'middle', 'low', 'lowest'], SH = ['off', 'auto', 'leftMax', 'left', 'middle', 'right', 'rightMax']
  const get = (s: AcState): Record<string, number> => ({
    Pow: +s.power, Mod: MODE.indexOf(s.mode), SetTem: s.temp, TemSen: Math.round(s.roomTemp ?? 25) + 40, WdSpd: FAN.indexOf(s.fan), Health: +s.ionizer, Blo: +s.clean, SwhSlp: +s.sleep, Lig: +s.light,
    SwUpDn: SV.indexOf(s.swingV), SwingLfRig: SH.indexOf(s.swingH), Quiet: s.quiet ? 2 : 0, Tur: +s.turbo, SvSt: +s.eco,
  })
  return {
    ip: o.ip, online: o.online,
    udp: {
      7000: async (d, reply) => {
        const send = async (p: object, k?: string) => reply(new TextEncoder().encode(JSON.stringify({ t: 'pack', i: k ? 0 : 1, uid: 0, cid: o.mac, tcid: '', ...(await greeSeal(p, kind, k)) })))
        let m: any
        try { m = JSON.parse(new TextDecoder().decode(d)) } catch { return }
        if (m.t === 'scan') return send({ t: 'dev', cid: o.mac, bc: 'gree', brand: 'gree', catalog: 'gree', mac: o.mac, mid: '10001', model: 'gree', name: o.name, series: 'gree', vender: '1', ver: 'V1.1.13', lock: 0 })
        if (m.t !== 'pack' || m.tcid !== o.mac || !!m.tag !== (kind === 'gcm')) return
        let p: any
        try { p = await greeOpen(m, kind, m.i === 1 ? undefined : key) } catch { return }
        if (p.t === 'bind') return send({ t: 'bindok', mac: o.mac, key, r: 200 })
        if (p.t === 'status') { const v = get(o.unit.state); return send({ t: 'dat', mac: o.mac, r: 200, cols: p.cols, dat: p.cols.map((c: string) => v[c] ?? 0) }, key) }
        if (p.t === 'cmd') {
          const v = { ...get(o.unit.state), ...Object.fromEntries(p.opt.map((c: string, i: number) => [c, p.p[i]])) }
          o.unit.set({ power: v.Pow === 1, mode: MODE[v.Mod], temp: v.SetTem, fan: FAN[v.WdSpd], ionizer: !!v.Health, clean: !!v.Blo, sleep: !!v.SwhSlp, light: !!v.Lig, swingV: SV[v.SwUpDn] as any, swingH: SH[v.SwingLfRig] as any, quiet: v.Quiet > 0, turbo: !!v.Tur, eco: !!v.SvSt })
          return send({ t: 'res', mac: o.mac, r: 200, opt: p.opt, p: p.p, val: p.p }, key)
        }
      },
    },
  }
}

/** Ponte ESP32: mesmas mensagens por HTTP e por Bluetooth. */
export function bridgeHandler(o: { name: string; token: string; port: IrPort }) {
  const op = (m: any): any => {
    if (m.token !== o.token) return { error: 'auth' }
    if (m.op === 'info') return { name: o.name, version: '1.0.0', learn: true }
    if (m.op === 'send') { if (!Array.isArray(m.pulses) || m.pulses.length < 4 || m.pulses.length > 1024) return { error: 'signal' }; o.port.emit({ frequency: m.frequency, pulses: m.pulses }); return { ok: true } }
    if (m.op === 'learn') { o.port.learning = true; o.port.captured = null; return { ok: true } }
    if (m.op === 'learned') { const c = o.port.captured; o.port.captured = null; return c ?? { pending: true } }
    return { error: 'op' }
  }
  return {
    http: (r: HttpRequest, path: string): HttpResponse => {
      const name = ({ '/info': 'info', '/ir/send': 'send', '/ir/learn': 'learn', '/ir/learned': 'learned' } as Record<string, string>)[path]
      if (!name) return { status: 404, body: '' }
      const a = op({ ...(r.body ? JSON.parse(r.body) : {}), op: name, token: r.headers?.['X-Bridge-Token'] ?? '' })
      return { status: a.error === 'auth' ? 401 : a.pending ? 408 : a.error ? 400 : 200, body: JSON.stringify(a) }
    },
    async ble(chunks: Uint8Array[], timeoutMs: number): Promise<Uint8Array> {
      const m = JSON.parse(new TextDecoder().decode(joinFrames(chunks)))
      let a = op(m)
      if (m.op === 'learn' && !a.error) for (const end = Date.now() + Math.min(m.timeoutMs, timeoutMs); Date.now() < end; ) { a = op({ op: 'learned', token: m.token }); if (!a.pending) break; await new Promise((r) => setTimeout(r, 120)) }
      return joinFrames(bleFrames(a.pending ? {} : a))
    },
  }
}

export const mdnsHost = (list: { service: string; name: string; host: string; ip: string; port: number; txt: Record<string, string>; online: () => boolean }[]): Host[] =>
  list.map((s) => ({ ip: `mdns-${s.ip}`, group: '224.0.0.251', online: s.online, udp: { 5353: (_d, reply) => reply(encodeMdnsAnswer(s.service, s.name, s.host, s.ip, s.port, s.txt)) } }))

export interface HaUnit { entityId: string; unit: VirtualUnit; area: string; maker: string; model: string; assumed?: boolean }
export function homeAssistantServer(o: { ip: string; token: string; units: HaUnit[]; online: () => boolean; onOriginal?: () => void }): Host & { push(): void } {
  const MODE: Record<Mode, string> = { auto: 'auto', cool: 'cool', heat: 'heat', dry: 'dry', fan: 'fan_only' }, BACK: Record<string, Mode> = Object.fromEntries(Object.entries(MODE).map(([k, v]) => [v, k])) as any
  const peers = new Set<(o: unknown) => void>()
  const assumed = new Map<string, AcState>()
  for (const u of o.units) if (u.assumed) assumed.set(u.entityId, { ...u.unit.state })
  const entity = (u: HaUnit) => {
    const s = assumed.get(u.entityId) ?? u.unit.state, c = u.unit.spec.caps
    return {
      entity_id: u.entityId, state: u.unit.plugged || u.assumed ? (s.power ? MODE[s.mode] : 'off') : 'unavailable', last_updated: new Date().toISOString(), attributes: {
        friendly_name: u.unit.spec.name, hvac_modes: ['off', ...c.modes.map((m) => MODE[m])], min_temp: c.temp.min, max_temp: c.temp.max, target_temp_step: c.temp.step, temperature: s.temp, current_temperature: u.unit.state.roomTemp && Math.round(u.unit.state.roomTemp * 2) / 2,
        fan_modes: c.fans, fan_mode: s.fan, swing_modes: ['off', 'vertical'], swing_mode: s.swingV === 'off' ? 'off' : 'vertical', preset_modes: ['none', 'eco', 'boost', 'sleep'], preset_mode: s.eco ? 'eco' : s.turbo ? 'boost' : s.sleep ? 'sleep' : 'none', supported_features: 441,
        ...(u.assumed ? { assumed_state: true } : {}),
      },
    }
  }
  const changed = (u: HaUnit) => { for (const p of peers) p({ event_type: 'state_changed', data: { entity_id: u.entityId, new_state: entity(u) } }) }
  for (const u of o.units) if (!u.assumed) u.unit.onChange(() => changed(u))
  return {
    ip: o.ip, online: o.online, push: () => o.units.forEach(changed),
    socket: (peer) => {
      let ok = false, sub: number | null = null
      const event = (e: unknown) => { if (sub !== null) peer.send({ id: sub, type: 'event', event: e }) }
      peer.send({ type: 'auth_required', ha_version: '2026.12.1' })
      return {
        closed: () => void peers.delete(event),
        message: (m) => {
          if (!ok) {
            if (m.type === 'auth' && m.access_token === o.token) { ok = true; peer.send({ type: 'auth_ok', ha_version: '2026.12.1' }) } else { peer.send({ type: 'auth_invalid', message: 'Invalid access token' }); setTimeout(() => peer.close(), 60) }
            return
          }
          const res = (result: unknown) => peer.send({ id: m.id, type: 'result', success: true, result }), no = (message: string) => peer.send({ id: m.id, type: 'result', success: false, error: { code: 'invalid', message } })
          switch (m.type) {
            case 'ping': return peer.send({ id: m.id, type: 'pong' })
            case 'subscribe_events': sub = m.id; peers.add(event); return res(null)
            case 'get_config': return res({ location_name: 'Casa virtual', unit_system: { temperature: '°C' } })
            case 'get_states': return res([...o.units.map(entity), { entity_id: 'sensor.sala_temperatura', state: '26.4', attributes: { friendly_name: 'Sala temperatura', device_class: 'temperature', unit_of_measurement: '°C' } }, { entity_id: 'light.sala', state: 'on', attributes: {} }])
            case 'config/area_registry/list': return res([...new Set(o.units.map((u) => u.area))].map((a) => ({ area_id: a, name: a })))
            case 'config/device_registry/list': return res(o.units.map((u) => ({ id: `d-${u.entityId}`, area_id: u.area, manufacturer: u.maker, model: u.model })))
            case 'config/entity_registry/list': return res(o.units.map((u) => ({ entity_id: u.entityId, device_id: `d-${u.entityId}`, area_id: null })))
            case 'call_service': {
              const u = o.units.find((x) => x.entityId === m.target?.entity_id), d = m.service_data ?? {}
              if (m.domain !== 'climate' || !u) return no('Entity not found')
              if (!u.unit.plugged && !u.assumed) return no('Device unavailable')
              const p: Partial<AcState> | null = m.service === 'set_hvac_mode' ? (d.hvac_mode === 'off' ? { power: false } : BACK[d.hvac_mode] ? { power: true, mode: BACK[d.hvac_mode] } : null)
                : m.service === 'set_temperature' ? { temp: d.temperature } : m.service === 'set_fan_mode' ? { fan: d.fan_mode } : m.service === 'set_swing_mode' ? { swingV: d.swing_mode === 'off' ? 'off' : 'auto' }
                : m.service === 'set_preset_mode' ? { eco: d.preset_mode === 'eco', turbo: d.preset_mode === 'boost', sleep: d.preset_mode === 'sleep' } : null
              if (!p) return no('Unsupported')
              res(null)
              if (u.assumed) { assumed.set(u.entityId, { ...assumed.get(u.entityId)!, ...p }); changed(u) }
              u.unit.set(p)
              return
            }
            default: return no('Unknown command.')
          }
        },
      }
    },
  }
}
