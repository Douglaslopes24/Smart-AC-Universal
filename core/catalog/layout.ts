import { FEATURES, type Capabilities, type Feature } from '../state/types.ts'

/** Desenho de controle remoto descrito por dados. Novos desenhos chegam pela atualização da base. */
export interface RemoteLayout {
  id: string; name: string; note: string
  body: { color: string; edge: string; ink: string; radius: [number, number, number, number]; finish: 'gloss' | 'matte' | 'metal' }
  display: { bg: string; ink: string; radius: number; style: 'wide' | 'stack' }
  mark: 'top' | 'bottom'
  tones: Record<'accent' | 'base' | 'dark' | 'soft', [string, string]>
  labels: Record<string, string>
  rows: string[]
}
export type ButtonKey = 'power' | 'mode' | 'temp' | 'fan' | 'swingV' | 'swingH' | 'timer' | 'dpad' | Feature
export type Shape = 'round' | 'pill' | 'rect' | 'flat' | 'big' | 'wide' | 'rocker' | 'rockerh' | 'dpad'
export interface Cell { key: ButtonKey; shape: Shape; tone: 'accent' | 'base' | 'dark' | 'soft'; weight: number; center?: ButtonKey }

const FIXED = ['power', 'temp', 'timer', 'dpad']
/** O aparelho tem esta função? É o que decide se o botão existe. */
export function supports(c: Capabilities, k: ButtonKey): boolean {
  if (FIXED.includes(k)) return true
  if (k === 'mode') return c.modes.length > 1
  if (k === 'fan') return c.fans.length > 1
  if (k === 'swingV') return c.swingV.length > 1
  if (k === 'swingH') return c.swingH.length > 1
  return c.features.includes(k as Feature)
}
export function parseCell(s: string): Cell {
  const m = s.match(/^(\w+)(?:\((\w+)\))?(?::(\w+))?(?:\/(\w+))?(?:\*(\d))?$/)
  if (!m) throw new Error(`Botão inválido no desenho: ${s}`)
  return { key: m[1] as ButtonKey, center: m[2] as ButtonKey | undefined, shape: (m[3] ?? 'flat') as Shape, tone: (m[4] ?? 'soft') as Cell['tone'], weight: +(m[5] ?? 1) }
}
/** Teclas secundárias, que o usuário pode ocultar e reordenar. */
export const isSecondary = (k: ButtonKey) => !['power', 'mode', 'temp', 'fan', 'dpad'].includes(k)

/**
 * Monta o teclado de um aparelho: tira o que o modelo não tem, acrescenta o que faltou
 * no desenho e aplica a ordem e as ocultações do usuário.
 */
export function arrange(l: RemoteLayout, c: Capabilities, look: { order: string[]; hidden: string[] }): Cell[][] {
  const parsed = l.rows.map((r) => r.split(' ').map(parseCell))
  const has = new Set(parsed.flat().flatMap((x) => (x.key === 'dpad' ? ['dpad', 'temp', 'mode', 'fan', x.center!] : [x.key])))
  const ok = (k: ButtonKey) => supports(c, k) && !(isSecondary(k) && look.hidden.includes(k))
  let rows = parsed.map((r) => r.filter((x) => ok(x.key))).filter((r) => r.length)
  const extra = (['power', 'temp', 'mode', 'fan', 'swingV', 'swingH', ...FEATURES, 'timer'] as ButtonKey[]).filter((k) => !has.has(k) && ok(k))
  for (let i = 0; i < extra.length; i += 4) rows.push(extra.slice(i, i + 4).map((key) => ({ key, shape: 'flat', tone: 'soft', weight: 1 })))
  if (look.order.length) {
    // A ordem escolhida redistribui as funções nas posições secundárias, sem mexer no desenho.
    const slots = rows.flat().filter((x) => isSecondary(x.key)), now = slots.map((x) => x.key)
    const sorted = [...look.order.filter((k) => now.includes(k as ButtonKey)), ...now.filter((k) => !look.order.includes(k))] as ButtonKey[]
    let i = 0
    rows = rows.map((r) => r.map((x) => (isSecondary(x.key) ? { ...x, key: sorted[i++] } : x)))
  }
  // Fileiras de teclas pequenas com sobra de espaço se juntam.
  const out: Cell[][] = []
  for (const r of rows) {
    const last = out[out.length - 1], flat = (x: Cell[]) => x.every((y) => y.shape === 'flat')
    if (last && flat(last) && flat(r) && last.length + r.length <= 5) last.push(...r); else out.push([...r])
  }
  return out
}
export function validateLayout(l: any): RemoteLayout {
  if (!l || typeof l.id !== 'string' || !Array.isArray(l.rows) || !l.body || !l.display || !l.tones) throw new Error('Desenho de controle inválido')
  const color = /^#[0-9a-f]{6}$/i
  for (const c of [l.body.color, l.body.edge, l.body.ink, l.display.bg, l.display.ink, ...Object.values(l.tones).flat()]) if (!color.test(c as string)) throw new Error(`Cor inválida no desenho ${l.id}`)
  for (const r of l.rows) for (const c of String(r).split(' ')) parseCell(c)
  return l
}
