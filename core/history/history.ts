import type { Store } from '../storage/store.ts'
export type Channel = 'Infravermelho' | 'Wi-Fi' | 'Bluetooth' | 'Home Assistant'
export interface HistoryEntry {
  id: string
  at: number
  deviceId: string
  deviceName: string
  command: string
  tempBefore: number | null
  tempAfter: number | null
  result: 'sent' | 'failed'
  channel: Channel
  via: string
  /** confirmed: houve leitura de volta. none: enviado sem canal de retorno. */
  confirmation: 'confirmed' | 'none'
  origin: 'user' | 'automation'
  error?: string
}
const LIMIT = 1000
export class History {
  private store: Store
  private n = 0
  private subs = new Set<() => void>()
  constructor(store: Store) { this.store = store }
  onChange(cb: () => void) { this.subs.add(cb); return () => void this.subs.delete(cb) }
  async add(e: Omit<HistoryEntry, 'id'>) {
    const id = `${String(e.at).padStart(15, '0')}-${(this.n++).toString(36)}${Math.random().toString(36).slice(2, 6)}`
    await this.store.put('history', id, { id, ...e })
    if (this.n % 50 === 0) await this.trim()
    for (const s of this.subs) s()
  }
  async list(filter: { deviceId?: string } = {}): Promise<HistoryEntry[]> {
    return (await this.store.all<HistoryEntry>('history')).filter((e) => !filter.deviceId || e.deviceId === filter.deviceId).sort((a, b) => (a.id < b.id ? 1 : -1))
  }
  private async trim() { for (const e of (await this.list()).slice(LIMIT)) await this.store.remove('history', e.id) }
  async clear() { await this.store.clear('history'); for (const s of this.subs) s() }
  static csv(list: HistoryEntry[]): string {
    // Valores que começam com = + - @ virariam fórmula na planilha.
    const q = (v: unknown) => { let s = String(v ?? ''); if (/^[=+\-@]/.test(s) && Number.isNaN(Number(s))) s = `'${s}`; return `"${s.replace(/"/g, '""')}"` }
    return ['Data e hora;Aparelho;Comando;Temperatura anterior;Temperatura nova;Resultado;Comunicação;Via;Confirmação;Origem;Erro',
      ...list.map((e) => [new Date(e.at).toLocaleString('pt-BR'), e.deviceName, e.command, e.tempBefore, e.tempAfter, e.result === 'sent' ? 'Enviado' : 'Falhou', e.channel, e.via,
        e.confirmation === 'confirmed' ? 'Confirmado' : 'Sem confirmação', e.origin === 'user' ? 'Usuário' : 'Automação', e.error].map(q).join(';'))].join('\n')
  }
}
