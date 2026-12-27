import { BROADLINK_IR } from '../emitters/broadlinkModels.ts'
import { BROADLINK_PORT, helloPacket, parseHello } from '../emitters/broadlink.ts'
import { DAIKIN_HELLO, DAIKIN_UDP_PORT, parseDaikin } from '../wifi/daikin.ts'
import { GREE_HELLO, GREE_PORT, parseGreeHello } from '../wifi/gree.ts'
import { BLE } from '../bluetooth/bridge.ts'
import { CommError, type Datagram, type NetworkInfo, type Platform } from '../platform/types.ts'
import { mdnsQuery, parseMdns, TYPE } from './dns.ts'

export type FoundKind = 'emitter' | 'ac' | 'hub' | 'other'
export interface Found {
  key: string
  kind: FoundKind
  /** Como cadastrar: 'broadlink', 'daikin', 'gree', 'esp32', 'esp32-ble', 'homeassistant'; null = só identificado. */
  adapter: string | null
  name: string
  manufacturer: string
  ip: string | null
  mac?: string
  connection: 'Wi-Fi' | 'Bluetooth'
  via: string
  /** Explica o que dá para fazer com ele. */
  hint: string
  data: Record<string, any>
}
export interface ProbeContext { platform: Platform; network: NetworkInfo; ms: number; found: (f: Found) => void; aborted: () => boolean }
export interface Probe { id: string; label: string; run(c: ProbeContext): Promise<void> }

async function broadcast(c: ProbeContext, data: Uint8Array, hosts: string[], port: number, on: (m: Datagram) => unknown, local?: number) {
  const s = await c.platform.udp!.open({ broadcast: true, ...(local ? { port: local } : {}) })
  s.onMessage((m) => { try { Promise.resolve(on(m)).catch(() => {}) } catch { /* pacote de outro serviço */ } })
  const send = () => Promise.all(hosts.map((h) => s.send(data, h, port).catch(() => {})))
  await send()
  const again = setInterval(send, Math.max(700, c.ms / 3))
  for (const end = Date.now() + c.ms; Date.now() < end && !c.aborted(); ) await new Promise((r) => setTimeout(r, Math.min(100, c.ms)))
  clearInterval(again); s.close()
}

const CLIMATE_BRANDS = /daikin|gree|midea|samsung|lg\b|panasonic|mitsubishi|fujitsu|hitachi|haier|hisense|tcl|toshiba|carrier|electrolux|sensibo|tado|nest|ecobee|cielo|clima|air.?con|hvac|thermostat/i
const SERVICES: Record<string, string> = {
  '_home-assistant._tcp.local': 'Home Assistant', '_smartac-ir._tcp.local': 'Ponte ESP32', '_hap._tcp.local': 'HomeKit', '_matter._tcp.local': 'Matter',
  '_matterc._udp.local': 'Matter', '_esphomelib._tcp.local': 'ESPHome', '_miio._udp.local': 'Xiaomi', '_http._tcp.local': 'HTTP',
}

export const probes: Probe[] = [
  {
    id: 'broadlink', label: 'Emissores Broadlink',
    run: (c) => broadcast(c, helloPacket(new Date(), c.network.address), [c.network.broadcast, '255.255.255.255'], BROADLINK_PORT, (m) => {
      const b = parseHello(m)
      if (!b) return
      const ir = !!BROADLINK_IR[b.type]
      c.found({
        key: `mac:${b.mac}`, kind: ir ? 'emitter' : 'other', adapter: ir && !b.locked ? 'broadlink' : null, name: b.name || b.model, manufacturer: 'Broadlink', ip: b.host, mac: b.mac, connection: 'Wi-Fi', via: 'Broadlink',
        hint: !ir ? 'Produto Broadlink sem infravermelho' : b.locked ? 'Bloqueado: no app Broadlink, desligue "Bloquear dispositivo"' : `${b.model}: emite e aprende sinais`, data: { ...b },
      })
    }),
  },
  {
    id: 'daikin', label: 'Daikin com Wi-Fi local',
    run: (c) => broadcast(c, DAIKIN_HELLO, [c.network.broadcast], DAIKIN_UDP_PORT, (m) => {
      const v = parseDaikin(new TextDecoder().decode(m.data))
      if (!v.mac) return
      const [maj, min] = (v.ver ?? '').split('_').map(Number), noLocal = v.protocol === 'DGC' && (maj < 2 || (maj === 2 && min < 8))
      c.found({
        key: `mac:${v.mac.toLowerCase()}`, kind: 'ac', adapter: noLocal ? null : 'daikin', name: v.name || 'Daikin', manufacturer: 'Daikin', ip: m.host, mac: v.mac.toLowerCase(), connection: 'Wi-Fi', via: 'Daikin UDP',
        hint: noLocal ? 'Este adaptador só funciona pela nuvem Onecta. Use o Home Assistant.' : 'Controle local com confirmação', data: { host: m.host },
      })
    }),
  },
  {
    id: 'gree', label: 'Gree e marcas compatíveis',
    run: (c) => broadcast(c, GREE_HELLO, [c.network.broadcast], GREE_PORT, async (m) => {
      const g = await parseGreeHello(m)
      if (g) c.found({ key: `mac:${g.mac}`, kind: 'ac', adapter: 'gree', name: g.name || `Gree ${g.mac.slice(-4)}`, manufacturer: g.brand === 'gree' ? 'Gree' : g.brand, ip: g.host, mac: g.mac, connection: 'Wi-Fi', via: 'Gree UDP', hint: 'Controle local com confirmação', data: { ...g } })
    }),
  },
  {
    id: 'mdns', label: 'Serviços mDNS',
    async run(c) {
      const inst = new Map<string, { service: string; port?: number; target?: string; txt?: Record<string, string>; from: string }>(), ips = new Map<string, string>()
      const emit = () => {
        for (const [full, i] of inst) {
          const ip = (i.target && ips.get(i.target)) || i.from, name = full.slice(0, full.length - i.service.length - 1) || full, txt = i.txt ?? {}
          const base = { ip, connection: 'Wi-Fi' as const, via: 'mDNS', data: { host: ip, port: i.port, txt, name } }
          switch (i.service) {
            case '_home-assistant._tcp.local':
              c.found({ ...base, key: `ha:${ip}`, kind: 'hub', adapter: 'homeassistant', name: txt.location_name || name, manufacturer: 'Home Assistant', hint: 'Conecte para usar os aparelhos dele', data: { ...base.data, url: txt.internal_url || txt.base_url || `http://${ip}:${i.port ?? 8123}` } }); break
            case '_smartac-ir._tcp.local':
              c.found({ ...base, key: `esp:${txt.id || ip}`, kind: 'emitter', adapter: 'esp32', name, manufacturer: 'Smart AC', hint: 'Ponte infravermelha ESP32' }); break
            case '_hap._tcp.local': {
              const ci = Number(txt.ci)
              if (ci === 9 || ci === 21 || CLIMATE_BRANDS.test(`${name} ${txt.md ?? ''}`)) c.found({ ...base, key: `hap:${txt.id || ip}`, kind: 'ac', adapter: null, name, manufacturer: txt.md || 'HomeKit', hint: 'Fala HomeKit. Adicione ao Home Assistant para controlar daqui.' })
              break
            }
            case '_esphomelib._tcp.local':
              if (CLIMATE_BRANDS.test(`${name} ${txt.friendly_name ?? ''} ${txt.project_name ?? ''}`)) c.found({ ...base, key: `esph:${ip}`, kind: 'ac', adapter: null, name: txt.friendly_name || name, manufacturer: 'ESPHome', hint: 'Controle pelo Home Assistant.' })
              break
            case '_matter._tcp.local': case '_matterc._udp.local': {
              const dt = Number(txt.dt)
              if (dt === 114 || dt === 769) c.found({ ...base, key: `mat:${name}`, kind: 'ac', adapter: null, name: txt.dn || name, manufacturer: 'Matter', hint: 'Adicione ao Home Assistant para controlar daqui.' })
              break
            }
            case '_http._tcp.local':
              if (/tasmota/i.test(name)) c.found({ ...base, key: `tas:${ip}`, kind: 'emitter', adapter: 'tasmota', name, manufacturer: 'Tasmota', hint: 'Serve como emissor se tiver o módulo de infravermelho' })
              else if (CLIMATE_BRANDS.test(name)) c.found({ ...base, key: `http:${ip}`, kind: 'other', adapter: null, name, manufacturer: '', hint: 'Identificado pelo nome; sem adaptador local.' })
              break
            default:
              if (CLIMATE_BRANDS.test(name)) c.found({ ...base, key: `mdns:${ip}`, kind: 'other', adapter: null, name, manufacturer: SERVICES[i.service] ?? '', hint: 'Identificado, sem adaptador local.' })
          }
        }
      }
      await broadcast(c, mdnsQuery(Object.keys(SERVICES)), ['224.0.0.251'], 5353, (m) => {
        const recs = parseMdns(m.data)
        for (const r of recs) if (r.type === TYPE.PTR && SERVICES[r.name] && !inst.has(r.data)) inst.set(r.data, { service: r.name, from: m.host })
        for (const r of recs) {
          const i = inst.get(r.name)
          if (r.type === TYPE.A) ips.set(r.name, r.data)
          else if (i && r.type === TYPE.SRV) { i.port = r.data.port; i.target = r.data.target } else if (i && r.type === TYPE.TXT) i.txt = r.data
        }
      })
      emit()
    },
  },
  {
    id: 'ssdp', label: 'Serviços SSDP / UPnP',
    async run(c) {
      const seen = new Set<string>(), jobs: Promise<unknown>[] = []
      const q = new TextEncoder().encode('M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\nST: ssdp:all\r\n\r\n')
      await broadcast(c, q, ['239.255.255.250'], 1900, (m) => {
        const h = Object.fromEntries(new TextDecoder().decode(m.data).split('\r\n').slice(1).map((l) => { const i = l.indexOf(':'); return [l.slice(0, i).toLowerCase(), l.slice(i + 1).trim()] }))
        const loc = h.location
        if (!loc || seen.has(loc) || !c.platform.http) return
        seen.add(loc)
        // Só consulta a descrição no mesmo endereço que respondeu.
        let url: URL
        try { url = new URL(loc) } catch { return }
        if (url.protocol !== 'http:' || url.hostname !== m.host) return
        jobs.push(c.platform.http({ url: loc, timeoutMs: 2500 }).then((r) => {
          const tag = (t: string) => r.body.match(new RegExp(`<${t}>([^<]*)</${t}>`, 'i'))?.[1]?.trim() ?? ''
          const type = tag('deviceType'), name = tag('friendlyName'), maker = tag('manufacturer')
          if (/HVAC/i.test(type) || CLIMATE_BRANDS.test(`${name} ${tag('modelName')}`) && !/tv|soundbar|speaker|router|printer/i.test(`${name} ${type} ${tag('modelName')} ${tag('modelDescription')}`))
            c.found({ key: `upnp:${tag('UDN') || loc}`, kind: 'ac', adapter: null, name: name || 'Climatizador UPnP', manufacturer: maker, ip: m.host, connection: 'Wi-Fi', via: 'SSDP', hint: 'Identificado, sem adaptador local. Tente pelo Home Assistant.', data: { host: m.host, type } })
        }).catch(() => {}))
      })
      await Promise.all(jobs)
    },
  },
]

/** Procura em paralelo. Exige consentimento explícito: varrer a rede sem o usuário pedir não é permitido. */
export async function discover(platform: Platform, opt: { consent: boolean; ms?: number; onFound: (f: Found) => void; onProbe?: (id: string, state: 'running' | 'done' | 'error') => void; aborted?: () => boolean }): Promise<Found[]> {
  if (!opt.consent) throw new CommError('auth', 'A busca só começa com a sua autorização')
  const all = new Map<string, Found>()
  const add = (f: Found) => {
    const old = all.get(f.key)
    if (old && (old.adapter || !f.adapter)) return
    all.set(f.key, f); opt.onFound(f)
  }
  const aborted = opt.aborted ?? (() => false), ms = opt.ms ?? 5000, jobs: Promise<void>[] = []
  const track = (id: string, p: Promise<void>) => { opt.onProbe?.(id, 'running'); jobs.push(p.then(() => opt.onProbe?.(id, 'done'), () => opt.onProbe?.(id, 'error'))) }
  if (platform.requestDiscoveryPermission && !(await platform.requestDiscoveryPermission())) throw new CommError('auth', 'O sistema não autorizou a busca na rede')
  if (platform.udp) {
    const network = await platform.udp.network()
    if (!network) throw new CommError('offline', 'Conecte o celular à rede Wi-Fi da casa')
    for (const p of probes) track(p.id, p.run({ platform, network, ms, found: add, aborted }))
  }
  if (platform.ble) track('ble', platform.ble.scan(BLE.service, ms, (d) => add({
    key: `ble:${d.id}`, kind: 'emitter', adapter: 'esp32-ble', name: d.name || 'Ponte ESP32', manufacturer: 'Smart AC', ip: null, connection: 'Bluetooth', via: 'Bluetooth LE', hint: `Ponte infravermelha por Bluetooth, sinal ${d.rssi} dBm`, data: { bleId: d.id },
  })))
  if (!jobs.length) throw new CommError('unsupported', 'O navegador não pode procurar aparelhos na rede. Use o aplicativo Android.')
  await Promise.all(jobs)
  return [...all.values()]
}
