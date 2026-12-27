/**
 * Confere a base embutida e os pacotes de atualização.
 * node tools/check-catalog.ts                  valida tudo
 * node tools/check-catalog.ts --publish ARQ    valida o pacote ARQ e refaz data/updates/manifest.json
 */
import { createHash } from 'node:crypto'
import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { basename, join } from 'node:path'
import { validateModel } from '../core/catalog/catalog.ts'
import { validateLayout } from '../core/catalog/layout.ts'

const root = new URL('..', import.meta.url).pathname, read = (p: string) => JSON.parse(readFileSync(join(root, p), 'utf8'))
const base = read('data/catalog.json'), layouts = read('data/layouts.json'), problems: string[] = []
const check = (what: string, f: () => unknown) => { try { f() } catch (e: any) { problems.push(`${what}: ${e.message}`) } }
const known = (p: string, more: object = {}) => Object.keys({ ...base.protocols, ...more }).some((k) => k === p || k.startsWith(`${p}:`))
const drawings = new Set(layouts.map((l: any) => l.id))
for (const l of layouts) check(`Desenho ${l.id}`, () => validateLayout(l))
const ids = new Set<string>()
for (const m of base.models) check(m.id, () => {
  if (ids.has(m.id)) throw new Error('id repetido'); ids.add(m.id)
  validateModel(m, known, (id) => existsSync(join(root, 'data/codes', `${id}.json`)))
  if (!drawings.has(m.layout)) throw new Error(`desenho "${m.layout}" não existe`)
})
function pack(file: string) {
  const text = readFileSync(join(root, 'data/updates', file), 'utf8'), p = JSON.parse(text), sets = new Set((p.codesets ?? []).map((s: any) => s.id)), own = new Set((p.layouts ?? []).map((l: any) => l.id))
  if (p.schema !== 1 || !/^\d{4}\.\d{2}\.\d{2}/.test(p.version ?? '') || !Array.isArray(p.models)) throw new Error('cabeçalho inválido')
  for (const l of p.layouts ?? []) validateLayout(l)
  for (const m of p.models) { validateModel(m, (x) => known(x, p.protocols), (id) => sets.has(id) || existsSync(join(root, 'data/codes', `${id}.json`))); if (!drawings.has(m.layout) && !own.has(m.layout)) throw new Error(`${m.id}: desenho "${m.layout}" não existe`) }
  return { version: p.version, sha256: createHash('sha256').update(text).digest('hex'), models: p.models.length }
}
for (const f of readdirSync(join(root, 'data/updates')).filter((x) => x.startsWith('pacote-'))) check(f, () => pack(f))
const i = process.argv.indexOf('--publish')
if (i > 0 && !problems.length) { const f = basename(process.argv[i + 1]), p = pack(f); writeFileSync(join(root, 'data/updates/manifest.json'), JSON.stringify({ schema: 1, version: p.version, url: f, sha256: p.sha256, notes: `${p.models} modelos` }, null, 2) + '\n'); console.log(`Manifesto aponta para ${f}`) }
if (existsSync(join(root, 'data/updates/manifest.json'))) { const m = read('data/updates/manifest.json'); check('manifest.json', () => { const p = pack(basename(m.url)); if (p.sha256 !== m.sha256 || p.version !== m.version) throw new Error('não corresponde ao pacote; rode com --publish') }) }
if (problems.length) { console.error(problems.join('\n')); process.exit(1) }
console.log(`Base ${base.version}: ${base.models.length} modelos, ${Object.keys(base.protocols).length} variantes de protocolo e ${layouts.length} desenhos conferidos`)
