import type { Catalog } from '../catalog/catalog.ts'
import type { IrEngine } from '../ir/engine.ts'
import type { IrSignal } from '../ir/pulses.ts'
import { CommError, sleep, type Platform, type SecretStore } from '../platform/types.ts'
import type { AcState } from '../state/types.ts'
import { DAIKIN_CAPS } from '../wifi/daikin.ts'
import { GREE_CAPS } from '../wifi/gree.ts'
import { VirtualLan } from './network.ts'
import { bridgeHandler, broadlinkServer, daikinServer, greeServer, homeAssistantServer, mdnsHost, type HaUnit, type IrPort } from './servers.ts'
import { VirtualUnit } from './unit.ts'

/** Credenciais da casa virtual. Não existem fora do simulador. */
export const SIM_BRIDGE_PASSWORD = 'casa-virtual'
export const SIM_HA_TOKEN = 'token-da-casa-virtual'
export const SIM_HA_URL = 'http://homeassistant.local:8123'

interface Port extends IrPort { id: string; name: string; rooms: string[] }

/**
 * Casa virtual: aparelhos, emissores e servidores que falam os protocolos verdadeiros.
 * O aplicativo passa pelos mesmos caminhos que usaria com equipamento real.
 */
export class VirtualHouse {
  readonly lan = new VirtualLan()
  readonly units: VirtualUnit[] = []
  readonly ports: Port[] = []
  outside = 32
  /** Interruptores do painel. */
  readonly faults = { irBlocked: false, haDown: false, wifiDown: false, phoneHasIr: false }
  lastSignal: { from: string; pulses: number; heardBy: string[]; signal: IrSignal } | null = null
  readonly platform: Platform
  private subs = new Set<() => void>()
  private timer: any
  private bleBridge: ReturnType<typeof bridgeHandler>

  private constructor(ir: IrEngine, secrets: SecretStore, units: VirtualUnit[]) {
    this.units = units
    const lan = this.lan, up = () => !this.faults.wifiDown, unit = (id: string) => units.find((u) => u.spec.id === id)!
    const port = (id: string, name: string, rooms: string[]): Port => { const p: Port = { id, name, rooms, learning: false, captured: null, emit: (s) => this.emit(p, s) }; this.ports.push(p); return p }
    const rm = port('rm4', 'Broadlink RM4 pro', ['Sala', 'Cozinha']), esp = port('esp32', 'Ponte ESP32', ['Quarto']), ble = port('ble', 'Ponte Bluetooth', ['Escritório']), phone = port('phone', 'Celular', ['Sala', 'Cozinha', 'Quarto', 'Escritório'])
    lan.add(broadlinkServer({ ip: '192.168.50.31', mac: '24dfa7b10031', type: 0x649b, name: 'RM da sala', port: rm, online: up, temperature: () => unit('samsung').state.roomTemp ?? 26 }))
    const bridge = bridgeHandler({ name: 'ponte-quarto', token: SIM_BRIDGE_PASSWORD, port: esp })
    lan.add({ ip: '192.168.50.32', online: up, http: bridge.http })
    this.bleBridge = bridgeHandler({ name: 'ponte-escritorio', token: SIM_BRIDGE_PASSWORD, port: ble })
    lan.add(daikinServer({ ip: '192.168.50.41', mac: '409f38d10041', name: 'Suíte', unit: unit('daikin'), online: () => up() && unit('daikin').plugged }))
    lan.add(greeServer({ ip: '192.168.50.42', mac: 'f4911e000042', name: 'Quarto infantil', unit: unit('gree'), online: () => up() && unit('gree').plugged }))
    const haUnits: HaUnit[] = [
      { entityId: 'climate.varanda', unit: unit('mitsubishi'), area: 'Varanda', maker: 'Mitsubishi Electric', model: 'MSZ-GE' },
      { entityId: 'climate.suite_daikin', unit: unit('daikin'), area: 'Suíte', maker: 'Daikin', model: 'BRP069B41' },
      { entityId: 'climate.quarto_lg', unit: unit('lg'), area: 'Quarto', maker: 'LG', model: 'AKB73757604', assumed: true },
    ]
    lan.add(homeAssistantServer({ ip: '192.168.50.10', token: SIM_HA_TOKEN, units: haUnits, online: () => up() && !this.faults.haDown }))
    for (const h of mdnsHost([
      { service: '_home-assistant._tcp.local', name: 'Casa virtual', host: 'homeassistant.local', ip: '192.168.50.10', port: 8123, txt: { location_name: 'Home Assistant', internal_url: SIM_HA_URL, version: '2026.12.1' }, online: up },
      { service: '_smartac-ir._tcp.local', name: 'ponte-quarto', host: 'ponte-quarto.local', ip: '192.168.50.32', port: 80, txt: { id: 'a1b2c3', version: '1.0.0' }, online: up },
      { service: '_hap._tcp.local', name: 'Panasonic Corredor', host: 'pana.local', ip: '192.168.50.60', port: 51827, txt: { id: 'AA:BB', ci: '21', md: 'Panasonic' }, online: up },
    ])) lan.add(h)
    lan.add({ ip: '192.168.50.77', group: '239.255.255.250', online: up,
      udp: { 1900: (_d, reply) => reply(new TextEncoder().encode('HTTP/1.1 200 OK\r\nLOCATION: http://192.168.50.77:49152/desc.xml\r\nST: urn:schemas-upnp-org:device:HVAC_System:1\r\nUSN: uuid:hvac\r\n\r\n')) },
      http: () => ({ status: 200, body: '<root><device><deviceType>urn:schemas-upnp-org:device:HVAC_System:1</deviceType><friendlyName>Central do corredor</friendlyName><manufacturer>Genérico</manufacturer><modelName>HV-1</modelName><UDN>uuid:hvac</UDN></device></root>' }) })
    this.platform = {
      kind: 'simulation', label: 'Casa virtual', secrets, udp: lan, http: lan.http, socket: lan.socket,
      ir: { info: async () => ({ available: this.faults.phoneHasIr, ranges: [[30000, 60000]] }), transmit: async (s) => { await sleep(40); phone.emit(s) } },
      ble: {
        scan: async (_s, ms, found) => { await sleep(Math.min(ms, 400)); found({ id: 'E4:5F:01:00:00:33', name: 'ponte-escritorio', rssi: -58 }) },
        exchange: async (id, _s, _w, _n, chunks, timeoutMs) => { await sleep(120); if (id !== 'E4:5F:01:00:00:33') throw new CommError('timeout', 'A ponte Bluetooth não respondeu'); return this.bleBridge.ble(chunks, timeoutMs) },
      },
      requestDiscoveryPermission: async () => true,
    }
    for (const u of units) u.onChange(() => this.changed())
    void ir
  }

  static async create(ir: IrEngine, catalog: Catalog, secrets: SecretStore): Promise<VirtualHouse> {
    const of = async (id: string, name: string, room: string, modelId: string, roomTemp: number) => {
      const m = catalog.get(modelId)
      if (!m) throw new Error(`Modelo ${modelId} ausente na base`)
      return new VirtualUnit({ id, name, room, brand: m.brand, model: m.name, caps: await catalog.capabilities(m.control, m.caps), control: m.control, ...(m.control.kind === 'codeset' ? { codeset: await catalog.codeset(m.control.id) } : {}), roomTemp }, ir)
    }
    const units = [
      await of('samsung', 'Ar da sala', 'Sala', SIM_MODELS.samsung, 28.5), await of('consul', 'Ar da cozinha', 'Cozinha', SIM_MODELS.consul, 29.5),
      await of('lg', 'Ar do quarto', 'Quarto', SIM_MODELS.lg, 27.5), await of('midea', 'Ar do escritório', 'Escritório', SIM_MODELS.midea, 28),
      new VirtualUnit({ id: 'daikin', name: 'Ar da suíte', room: 'Suíte', brand: 'Daikin', model: 'BRP069B41', caps: DAIKIN_CAPS, roomTemp: 26 }, ir),
      new VirtualUnit({ id: 'gree', name: 'Ar do quarto infantil', room: 'Quarto infantil', brand: 'Gree', model: 'Wi-Fi', caps: GREE_CAPS, roomTemp: 27 }, ir),
      new VirtualUnit({ id: 'mitsubishi', name: 'Ar da varanda', room: 'Varanda', brand: 'Mitsubishi Electric', model: 'MSZ-GE', caps: { modes: ['auto', 'cool', 'heat', 'dry', 'fan'], fans: ['auto', 'low', 'medium', 'high'], temp: { min: 16, max: 31, step: 0.5 }, swingV: ['off', 'auto'], swingH: [], features: ['eco', 'turbo', 'sleep'] }, roomTemp: 30 }, ir),
    ]
    return new VirtualHouse(ir, secrets, units)
  }

  onChange(cb: () => void) { this.subs.add(cb); return () => void this.subs.delete(cb) }
  changed() { for (const s of this.subs) s() }
  /** Guarda e devolve o estado físico, para a casa continuar como estava. */
  snapshot() { return Object.fromEntries(this.units.map((u) => [u.spec.id, u.state])) }
  restore(s: Record<string, AcState> | undefined) { for (const u of this.units) if (s?.[u.spec.id]) u.state = { ...u.state, ...s[u.spec.id] } }
  start() { this.timer ??= setInterval(() => { for (const u of this.units) u.tick(this.outside, 1) }, 1000) }
  stop() { clearInterval(this.timer); this.timer = undefined }
  setFault(k: keyof VirtualHouse['faults'], v: boolean) { this.faults[k] = v; if (v && (k === 'haDown' || k === 'wifiDown')) this.lan.dropSockets(); this.changed() }

  /** A luz infravermelha não atravessa paredes: só chega a quem está no mesmo ambiente. */
  private emit(p: Port, signal: IrSignal) {
    const heard = this.faults.irBlocked ? [] : this.units.filter((u) => p.rooms.includes(u.spec.room) && u.receive(signal)).map((u) => u.spec.name)
    this.lastSignal = { from: p.name, pulses: signal.pulses.length, heardBy: heard, signal }
    this.changed()
  }
  /** Alguém usa o controle original: o aparelho muda e o aplicativo não fica sabendo (se for infravermelho). */
  original(unitId: string, patch: Partial<AcState>): boolean {
    const u = this.units.find((x) => x.spec.id === unitId)
    if (!u) return false
    const signal = u.originalRemote(patch)
    if (signal) for (const p of this.ports) if (p.learning && p.rooms.includes(u.spec.room)) { p.captured = signal; p.learning = false }
    if (!u.plugged) return false
    if (signal) return u.receive(signal)
    u.set(patch)
    return true
  }
}

export const SIM_MODELS = { samsung: 'samsung/ar09hsfsbwkn', consul: 'consul/cbv12cbbna', lg: 'lg/akb73757604', midea: 'springer/split-hi-wall-maxiflex' }
