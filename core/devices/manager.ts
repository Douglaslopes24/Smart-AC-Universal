import type { Catalog } from '../catalog/catalog.ts'
import { createEmitter } from '../emitters/index.ts'
import type { Emitter, EmitterConfig } from '../emitters/types.ts'
import { History, type Channel } from '../history/history.ts'
import { HomeAssistantClient, type HaStatus } from '../homeassistant/client.ts'
import type { IrEngine } from '../ir/engine.ts'
import { CommError, type Platform } from '../platform/types.ts'
import { redact } from '../security/vault.ts'
import { describeChange } from '../state/describe.ts'
import { applyPatch, clampState, DEFAULT_STATE, sameState, type AcState } from '../state/types.ts'
import type { Store } from '../storage/store.ts'
import { createDriver, type Driver, type DriverServices, type Reading } from './drivers.ts'
import type { Device, LearnedSet, Link, LiveState } from './types.ts'

const FLUSH_MS = 280
const uid = () => Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4)

interface Slot {
  live: LiveState
  /** Último estado aceito pelo canal; é daqui que se calcula o que mudou. */
  sent: AcState
  sentConfidence: LiveState['confidence']
  /** true quando já houve ao menos um envio ou leitura. */
  known: boolean
  want: AcState | null
  origin: 'user' | 'automation'
  timer: any
  running: Promise<void> | null
  driver: Promise<Driver> | null
  unwatch: (() => void) | null
  poll: any
}

export class DeviceManager {
  readonly devices = new Map<string, Device>()
  readonly emitters = new Map<string, EmitterConfig>()
  readonly history: History
  ha: HomeAssistantClient | null = null
  private slots = new Map<string, Slot>()
  private subs = new Set<(id: string | null) => void>()
  private store: Store
  private platform: Platform
  private cache = new Map<string, Promise<Emitter>>()
  readonly services: DriverServices

  constructor(d: { store: Store; platform: Platform; catalog: Catalog; ir: IrEngine }) {
    this.store = d.store; this.platform = d.platform
    this.history = new History(d.store)
    this.services = {
      platform: d.platform, catalog: d.catalog, ir: d.ir, emitter: (id) => this.emitter(id), homeAssistant: () => this.ha,
      learned: (id) => d.store.get<LearnedSet>('learned', id), secret: (n) => d.platform.secrets.get(n), saveSecret: (n, v) => d.platform.secrets.set(n, v),
    }
  }

  onChange(cb: (id: string | null) => void) { this.subs.add(cb); return () => void this.subs.delete(cb) }
  private emit(id: string | null) { for (const s of this.subs) s(id) }

  async load() {
    for (const e of await this.store.all<EmitterConfig>('emitters')) this.emitters.set(e.id, e)
    for (const d of (await this.store.all<Device>('devices')).sort((a, b) => a.createdAt - b.createdAt)) {
      this.devices.set(d.id, d)
      const saved = await this.store.get<{ sent: AcState; confidence: LiveState['confidence']; at: number | null; lastCommand: string | null }>('states', d.id)
      this.slots.set(d.id, this.slot(d, saved))
    }
    this.emit(null)
  }

  private slot(d: Device, saved?: { sent: AcState; confidence: LiveState['confidence']; at: number | null; lastCommand: string | null }): Slot {
    const sent = saved?.sent ?? clampState({ ...DEFAULT_STATE, temp: d.defaultTemp ?? 23 }, d.caps)
    // Canal com retorno precisa ser lido de novo; o que estava salvo é só lembrança.
    const confidence = !saved || d.link.type !== 'ir' ? 'unknown' : saved.confidence
    return {
      live: { state: sent, confidence, pending: false, comm: d.link.type === 'ir' ? 'oneway' : 'unknown', updatedAt: saved?.at ?? null, lastCommand: saved?.lastCommand ?? null, error: null },
      sent, sentConfidence: confidence, known: !!saved && saved.confidence !== 'unknown', want: null, origin: 'user', timer: null, running: null, driver: null, unwatch: null, poll: null,
    }
  }

  live(id: string): LiveState { const s = this.slots.get(id); if (!s) throw new Error('Aparelho não encontrado'); return s.live }
  list() { return [...this.devices.values()] }

  // ---------- Emissores ----------
  private async emitter(id: string) {
    const cfg = this.emitters.get(id)
    if (!cfg) throw new CommError('unsupported', 'O emissor deste aparelho foi removido. Escolha outro em Personalizar.')
    let e = this.cache.get(id)
    if (!e) {
      e = (async () => createEmitter(cfg, this.platform, cfg.secret ? await this.platform.secrets.get(cfg.secret) : null))()
      this.cache.set(id, e)
      e.catch(() => this.cache.delete(id))
    }
    return { emitter: await e, name: cfg.name, ble: cfg.type === 'esp32-ble' }
  }
  getEmitter(id: string) { return this.emitter(id).then((x) => x.emitter) }
  async saveEmitter(cfg: Omit<EmitterConfig, 'id'> & { id?: string }, secret?: string): Promise<EmitterConfig> {
    const id = cfg.id ?? uid(), full: EmitterConfig = { ...cfg, id }
    if (secret) { full.secret = `emitter:${id}`; await this.platform.secrets.set(full.secret, secret) }
    await this.store.put('emitters', id, full)
    this.emitters.set(id, full); this.cache.delete(id)
    this.resetDrivers(); this.emit(null)
    return full
  }
  async removeEmitter(id: string) {
    const used = this.list().filter((d) => [d.link, d.fallback].some((l) => l?.type === 'ir' && l.emitterId === id))
    if (used.length) throw new Error(`Este emissor é usado por ${used.map((d) => d.name).join(', ')}`)
    const c = this.emitters.get(id)
    if (c?.secret) await this.platform.secrets.remove(c.secret)
    this.emitters.delete(id); this.cache.delete(id)
    await this.store.remove('emitters', id); this.emit(null)
  }

  // ---------- Aparelhos ----------
  async addDevice(d: Omit<Device, 'id' | 'createdAt' | 'look' | 'shortcuts' | 'defaultTemp'> & Partial<Pick<Device, 'look' | 'shortcuts' | 'defaultTemp' | 'id'>>): Promise<Device> {
    const dev: Device = {
      look: { skin: 'original', order: [], hidden: [], body: null, background: 'mode' }, shortcuts: [], defaultTemp: null,
      ...d, id: d.id ?? uid(), createdAt: Date.now() + this.devices.size,
    }
    await this.store.put('devices', dev.id, dev)
    this.devices.set(dev.id, dev); this.slots.set(dev.id, this.slot(dev))
    this.emit(null)
    this.attach(dev.id)
    return dev
  }
  async updateDevice(id: string, patch: Partial<Device>) {
    const old = this.devices.get(id)
    if (!old) throw new Error('Aparelho não encontrado')
    const dev = { ...old, ...patch, id }
    this.devices.set(id, dev)
    await this.store.put('devices', id, dev)
    if (patch.link || patch.caps) {
      this.detach(id)
      const s = this.slots.get(id)!
      s.driver = null
      if (patch.link && patch.link.type !== 'ir') { s.sentConfidence = 'unknown'; s.known = false; s.live = { ...s.live, confidence: 'unknown', comm: 'unknown', error: null } }
      if (patch.link?.type === 'ir') s.live = { ...s.live, comm: 'oneway', error: null, confidence: s.live.confidence === 'confirmed' ? 'estimated' : s.live.confidence }
      this.attach(id)
    }
    this.emit(id)
  }
  async removeDevice(id: string) {
    this.detach(id)
    clearTimeout(this.slots.get(id)?.timer)
    this.devices.delete(id); this.slots.delete(id)
    for (const t of ['devices', 'states', 'learned'] as const) await this.store.remove(t, id)
    await this.platform.secrets.remove(`gree:${id}`)
    this.emit(null)
  }

  // ---------- Home Assistant ----------
  async connectHomeAssistant(url: string, onStatus?: (s: HaStatus) => void): Promise<HomeAssistantClient> {
    this.ha?.stop()
    const h = new HomeAssistantClient(url, () => this.platform.secrets.get('ha:token'), this.platform.socket)
    this.ha = h
    this.resetDrivers()
    h.onStatus((s) => {
      onStatus?.(s)
      if (this.ha !== h) return
      for (const d of this.list()) if (d.link.type === 'ha') { if (s === 'online') { this.detach(d.id); this.attach(d.id) } else this.lost(d.id, 'Home Assistant desconectado') }
      this.emit(null)
    })
    h.start()
    return h
  }
  disconnectHomeAssistant() { this.ha?.stop(); this.ha = null; this.resetDrivers(); for (const d of this.list()) if (d.link.type === 'ha') this.lost(d.id, 'Home Assistant desconectado') }

  private resetDrivers() { for (const s of this.slots.values()) s.driver = null }
  private driver(id: string): Promise<Driver> {
    const s = this.slots.get(id)!, d = this.devices.get(id)!
    if (!s.driver) { const p = createDriver(d.link, this.services, d); s.driver = p; p.catch(() => { if (s.driver === p) s.driver = null }) }
    return s.driver
  }

  /** Chamado quando um comando falha em todos os canais do aparelho. */
  onFailure: (dev: Device, command: string, error: string) => void = () => {}

  // ---------- Leitura contínua ----------
  startWatching() { for (const id of this.devices.keys()) this.attach(id) }
  stopWatching() { for (const id of this.devices.keys()) this.detach(id) }
  private detach(id: string) { const s = this.slots.get(id); if (!s) return; s.unwatch?.(); s.unwatch = null; clearInterval(s.poll); s.poll = null }
  private attach(id: string) {
    const s = this.slots.get(id), dev = this.devices.get(id)
    if (!s || !dev || dev.link.type === 'ir' || s.unwatch || s.poll) return
    let alive = true
    s.unwatch = () => { alive = false }
    this.driver(id).then((d) => {
      if (!alive) return
      const off = d.watch?.((r) => this.reading(id, r))
      if (off) s.unwatch = () => { alive = false; off() }
      if (d.pollMs) s.poll = setInterval(() => void this.refresh(id), d.pollMs)
    }).catch(() => {})
    void this.refresh(id)
  }
  /** Lê o estado real, quando o canal permite. */
  async refresh(id: string): Promise<boolean> {
    try {
      const d = await this.driver(id)
      if (!d.read) return false
      const r = await d.read()
      this.reading(id, r)
      return true
    } catch (e: any) { this.lost(id, e.message); return false }
  }
  private reading(id: string, r: Reading) {
    const s = this.slots.get(id), dev = this.devices.get(id)
    if (!s || !dev || s.want || s.running) return // um pedido em andamento tem prioridade; ele mesmo lê de volta
    s.sent = r.state; s.sentConfidence = r.confidence; s.known = r.confidence !== 'unknown'
    s.live = { ...s.live, state: r.state, confidence: r.confidence, comm: r.confidence === 'unknown' ? 'offline' : 'online', updatedAt: Date.now(), error: null }
    void this.persist(id); this.emit(id)
  }
  private lost(id: string, error: string) {
    const s = this.slots.get(id)
    if (!s || s.running) return
    s.sentConfidence = 'unknown'
    s.live = { ...s.live, confidence: 'unknown', comm: 'offline', error: redact(error) }
    this.emit(id)
  }
  private persist(id: string) {
    const s = this.slots.get(id)!
    return this.store.put('states', id, { sent: s.sent, confidence: s.sentConfidence, at: s.live.updatedAt, lastCommand: s.live.lastCommand })
  }

  // ---------- Comandos ----------
  /** Pede uma mudança. O visual responde na hora; toques seguidos viram um único envio. */
  command(id: string, patch: Partial<AcState>, origin: 'user' | 'automation' = 'user') {
    const s = this.slots.get(id), dev = this.devices.get(id)
    if (!s || !dev) throw new Error('Aparelho não encontrado')
    const from = s.want ?? s.live.state
    s.want = clampState(applyPatch(from, patch), dev.caps)
    if (patch.roomTemp !== undefined) s.want.roomTemp = patch.roomTemp
    s.origin = origin
    s.live = { ...s.live, state: s.want, pending: true, error: null }
    this.emit(id)
    clearTimeout(s.timer)
    s.timer = setTimeout(() => this.flush(id), FLUSH_MS)
  }
  /** Envia já e espera o resultado. */
  async commandNow(id: string, patch: Partial<AcState>, origin: 'user' | 'automation' = 'user'): Promise<LiveState> {
    this.command(id, patch, origin)
    clearTimeout(this.slots.get(id)!.timer)
    await this.flush(id)
    return this.live(id)
  }
  private flush(id: string): Promise<void> {
    const s = this.slots.get(id)
    if (!s) return Promise.resolve()
    if (s.running) return s.running
    s.running = (async () => {
      while (s.want && this.devices.has(id)) {
        const next = s.want
        await this.send(id, s, next)
        if (s.want === next) s.want = null
      }
    })().finally(() => { s.running = null; if (this.slots.has(id)) this.emit(id) })
    return s.running
  }

  private async send(id: string, s: Slot, next: AcState) {
    const dev = this.devices.get(id)!, before = s.sent
    const text = describeChange(before, next), at = Date.now()
    const log = (result: 'sent' | 'failed', d: { channel: Channel; via: string }, confirmation: 'confirmed' | 'none', after: AcState, error?: string) => this.history.add({
      at, deviceId: id, deviceName: dev.name, command: text, tempBefore: before.power ? before.temp : null, tempAfter: after.power ? after.temp : null, result, channel: d.channel, via: d.via, confirmation, origin: s.origin, ...(error ? { error } : {}),
    })
    const done = (r: Reading, comm: LiveState['comm'], error: string | null = null) => {
      s.sent = r.state; s.sentConfidence = r.confidence; s.known = true
      const newer = s.want !== next
      s.live = { state: newer ? s.live.state : r.state, confidence: r.confidence, pending: newer, comm, updatedAt: Date.now(), lastCommand: text, error }
      void this.persist(id); this.emit(id)
    }
    let info: { channel: Channel; via: string } = { channel: dev.link.type === 'ir' ? 'Infravermelho' : dev.link.type === 'ha' ? 'Home Assistant' : 'Wi-Fi', via: dev.link.type }
    try {
      const d = await this.driver(id)
      info = d
      const r = await d.apply(next, s.known ? before : null)
      done(r, d.feedback ? 'online' : 'oneway')
      await log('sent', d, r.confidence === 'confirmed' ? 'confirmed' : 'none', r.state)
    } catch (e: any) {
      const why = redact(e?.message ?? String(e))
      if (dev.fallback) {
        try {
          const f = await createDriver(dev.fallback, this.services, dev), r = await f.apply(next, s.known ? before : null)
          await log('failed', info, 'none', before, why)
          done({ state: r.state, confidence: r.confidence }, f.feedback ? 'online' : 'oneway', `Enviado por ${f.via}, porque o canal principal falhou`)
          await log('sent', f, r.confidence === 'confirmed' ? 'confirmed' : 'none', r.state)
          return
        } catch { /* o erro original é o que importa */ }
      }
      const feedback = dev.link.type !== 'ir', newer = s.want !== next
      // Com retorno, não sabemos se o aparelho executou antes de sumir. Sem retorno, nada saiu: vale o estado anterior.
      if (feedback) s.sentConfidence = 'unknown'
      s.live = { state: newer ? s.live.state : before, confidence: s.sentConfidence, pending: newer, comm: feedback ? 'offline' : s.live.comm, updatedAt: s.live.updatedAt, lastCommand: s.live.lastCommand, error: why }
      this.emit(id)
      this.onFailure(dev, text, why)
      await log('failed', info, 'none', before, why)
    }
  }

  /** O usuário informa como o aparelho está de verdade (sem enviar nada). */
  async correct(id: string, patch: Partial<AcState>) {
    const s = this.slots.get(id), dev = this.devices.get(id)
    if (!s || !dev) return
    s.sent = clampState({ ...s.sent, ...patch }, dev.caps); s.sentConfidence = 'estimated'; s.known = true
    s.live = { ...s.live, state: s.sent, confidence: 'estimated', error: null, updatedAt: Date.now() }
    await this.persist(id); this.emit(id)
  }
  isKnown(id: string) { return this.slots.get(id)?.known ?? false }
  static linkLabel(l: Link): string { return { ir: 'Infravermelho', daikin: 'Wi-Fi local', gree: 'Wi-Fi local', ha: 'Home Assistant' }[l.type] }
  static same = sameState
}
