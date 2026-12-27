import type { Capabilities } from '../state/types.ts'
import { FANS, FEATURES, MODES, SWING_H, SWING_V } from '../state/types.ts'
import type { CodeSet } from '../ir/codeset.ts'
import type { Store } from '../storage/store.ts'
import { toHex } from '../security/aes.ts'
import { validateLayout } from './layout.ts'
import type { AcModel, CatalogFile, IrControl } from './types.ts'

export interface CatalogPack { schema: 1; version: string; models: AcModel[]; protocols?: Record<string, Capabilities>; codesets?: CodeSet[]; layouts?: unknown[] }
export interface CatalogManifest { schema: 1; version: string; url: string; sha256: string; notes?: string }
type Fetcher = (url: string) => Promise<string>

/** Confere um modelo vindo de fora. Lança erro com o motivo em português. */
export function validateModel(m: any, knownProtocol: (p: string) => boolean, knownSet: (id: string) => boolean): AcModel {
  const fail = (why: string): never => { throw new Error(`Modelo ${m?.id ?? '?'}: ${why}`) }
  if (!m || typeof m !== 'object') fail('formato inválido')
  for (const k of ['id', 'brand', 'name', 'layout', 'source']) if (typeof m[k] !== 'string' || !m[k] || m[k].length > 200) fail(`campo "${k}" ausente`)
  if (!['remote', 'unit'].includes(m.type)) fail('tipo deve ser "remote" ou "unit"')
  if (!['documented', 'captured', 'codes', 'user'].includes(m.evidence)) fail('evidência inválida')
  if (m.control?.kind === 'irremote') { if (!knownProtocol(m.control.protocol)) fail(`protocolo ${m.control.protocol} não existe neste aplicativo`) }
  else if (m.control?.kind === 'codeset') { if (!knownSet(m.control.id)) fail(`conjunto ${m.control.id} não encontrado`) }
  else fail('forma de controle inválida')
  if (m.caps) validateCaps(m.caps, fail)
  return m
}
export function validateCaps(c: any, fail: (why: string) => never = (w) => { throw new Error(w) }): Capabilities {
  const lists = { modes: MODES, fans: FANS, swingV: SWING_V, swingH: SWING_H, features: FEATURES } as Record<string, readonly string[]>
  for (const [k, ok] of Object.entries(lists)) if (!Array.isArray(c?.[k]) || c[k].some((x: string) => !ok.includes(x))) fail(`função desconhecida em "${k}"`)
  const t = c.temp
  if (!t || !(t.min < t.max) || t.min < 5 || t.max > 40 || ![0.5, 1].includes(t.step)) fail('faixa de temperatura inválida')
  return c
}

const key = (c: IrControl) => (c.kind === 'irremote' ? `${c.protocol}${c.model ? `:${c.model}` : ''}` : c.kind === 'codeset' ? c.id : 'learned')
const plain = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '')

export class Catalog {
  version: string
  models: AcModel[] = []
  layouts: unknown[] = []
  private base: CatalogFile
  private protocols: Record<string, Capabilities>
  private sets = new Map<string, CodeSet>()
  private store: Store
  private loadSet: (id: string) => Promise<CodeSet>

  constructor(base: CatalogFile, store: Store, loadSet: (id: string) => Promise<CodeSet>) {
    this.base = base; this.store = store; this.loadSet = loadSet
    this.version = base.version; this.protocols = { ...base.protocols }; this.models = base.models
  }

  /** Junta base embutida, atualização baixada e modelos do usuário. */
  async load() {
    const pack = await this.store.get<CatalogPack>('catalog', 'update')
    const mine = (await this.store.get<AcModel[]>('catalog', 'user')) ?? []
    const map = new Map(this.base.models.map((m) => [m.id, m]))
    if (pack && pack.version > this.base.version) {
      this.version = pack.version
      Object.assign(this.protocols, pack.protocols)
      for (const s of pack.codesets ?? []) this.sets.set(s.id, s)
      for (const m of pack.models) map.set(m.id, m)
      this.layouts = pack.layouts ?? []
    }
    for (const m of mine) map.set(m.id, m)
    this.models = [...map.values()]
  }

  brands(): { name: string; count: number }[] {
    const n = new Map<string, number>()
    for (const m of this.models) n.set(m.brand, (n.get(m.brand) ?? 0) + 1)
    return [...n].map(([name, count]) => ({ name, count })).sort((a, b) => a.name.localeCompare(b.name, 'pt-BR'))
  }
  search(q: string, brand?: string): AcModel[] {
    const w = q.trim().split(/\s+/).map(plain).filter(Boolean)
    return this.models.filter((m) => (!brand || m.brand === brand) && w.every((x) => plain(`${m.brand} ${m.name}`).includes(x)))
  }
  get(id: string) { return this.models.find((m) => m.id === id) }
  hasProtocol(p: string) { return Object.keys(this.protocols).some((k) => k === p || k.startsWith(p + ':')) }
  hasCodeset(id: string) { return this.sets.has(id) || this.base.models.some((m) => m.control.kind === 'codeset' && m.control.id === id) }

  async codeset(id: string): Promise<CodeSet> {
    const s = this.sets.get(id) ?? (await this.store.get<CodeSet>('codesets', id)) ?? (await this.loadSet(id))
    this.sets.set(id, s)
    return s
  }
  async capabilities(control: IrControl, own?: Capabilities): Promise<Capabilities> {
    if (own) return own
    if (control.kind === 'codeset') return (await this.codeset(control.id)).caps
    if (control.kind === 'irremote') {
      const c = this.protocols[key(control)] ?? this.protocols[control.protocol] ?? Object.entries(this.protocols).find(([k]) => k.startsWith(control.protocol + ':'))?.[1]
      if (c) return c
    }
    throw new Error('Funções deste controle são desconhecidas')
  }

  /**
   * Ordem de tentativa quando a pessoa não sabe o modelo: primeiro o que as fontes citam para a marca
   * (o mais comum antes), depois os protocolos usados por muitos fabricantes.
   */
  candidates(brand: string): { control: IrControl; label: string; fromBrand: boolean; layout: string }[] {
    const seen = new Map<string, { control: IrControl; label: string; n: number; layout: string }>()
    for (const m of this.models) if (m.brand === brand && m.control.kind !== 'learned') {
      const k = key(m.control), o = seen.get(k)
      if (o) o.n++; else seen.set(k, { control: m.control, label: m.name, n: 1, layout: m.layout })
    }
    const mine = [...seen.values()].sort((a, b) => b.n - a.n).map(({ n: _n, ...x }) => ({ ...x, fromBrand: true })), layout = mine[0]?.layout ?? 'universal'
    const common: [string, number?][] = [['COOLIX'], ['MIDEA'], ['GREE', 1], ['ELECTRA_AC'], ['TCL112AC', 1], ['KELON168'], ['WHIRLPOOL_AC', 1], ['GOODWEATHER'], ['HAIER_AC_YRW02'], ['NEOCLIMA'], ['TECO'], ['AIRTON'], ['KELVINATOR'], ['MITSUBISHI112'], ['HAIER_AC176', 1], ['BOSCH144'], ['YORK']]
    return [...mine, ...common.filter(([p, m]) => !seen.has(m ? `${p}:${m}` : p) && this.hasProtocol(p))
      .map(([protocol, model]) => ({ control: { kind: 'irremote' as const, protocol, ...(model ? { model } : {}) }, label: protocol, fromBrand: false, layout }))]
  }

  async addUserModel(m: AcModel) {
    const list = ((await this.store.get<AcModel[]>('catalog', 'user')) ?? []).filter((x) => x.id !== m.id)
    list.push(validateModel(m, (p) => this.hasProtocol(p), (id) => this.hasCodeset(id)))
    await this.store.put('catalog', 'user', list)
    await this.load()
  }

  // ---------- Atualização ----------
  async install(text: string): Promise<{ version: string; models: number }> {
    const p = JSON.parse(text) as CatalogPack
    if (p.schema !== 1 || !Array.isArray(p.models) || typeof p.version !== 'string') throw new Error('Este arquivo não é uma base de modelos válida')
    const sets = new Set((p.codesets ?? []).map((s) => s.id))
    for (const s of p.codesets ?? []) { validateCaps(s.caps); if (typeof s.off !== 'string' || !Array.isArray(s.pairs)) throw new Error(`Conjunto ${s.id} incompleto`) }
    for (const c of Object.values(p.protocols ?? {})) validateCaps(c)
    for (const m of p.models) validateModel(m, (x) => this.hasProtocol(x) || !!p.protocols?.[x], (id) => sets.has(id) || this.hasCodeset(id))
    for (const l of p.layouts ?? []) validateLayout(l)
    if (p.version <= this.version) throw new Error(`A base instalada (${this.version}) já é igual ou mais nova`)
    await this.store.put('catalog', 'update', p)
    await this.load()
    return { version: p.version, models: p.models.length }
  }
  /** Baixa o manifesto e, se houver versão nova, o pacote. Exige HTTPS e confere o SHA-256. */
  async update(manifestUrl: string, get: Fetcher): Promise<{ version: string; models: number } | null> {
    const secure = (u: string) => { if (new URL(u).protocol !== 'https:') throw new Error('A atualização exige HTTPS') }
    secure(manifestUrl)
    const m = JSON.parse(await get(manifestUrl)) as CatalogManifest
    if (m.schema !== 1 || !m.version || !m.sha256) throw new Error('Manifesto de atualização inválido')
    if (m.version <= this.version) return null
    const url = new URL(m.url, manifestUrl).href
    secure(url)
    const text = await get(url), hash = toHex(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))))
    if (hash !== m.sha256.toLowerCase()) throw new Error('A atualização foi recusada: o arquivo não confere com a assinatura')
    return this.install(text)
  }
}
