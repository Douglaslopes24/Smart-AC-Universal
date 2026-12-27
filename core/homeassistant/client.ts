import { CommError, type SocketLike } from '../platform/types.ts'

export interface HaEntity {
  entity_id: string
  state: string
  attributes: Record<string, any>
  last_updated?: string
}
export interface HaClimate { entity: HaEntity; name: string; area: string | null; manufacturer: string | null; model: string | null }
export type HaStatus = 'offline' | 'connecting' | 'online' | 'auth_failed'

/** http://casa.local:8123/ → ws://casa.local:8123/api/websocket */
export function haSocketUrl(input: string): string {
  let s = input.trim()
  if (!/^\w+:\/\//.test(s)) s = 'http://' + s
  const u = new URL(s)
  if (!['http:', 'https:', 'ws:', 'wss:'].includes(u.protocol)) throw new Error('Use um endereço que comece com http ou https')
  const secure = u.protocol === 'https:' || u.protocol === 'wss:'
  return `${secure ? 'wss' : 'ws'}://${u.host}${u.pathname.replace(/\/(api\/websocket)?\/*$/, '')}/api/websocket`
}

export class HomeAssistantClient {
  status: HaStatus = 'offline'
  error: string | null = null
  version = ''
  fahrenheit = false
  readonly entities = new Map<string, HaEntity>()
  private url: string
  private token: () => Promise<string | null>
  private open: (url: string) => SocketLike
  private ws: SocketLike | null = null
  private seq = 1
  private waiting = new Map<number, { ok: (v: any) => void; fail: (e: Error) => void; timer: any }>()
  private listeners = new Set<(e: HaEntity) => void>()
  private statusListeners = new Set<(s: HaStatus) => void>()
  private attempts = 0
  private timer: any
  private beat: any
  private stopped = true
  private meta: { area: Map<string, string>; device: Map<string, any>; entity: Map<string, any> } | null = null

  constructor(url: string, token: () => Promise<string | null>, open: (url: string) => SocketLike) {
    this.url = haSocketUrl(url); this.token = token; this.open = open
  }

  onEntity(cb: (e: HaEntity) => void) { this.listeners.add(cb); return () => void this.listeners.delete(cb) }
  onStatus(cb: (s: HaStatus) => void) { this.statusListeners.add(cb); return () => void this.statusListeners.delete(cb) }
  private set(s: HaStatus, error: string | null = null) { this.status = s; this.error = error; for (const l of this.statusListeners) l(s) }

  start() { if (this.stopped) { this.stopped = false; this.attempts = 0; this.connect() } }
  stop() {
    this.stopped = true
    clearTimeout(this.timer); clearInterval(this.beat)
    this.ws?.close(); this.ws = null
    this.failAll(); this.set('offline')
  }
  /** Conecta e espera o resultado: usado no teste da tela de configuração. */
  async ready(timeoutMs = 10000): Promise<void> {
    this.start()
    if (this.status === 'online') return
    await new Promise<void>((ok, fail) => {
      const t = setTimeout(() => done(new CommError('timeout', 'O Home Assistant não respondeu neste endereço')), timeoutMs)
      const done = (e?: Error) => { clearTimeout(t); off(); if (e) fail(e); else ok() }
      const off = this.onStatus((s) => {
        if (s === 'online') done()
        if (s === 'auth_failed') done(new CommError('auth', 'O Home Assistant recusou o token'))
      })
    })
  }

  private failAll() {
    for (const w of this.waiting.values()) { clearTimeout(w.timer); w.fail(new CommError('offline', 'Conexão com o Home Assistant perdida')) }
    this.waiting.clear()
  }

  private connect() {
    this.set('connecting', this.error)
    let ws: SocketLike
    try { ws = this.open(this.url) } catch (e: any) { this.retry(e.message); return }
    this.ws = ws
    let refused = false
    ws.onmessage = (ev) => {
      let list: any
      try { list = JSON.parse(ev.data) } catch { return }
      for (const m of Array.isArray(list) ? list : [list]) {
        if (m.type === 'auth_required') this.token().then((t) => ws.send(JSON.stringify({ type: 'auth', access_token: t ?? '' })))
        else if (m.type === 'auth_ok') { this.version = m.ha_version ?? ''; this.sync().catch((e) => { this.error = e.message; ws.close() }) }
        else if (m.type === 'auth_invalid') { refused = true; this.stopped = true; this.set('auth_failed', 'Token recusado'); ws.close() }
        else this.handle(m)
      }
    }
    ws.onerror = () => {}
    ws.onclose = () => {
      if (this.ws !== ws) return
      this.ws = null
      clearInterval(this.beat)
      this.failAll()
      if (!refused && !this.stopped) this.retry('Sem conexão')
    }
  }
  private retry(reason: string) {
    this.set('offline', reason)
    const wait = Math.min(60000, 1000 * 2 ** this.attempts++) * (0.8 + Math.random() * 0.4)
    clearTimeout(this.timer)
    this.timer = setTimeout(() => { if (!this.stopped) this.connect() }, wait)
  }

  private handle(m: any) {
    if (m.type === 'result' || m.type === 'pong') {
      const w = this.waiting.get(m.id)
      if (!w) return
      this.waiting.delete(m.id); clearTimeout(w.timer)
      if (m.type === 'pong' || m.success) w.ok(m.result)
      else w.fail(new CommError('refused', m.error?.message ?? 'O Home Assistant recusou o pedido'))
    } else if (m.type === 'event' && m.event?.event_type === 'state_changed') {
      const { entity_id, new_state } = m.event.data
      if (!new_state) { this.entities.delete(entity_id); return }
      if (!/^(climate|sensor)\./.test(entity_id)) return
      this.entities.set(entity_id, new_state)
      for (const l of this.listeners) l(new_state)
    }
  }

  call<T = any>(msg: Record<string, unknown>, timeoutMs = 10000): Promise<T> {
    const ws = this.ws
    if (!ws) return Promise.reject(new CommError('offline', 'Home Assistant desconectado'))
    const id = this.seq++
    return new Promise<T>((ok, fail) => {
      const timer = setTimeout(() => { this.waiting.delete(id); fail(new CommError('timeout', 'O Home Assistant demorou demais')) }, timeoutMs)
      this.waiting.set(id, { ok, fail, timer })
      ws.send(JSON.stringify({ id, ...msg }))
    })
  }

  private async sync() {
    // Assina antes de listar, para não perder mudanças no meio.
    await this.call({ type: 'subscribe_events', event_type: 'state_changed' })
    const [cfg, states] = await Promise.all([this.call({ type: 'get_config' }), this.call<HaEntity[]>({ type: 'get_states' })])
    this.fahrenheit = cfg?.unit_system?.temperature === '°F'
    this.entities.clear()
    for (const s of states) if (/^(climate|sensor)\./.test(s.entity_id)) this.entities.set(s.entity_id, s)
    this.attempts = 0
    this.set('online')
    for (const e of this.entities.values()) for (const l of this.listeners) l(e)
    clearInterval(this.beat)
    this.beat = setInterval(() => this.call({ type: 'ping' }, 8000).catch(() => this.ws?.close()), 30000)
  }

  async climates(): Promise<HaClimate[]> {
    if (!this.meta) {
      const list = (t: string) => this.call<any[]>({ type: `config/${t}_registry/list` }).catch(() => [])
      const [a, d, e] = await Promise.all([list('area'), list('device'), list('entity')])
      this.meta = { area: new Map(a.map((x) => [x.area_id, x.name])), device: new Map(d.map((x) => [x.id, x])), entity: new Map(e.map((x) => [x.entity_id, x])) }
    }
    const m = this.meta
    return [...this.entities.values()].filter((x) => x.entity_id.startsWith('climate.')).map((entity) => {
      const reg = m.entity.get(entity.entity_id), dev = reg && m.device.get(reg.device_id)
      return {
        entity, name: entity.attributes.friendly_name ?? entity.entity_id, area: m.area.get(reg?.area_id ?? dev?.area_id) ?? null,
        manufacturer: dev?.manufacturer ?? null, model: dev?.model ?? null,
      }
    })
  }

  service(domain: string, service: string, entity_id: string, data: Record<string, unknown> = {}) {
    return this.call({ type: 'call_service', domain, service, service_data: data, target: { entity_id } })
  }
}
