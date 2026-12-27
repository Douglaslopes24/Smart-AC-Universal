import { describe, expect, it } from 'vitest'
import { Automations, nextRun } from '../core/automation/automation.ts'
import { DeviceManager } from '../core/devices/manager.ts'
import { learnedCaps } from '../core/devices/learned.ts'
import { History } from '../core/history/history.ts'
import { suggestLinks } from '../core/homeassistant/climate.ts'
import { haSocketUrl } from '../core/homeassistant/client.ts'
import { SIM_BRIDGE_PASSWORD, SIM_HA_TOKEN, SIM_HA_URL } from '../core/sim/house.ts'
import { MemoryStore } from '../core/storage/store.ts'
import { DEFAULT_STATE } from '../core/state/types.ts'
import { DAIKIN_CAPS } from '../core/wifi/daikin.ts'
import { app, until } from './setup.ts'

const ha = async (a: Awaited<ReturnType<typeof app>>, token = SIM_HA_TOKEN) => { await a.house.platform.secrets.set('ha:token', token); const h = await a.m.connectHomeAssistant(SIM_HA_URL); await h.ready(2000); return h }

describe('estado e sincronização', () => {
  it.each(['samsung', 'consul'])('infravermelho (%s): o aparelho obedece e o estado fica ESTIMADO', async (id) => {
    const a = await app(), d = await a.addIr(id, (await a.rm4()).id)
    expect(a.m.live(d.id).confidence).toBe('unknown')
    a.m.command(d.id, { power: true, mode: 'cool', temp: 21 })
    expect(a.m.live(d.id)).toMatchObject({ pending: true, state: { power: true, temp: 21 } }) // o visor muda na hora
    await until(() => !a.m.live(d.id).pending)
    expect(a.unit(id).state).toMatchObject({ power: true, mode: 'cool', temp: 21 })
    expect(a.m.live(d.id)).toMatchObject({ confidence: 'estimated', comm: 'oneway', error: null })
    const [h] = await a.m.history.list()
    expect(h).toMatchObject({ result: 'sent', confirmation: 'none', channel: 'Infravermelho', tempAfter: 21, origin: 'user' })
  })
  it('sinal bloqueado: o aplicativo continua dizendo "estimado", nunca "confirmado"', async () => {
    const a = await app(), d = await a.addIr('samsung', (await a.rm4()).id)
    a.house.setFault('irBlocked', true)
    const r = await a.m.commandNow(d.id, { power: true })
    expect(a.unit('samsung').state.power).toBe(false)
    expect(r.confidence).toBe('estimated')
  })
  it('emissor fora do ar: volta ao estado anterior e registra a falha', async () => {
    const a = await app(), d = await a.addIr('samsung', (await a.rm4()).id)
    await a.m.commandNow(d.id, { power: true, temp: 22 })
    a.house.setFault('wifiDown', true)
    const r = await a.m.commandNow(d.id, { temp: 18 })
    expect(r).toMatchObject({ state: { temp: 22 }, confidence: 'estimated', pending: false })
    expect(r.error).toContain('não respondeu')
    expect((await a.m.history.list())[0]).toMatchObject({ result: 'failed', confirmation: 'none' })
  })
  it('toques rápidos viram um envio só', async () => {
    const a = await app(), d = await a.addIr('samsung', (await a.rm4()).id)
    await a.m.commandNow(d.id, { power: true, temp: 24 })
    const before = a.unit('samsung').received
    for (let t = 23; t >= 18; t--) a.m.command(d.id, { temp: t })
    await until(() => !a.m.live(d.id).pending)
    expect(a.unit('samsung').state.temp).toBe(18)
    expect(a.unit('samsung').received - before).toBe(1)
  })
  it('controle original usado: "corrigir" ajusta sem enviar', async () => {
    const a = await app(), d = await a.addIr('samsung', (await a.rm4()).id)
    await a.m.commandNow(d.id, { power: true, temp: 24 })
    a.house.original('samsung', { temp: 19 })
    expect(a.m.live(d.id).state.temp).toBe(24)
    const n = a.unit('samsung').received
    await a.m.correct(d.id, { temp: 19 })
    expect(a.m.live(d.id)).toMatchObject({ state: { temp: 19 }, confidence: 'estimated' })
    expect(a.unit('samsung').received).toBe(n)
  })
  it('protocolo de alternância (Midea/Coolix) acompanha a oscilação', async () => {
    const a = await app(), e = await a.m.saveEmitter({ type: 'esp32-ble', name: 'BLE', bleId: 'E4:5F:01:00:00:33', canLearn: true }, SIM_BRIDGE_PASSWORD), d = await a.addIr('midea', e.id)
    await a.m.commandNow(d.id, { power: true, mode: 'cool', temp: 22 })
    await a.m.commandNow(d.id, { temp: 23 })
    expect(a.unit('midea').state).toMatchObject({ power: true, mode: 'cool', temp: 23 })
    await a.m.commandNow(d.id, { power: false })
    expect(a.unit('midea').state.power).toBe(false)
    expect((await a.m.history.list())[0].channel).toBe('Bluetooth')
  })
  it('Daikin: confirma pela leitura e percebe mudança feita por fora', async () => {
    const a = await app(), d = await a.m.addDevice({ name: 'Suíte', room: 'Suíte', brand: 'Daikin', model: 'x', layout: 'daikin', caps: DAIKIN_CAPS, link: { type: 'daikin', host: '192.168.50.41' } })
    const r = await a.m.commandNow(d.id, { power: true, mode: 'cool', temp: 20.5 })
    expect(r).toMatchObject({ confidence: 'confirmed', comm: 'online', state: { temp: 20.5 } })
    expect((await a.m.history.list())[0].confirmation).toBe('confirmed')
    a.house.original('daikin', { temp: 25 }); await a.m.refresh(d.id)
    expect(a.m.live(d.id).state.temp).toBe(25)
    a.unit('daikin').plugged = false
    await a.m.refresh(d.id)
    expect(a.m.live(d.id)).toMatchObject({ confidence: 'unknown', comm: 'offline' })
    a.m.stopWatching()
  })
  it('Gree: a chave vai para o cofre, não para o cadastro', async () => {
    const a = await app(), d = await a.m.addDevice({ name: 'Kids', room: 'Quarto', brand: 'Gree', model: 'x', layout: 'gree', caps: a.unit('gree').spec.caps, link: { type: 'gree', host: '192.168.50.42', mac: 'f4911e000042' } })
    expect((await a.m.commandNow(d.id, { power: true, temp: 19 })).confidence).toBe('confirmed')
    expect(JSON.stringify(await a.store.all('devices'))).not.toContain('St8Vw1')
    expect(await a.house.platform.secrets.get(`gree:${d.id}`)).toContain('St8Vw1')
    a.m.stopWatching()
  })
  it('o estado sobrevive ao fechar; confirmado vira desconhecido até reler', async () => {
    const a = await app(), d = await a.addIr('samsung', (await a.rm4()).id)
    await a.m.commandNow(d.id, { power: true, temp: 20 })
    const again = new DeviceManager({ store: a.store, platform: a.house.platform, catalog: a.catalog, ir: a.ir })
    await again.load()
    expect(again.live(d.id)).toMatchObject({ confidence: 'estimated', state: { power: true, temp: 20 } })
  })
})

describe('Home Assistant', () => {
  it('monta o endereço do WebSocket', () => {
    expect(haSocketUrl('casa.local:8123')).toBe('ws://casa.local:8123/api/websocket')
    expect(haSocketUrl('https://x.ui.nabu.casa/')).toBe('wss://x.ui.nabu.casa/api/websocket')
    expect(() => haSocketUrl('ftp://x')).toThrow()
  })
  it('lista, comanda e recebe mudanças em tempo real', async () => {
    const a = await app(), h = await ha(a), list = await h.climates()
    expect(list.map((c) => [c.entity.entity_id, c.area, c.manufacturer])).toContainEqual(['climate.varanda', 'Varanda', 'Mitsubishi Electric'])
    const d = await a.m.addDevice({ name: 'Varanda', room: 'Varanda', brand: 'Mitsubishi Electric', model: '', layout: 'mitsubishi', caps: a.unit('mitsubishi').spec.caps, link: { type: 'ha', entityId: 'climate.varanda' } })
    const r = await a.m.commandNow(d.id, { power: true, mode: 'cool', temp: 21.5, fan: 'high', swingV: 'auto', eco: true })
    expect(a.unit('mitsubishi').state).toMatchObject({ power: true, temp: 21.5, fan: 'high', swingV: 'auto', eco: true })
    expect(r).toMatchObject({ confidence: 'confirmed', state: { temp: 21.5 } })
    a.house.original('mitsubishi', { temp: 27 })
    await until(() => a.m.live(d.id).state.temp === 27)
    a.m.disconnectHomeAssistant()
    expect(a.m.live(d.id).confidence).toBe('unknown')
  })
  it('assumed_state é estimado, não confirmado', async () => {
    const a = await app(); await ha(a)
    const d = await a.m.addDevice({ name: 'LG', room: 'Quarto', brand: 'LG', model: '', layout: 'lg', caps: a.unit('lg').spec.caps, link: { type: 'ha', entityId: 'climate.quarto_lg' } })
    expect((await a.m.commandNow(d.id, { power: true })).confidence).toBe('estimated')
    a.m.disconnectHomeAssistant()
  })
  it('token errado não fica tentando', async () => { const a = await app(); await expect(ha(a, 'errado')).rejects.toThrow('recusou o token'); expect(a.m.ha?.status).toBe('auth_failed') })
  it('cai e reconecta sozinho', async () => {
    const a = await app(), h = await ha(a)
    a.house.setFault('haDown', true); await until(() => h.status !== 'online')
    a.house.setFault('haDown', false); await until(() => h.status === 'online', 6000)
    a.m.disconnectHomeAssistant()
  })
  it('fora do ar, usa o infravermelho reserva', async () => {
    const a = await app(), d = await a.addIr('samsung', (await a.rm4()).id)
    await a.m.updateDevice(d.id, { link: { type: 'ha', entityId: 'climate.x' }, fallback: d.link })
    const r = await a.m.commandNow(d.id, { power: true, temp: 20 })
    expect(a.unit('samsung').state).toMatchObject({ power: true, temp: 20 })
    expect(r).toMatchObject({ confidence: 'estimated' }); expect(r.error).toContain('RM4')
  })
  it('sugere a associação certa', async () => {
    const a = await app(), h = await ha(a), devs = [{ id: '1', name: 'Ar da suíte', room: 'Suíte', brand: 'Daikin' }, { id: '2', name: 'Ar do quarto', room: 'Quarto', brand: 'LG' }, { id: '3', name: 'Sala', room: 'Sala', brand: 'Samsung' }]
    expect(suggestLinks(devs, await h.climates()).map((s) => [s.device.id, s.climate.entity.entity_id]).sort()).toEqual([['1', 'climate.suite_daikin'], ['2', 'climate.quarto_lg']])
    a.m.disconnectHomeAssistant()
  })
})

describe('controle aprendido', () => {
  it('sobe e desce por teclas relativas e só oferece o que foi aprendido', async () => {
    const a = await app(), e = await a.rm4(), s = { frequency: 38000, pulses: [100, 100, 100, 100] }
    const set = { deviceId: 'L', commands: { power: s, 'temp+': s, 'temp-': s, turbo: s } }, caps = learnedCaps(set)
    expect(caps.features).toEqual(['turbo']); expect(caps.swingV).toEqual([])
    await a.store.put('learned', 'L', set)
    const d = await a.m.addDevice({ id: 'L', name: 'x', room: 'Sala', brand: 'Outro', model: '', layout: 'universal', caps, link: { type: 'ir', control: { kind: 'learned' }, emitterId: e.id } })
    await a.m.commandNow(d.id, { power: true })
    let n = 0; a.house.onChange(() => { n++ })
    await a.m.commandNow(d.id, { temp: a.m.live(d.id).state.temp + 2 })
    expect(n).toBe(2)
  })
})

describe('automações', () => {
  it('calcula o próximo disparo', () => {
    const wed = new Date(2026, 0, 7, 10, 0).getTime()
    expect(new Date(nextRun({ type: 'weekly', days: [3], time: '09:30' }, wed)!)).toEqual(new Date(2026, 0, 14, 9, 30))
    expect(new Date(nextRun({ type: 'weekly', days: [1, 3], time: '22:05' }, wed)!)).toEqual(new Date(2026, 0, 7, 22, 5))
    expect(nextRun({ type: 'once', at: wed - 1 }, wed)).toBeNull()
    expect(nextRun({ type: 'weekly', days: [], time: '09:30' }, wed)).toBeNull()
  })
  it('executa no horário, uma vez só', async () => {
    const calls: unknown[] = [], auto = new Automations(new MemoryStore(), async (id, x) => { calls.push([id, x]); return 'ok' })
    const s = await auto.save({ name: 't', deviceId: 'd', enabled: true, trigger: { type: 'once', at: Date.now() + 120 }, action: { power: false } })
    await until(() => calls.length > 0)
    await auto.fire(s.id)
    expect(calls).toEqual([['d', { power: false }]])
    expect(auto.list()[0]).toMatchObject({ enabled: false, lastResult: 'ok' })
    auto.stop()
  })
  it('horário perdido por muito não dispara atrasado', async () => {
    let t = 1e12; const calls: unknown[] = [], auto = new Automations(new MemoryStore(), async () => { calls.push(1); return 'ok' }, { sync: async () => ({ exact: true }), onAlarm: () => {} }, () => t)
    const s = await auto.save({ name: 't', deviceId: 'd', enabled: true, trigger: { type: 'once', at: t + 1000 }, action: { power: true } })
    t += 3 * 3600_000
    expect(await auto.fire(s.id)).toContain('Perdida'); expect(calls).toEqual([])
  })
})

it('CSV do histórico não vira fórmula na planilha', () => {
  const csv = History.csv([{ id: '1', at: 0, deviceId: 'd', deviceName: '=HYPERLINK("x")', command: 'a;b', tempBefore: null, tempAfter: -1, result: 'sent', channel: 'Wi-Fi', via: 'v', confirmation: 'none', origin: 'user' }])
  expect(csv).toContain(`"'=HYPERLINK(""x"")"`); expect(csv).toContain('"-1"'); expect(DEFAULT_STATE.power).toBe(false)
})
