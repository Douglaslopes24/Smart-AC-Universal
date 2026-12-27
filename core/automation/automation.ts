import type { AcState } from '../state/types.ts'
import type { AlarmScheduler } from '../platform/types.ts'
import type { Store } from '../storage/store.ts'

export type Trigger = { type: 'once'; at: number } | { type: 'weekly'; days: number[]; time: string }
export interface Automation {
  id: string
  name: string
  deviceId: string
  enabled: boolean
  trigger: Trigger
  action: Partial<AcState>
  lastRun: number | null
  lastResult: string | null
  /** Timer do controle: some depois de executar. */
  temporary?: boolean
}

/** Próximo disparo depois de `after`, no horário local. Dias: 0 = domingo. */
export function nextRun(t: Trigger, after: number): number | null {
  if (t.type === 'once') return t.at > after ? t.at : null
  const [h, m] = t.time.split(':').map(Number)
  if (!t.days.length || !(h >= 0 && h < 24 && m >= 0 && m < 60)) return null
  for (let i = 0; i <= 7; i++) {
    const d = new Date(after)
    d.setDate(d.getDate() + i)
    d.setHours(h, m, 0, 0)
    if (d.getTime() > after && t.days.includes(d.getDay())) return d.getTime()
  }
  return null
}

type Runner = (deviceId: string, action: Partial<AcState>) => Promise<string>
/** Atraso máximo aceito: um "ligar às 7h" não deve disparar ao meio-dia. */
const GRACE = 15 * 60_000

export class Automations {
  private items = new Map<string, Automation>()
  private store: Store
  private run: Runner
  private alarms?: AlarmScheduler
  private timer: any
  private subs = new Set<() => void>()
  private clock: () => number
  /** null: sem agendador do sistema, só funciona com o aplicativo aberto. */
  exact: boolean | null = null

  constructor(store: Store, run: Runner, alarms?: AlarmScheduler, clock: () => number = Date.now) {
    this.store = store; this.run = run; this.alarms = alarms; this.clock = clock
    alarms?.onAlarm((id) => this.fire(id))
  }
  onChange(cb: () => void) { this.subs.add(cb); return () => void this.subs.delete(cb) }
  private emit() { for (const s of this.subs) s() }
  async load() { for (const a of await this.store.all<Automation>('automations')) this.items.set(a.id, a); await this.reschedule() }
  list() { return [...this.items.values()].map((a) => ({ ...a, next: a.enabled ? nextRun(a.trigger, this.clock()) : null })).sort((a, b) => (a.next ?? Infinity) - (b.next ?? Infinity)) }
  async save(a: Omit<Automation, 'id' | 'lastRun' | 'lastResult'> & { id?: string }) {
    if (a.enabled && nextRun(a.trigger, this.clock()) === null) throw new Error('Escolha um horário futuro ou ao menos um dia da semana')
    const old = a.id ? this.items.get(a.id) : undefined
    const full: Automation = { lastRun: old?.lastRun ?? null, lastResult: old?.lastResult ?? null, ...a, id: a.id ?? Math.random().toString(36).slice(2, 11) }
    this.items.set(full.id, full)
    await this.store.put('automations', full.id, full)
    await this.reschedule(); this.emit()
    return full
  }
  async remove(id: string) { this.items.delete(id); await this.store.remove('automations', id); await this.reschedule(); this.emit() }
  async removeForDevice(deviceId: string) { for (const a of [...this.items.values()]) if (a.deviceId === deviceId) await this.remove(a.id) }

  async fire(id: string): Promise<string> {
    const a = this.items.get(id)
    if (!a || !a.enabled) return 'ignorada'
    const now = this.clock()
    if (a.lastRun && now - a.lastRun < 50_000) return 'já executada' // alarme e tela aberta podem disparar juntos
    a.lastRun = now
    if (a.trigger.type === 'once') {
      a.enabled = false
      if (now - a.trigger.at > GRACE) { a.lastResult = 'Perdida: o aparelho estava desligado no horário'; await this.store.put('automations', id, a); await this.reschedule(); this.emit(); return a.lastResult }
    }
    await this.store.put('automations', id, a)
    try { a.lastResult = await this.run(a.deviceId, a.action) } catch (e: any) { a.lastResult = `Falhou: ${e.message}` }
    if (a.temporary) await this.remove(id); else { await this.store.put('automations', id, a); await this.reschedule(); this.emit() }
    return a.lastResult!
  }

  /** Executa agora, a pedido, sem mexer no agendamento. */
  async test(id: string): Promise<string> {
    const a = this.items.get(id)
    if (!a) return 'não encontrada'
    a.lastResult = await this.run(a.deviceId, a.action).catch((e) => `Falhou: ${e.message}`)
    await this.store.put('automations', id, a); this.emit()
    return a.lastResult!
  }

  private async reschedule() {
    const now = this.clock()
    const list = [...this.items.values()].filter((a) => a.enabled).map((a) => ({ id: a.id, at: nextRun(a.trigger, now) })).filter((x): x is { id: string; at: number } => x.at !== null)
    if (this.alarms) { this.exact = (await this.alarms.sync(list)).exact; return }
    clearTimeout(this.timer)
    const first = list.sort((a, b) => a.at - b.at)[0]
    // setTimeout não passa de 24,8 dias; acorda no máximo a cada hora e recalcula.
    if (first) this.timer = setTimeout(async () => {
      const due = list.filter((x) => x.at <= this.clock() + 500)
      for (const d of due) await this.fire(d.id)
      if (!due.length) await this.reschedule()
    }, Math.min(3_600_000, Math.max(0, first.at - now)))
  }
  stop() { clearTimeout(this.timer) }
}
