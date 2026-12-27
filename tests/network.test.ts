import { describe, expect, it } from 'vitest'
import { discover, type Found } from '../core/discovery/index.ts'
import { BroadlinkClient } from '../core/emitters/broadlink.ts'
import { createEmitter } from '../core/emitters/index.ts'
import { encodeMdnsAnswer, parseMdns } from '../core/discovery/dns.ts'
import { SIM_BRIDGE_PASSWORD } from '../core/sim/house.ts'
import { VirtualLan } from '../core/sim/network.ts'
import { greeServer } from '../core/sim/servers.ts'
import { DEFAULT_STATE } from '../core/state/types.ts'
import { DaikinClient, parseDaikin } from '../core/wifi/daikin.ts'
import { GreeClient } from '../core/wifi/gree.ts'
import { app } from './setup.ts'

describe('descoberta', () => {
  it('exige autorização explícita', async () => {
    const { house } = await app()
    await expect(discover(house.platform, { consent: false, onFound: () => {} })).rejects.toThrow('autorização')
    expect(house.lan.packets).toBe(0)
  })
  it('acha emissores, aparelhos, Home Assistant e Bluetooth, e diz o que não controla', async () => {
    const { house } = await app(), seen: Found[] = []
    const all = await discover(house.platform, { consent: true, ms: 250, onFound: (f) => seen.push(f) })
    const by = Object.fromEntries(all.map((f) => [f.name, f.adapter]))
    expect(by).toMatchObject({ 'RM da sala': 'broadlink', 'Suíte': 'daikin', 'Quarto infantil': 'gree', 'Home Assistant': 'homeassistant', 'ponte-quarto': 'esp32', 'ponte-escritorio': 'esp32-ble', 'Panasonic Corredor': null, 'Central do corredor': null })
    expect(all.every((f) => f.hint && f.connection)).toBe(true)
    expect(seen.length).toBe(all.length)
  })
  it('sem rede e sem Bluetooth, explica em vez de inventar', async () => {
    const { house } = await app(), { udp: _u, ble: _b, ...web } = house.platform
    await expect(discover(web, { consent: true, onFound: () => {} })).rejects.toThrow('navegador')
  })
  it('mDNS: escreve e lê um anúncio; pacote cortado não quebra', () => {
    const p = encodeMdnsAnswer('_http._tcp.local', 'Ar da sala. 2', 'ar.local', '10.0.0.9', 80, { id: 'x=y' }), r = parseMdns(p)
    expect(r.find((x) => x.type === 1)?.data).toBe('10.0.0.9')
    expect(r.find((x) => x.type === 16)?.data).toEqual({ id: 'x=y' })
    for (let i = 0; i < p.length; i++) expect(() => parseMdns(p.slice(0, i))).not.toThrow()
  })
})

describe('Broadlink', () => {
  const dev = { host: '192.168.50.31', mac: '24dfa7b10031', type: 0x649b }
  it('autentica, envia, aprende e mede temperatura', async () => {
    const { house, unit, ir } = await app(), b = new BroadlinkClient(house.lan, dev), s = unit('samsung')
    await b.sendIr(ir.encode('SAMSUNG_AC', { ...DEFAULT_STATE, power: true, temp: 19 }, { model: s.spec.control!.kind === 'irremote' ? s.spec.control!.model : undefined }))
    expect(s.state).toMatchObject({ power: true, temp: 19 })
    expect(await b.temperature()).toBeCloseTo(28.5, 1)
    const learning = b.learn(5000)
    setTimeout(() => house.original('samsung', { power: true, temp: 27 }), 300)
    expect(ir.decode(await learning)?.state?.temp).toBe(27)
  })
  it('renova a sessão quando o emissor reinicia', async () => {
    const a = await app(), b = new BroadlinkClient(a.house.lan, dev), other = new BroadlinkClient(a.house.lan, dev)
    await b.temperature(); await other.auth() // a segunda sessão derruba a primeira
    expect(await b.temperature()).toBeCloseTo(28.5, 1)
  })
  it('fora do ar: erro claro', async () => {
    const { house } = await app(); house.setFault('wifiDown', true)
    await expect(new BroadlinkClient(house.lan, dev).auth()).rejects.toThrow('não respondeu')
  })
})

describe('pontes ESP32', () => {
  it.each([['esp32', { host: '192.168.50.32' }, 'lg'], ['esp32-ble', { bleId: 'E4:5F:01:00:00:33' }, 'midea']] as const)('%s: envia, aprende e recusa senha errada', async (type, where, id) => {
    const { house, unit, ir } = await app(), cfg = { id: 'x', type, name: 'p', canLearn: true, ...where }, u = unit(id), c = u.spec.control as { protocol: string; model?: number }
    const e = createEmitter(cfg, house.platform, SIM_BRIDGE_PASSWORD)
    expect(await e.test()).toContain('1.0.0')
    await e.send(ir.encode(c.protocol, { ...DEFAULT_STATE, power: true, temp: 21 }, { model: c.model }))
    expect(u.state).toMatchObject({ power: true, temp: 21 })
    const l = e.learn!(4000, () => false)
    setTimeout(() => house.original(id, { temp: 25 }), 250)
    expect(ir.decode(await l)?.state?.temp).toBe(25)
    await expect(createEmitter(cfg, house.platform, 'errada').test()).rejects.toThrow('senha')
  })
})

describe('celular', () => {
  it('não finge ter infravermelho', async () => {
    const { house, ir } = await app(), e = createEmitter({ id: 'p', type: 'phone', name: 'Celular', canLearn: false }, house.platform, null), sig = ir.encode('COOLIX', DEFAULT_STATE)
    await expect(e.send(sig)).rejects.toThrow('não tem emissor')
    house.setFault('phoneHasIr', true)
    await expect(e.send(sig)).resolves.toBeUndefined()
  })
  it('usa a frequência mais próxima quando o celular só tem algumas fixas', async () => {
    const { house, ir } = await app(), sent: number[] = [], sig = ir.encode('COOLIX', DEFAULT_STATE)
    const phone = (ranges: [number, number][]) => createEmitter({ id: 'p', type: 'phone', name: 'Celular', canLearn: false }, { ...house.platform, ir: { info: async () => ({ available: true, ranges }), transmit: async (s) => { sent.push(s.frequency) } } }, null)
    await phone([[36000, 36000], [38400, 38400], [56000, 56000]]).send({ ...sig, frequency: 38000 })
    expect(sent).toEqual([38400])
    await expect(phone([[56000, 56000]]).send({ ...sig, frequency: 38000 })).rejects.toThrow('não alcança')
  })
})

describe('Daikin', () => {
  it('lê, escreve e confirma', async () => {
    const { house, unit } = await app(), d = new DaikinClient(house.lan.http, '192.168.50.41')
    expect((await d.basicInfo()).name).toBe('Suíte')
    await d.write({ ...DEFAULT_STATE, power: true, mode: 'cool', temp: 21.5, fan: 'high', swingV: 'auto' })
    expect(unit('daikin').state).toMatchObject({ power: true, temp: 21.5, fan: 'high', swingV: 'auto', swingH: 'off' })
    await d.write({ ...DEFAULT_STATE, power: true, mode: 'dry' })
    expect(await d.read()).toMatchObject({ mode: 'dry', power: true })
    await d.write({ ...DEFAULT_STATE, power: true, mode: 'cool', temp: 22, turbo: true })
    expect(await d.read()).toMatchObject({ turbo: true, temp: 22 })
  })
  it('recusa resposta estranha', () => { expect(() => parseDaikin('<html>')).toThrow('inesperada'); expect(() => parseDaikin('ret=PARAM NG')).toThrow('recusou') })
})

describe('Gree', () => {
  it.each(['ecb', 'gcm'] as const)('criptografia %s: vincula, lê e escreve', async (cipher) => {
    const { unit } = await app(), lan = new VirtualLan(), u = unit('gree')
    lan.latency = 1; lan.add(greeServer({ ip: '10.0.0.5', mac: 'f4911e000099', name: 'g', unit: u, online: () => true, cipher }))
    const g = new GreeClient(lan, { host: '10.0.0.5', mac: 'f4911e000099' })
    expect((await g.bind()).cipher).toBe(cipher)
    const want = { ...DEFAULT_STATE, power: true, mode: 'heat' as const, temp: 26, fan: 'medium' as const, swingV: 'middle' as const, swingH: 'left' as const, ionizer: true, quiet: true }
    await g.write(want)
    expect(await g.read()).toMatchObject({ ...want, roomTemp: 27 })
  })
})
