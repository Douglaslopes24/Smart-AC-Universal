import { expect, it } from 'vitest'
import layouts from '../data/layouts.json'
import { arrange, supports, validateLayout, type ButtonKey, type RemoteLayout } from '../core/catalog/layout.ts'
import { FEATURES, type Capabilities } from '../core/state/types.ts'
import { app, catalogFile } from './setup.ts'

const all = layouts as unknown as RemoteLayout[]
const keys = (rows: ReturnType<typeof arrange>) => rows.flat().flatMap((c) => (c.key === 'dpad' ? ['temp', 'mode', 'fan', c.center!] : [c.key]))
const lum = (h: string) => { const [r, g, b] = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b }
const contrast = (a: string, b: string) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05) }

it('todo desenho citado pela base existe e é válido', () => {
  const ids = new Set(all.map((l) => validateLayout(l).id))
  expect([...new Set(catalogFile().models.map((m) => m.layout))].filter((l) => !ids.has(l))).toEqual([])
})
it.each(all.map((l) => [l.id, l] as const))('%s: legível', (_id, l) => {
  for (const [bg, ink] of Object.values(l.tones)) expect(contrast(bg, ink)).toBeGreaterThanOrEqual(4.5)
  expect(contrast(l.display.bg, l.display.ink)).toBeGreaterThanOrEqual(7)
  expect(contrast(l.body.color, l.body.ink)).toBeGreaterThanOrEqual(7)
})
it('nenhum modelo mostra botão que não tem, nem esconde o que tem', async () => {
  const { catalog } = await app(), every: ButtonKey[] = ['power', 'temp', 'mode', 'fan', 'swingV', 'swingH', 'timer', ...FEATURES], seen = new Set<string>()
  for (const m of catalog.models) {
    const id = JSON.stringify([m.control, m.layout, m.caps]); if (seen.has(id)) continue; seen.add(id)
    const caps = await catalog.capabilities(m.control, m.caps), got = keys(arrange(all.find((l) => l.id === m.layout)!, caps, { order: [], hidden: [] }))
    const want = every.filter((k) => supports(caps, k))
    // O direcional inclui modo e ventilação; a tela desativa o lado que não existir.
    expect(new Set(got.filter((k) => supports(caps, k as ButtonKey))), m.id).toEqual(new Set(want))
    expect(got.length, m.id).toBe(new Set(got).size)
  }
})
it('ocultar e reordenar respeita o desenho', () => {
  const caps: Capabilities = { modes: ['cool', 'heat'], fans: ['auto', 'low'], temp: { min: 16, max: 30, step: 1 }, swingV: ['off', 'auto'], swingH: [], features: ['turbo', 'eco', 'sleep'] }, l = all[0]
  const a = keys(arrange(l, caps, { order: [], hidden: [] })), b = keys(arrange(l, caps, { order: ['sleep', 'turbo'], hidden: ['eco'] }))
  expect(b).not.toContain('eco'); expect(b.indexOf('sleep')).toBeLessThan(b.indexOf('turbo')); expect(a).toContain('eco'); expect(b).toContain('power')
})
