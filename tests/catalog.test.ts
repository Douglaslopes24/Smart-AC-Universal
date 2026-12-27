import { createHash } from 'node:crypto'
import { describe, expect, it } from 'vitest'
import { DEFAULT_STATE } from '../core/state/types.ts'
import { buildSignals } from '../core/devices/drivers.ts'
import { redact, WebVault } from '../core/security/vault.ts'
import { MemoryStore } from '../core/storage/store.ts'
import { clampState } from '../core/state/types.ts'
import { app, catalogFile } from './setup.ts'

const WANTED = ['Samsung', 'LG', 'Midea', 'Gree', 'Daikin', 'Fujitsu', 'Electrolux', 'Philco', 'TCL', 'Hisense', 'Carrier', 'Springer', 'Consul', 'Elgin', 'Comfee', 'Panasonic', 'Hitachi', 'Agratto', 'Haier', 'York', 'Mitsubishi Electric', 'Trane']
describe('base de modelos', () => {
  it('tem todas as marcas pedidas, com fonte e evidência', async () => {
    const { catalog } = await app(), names = catalog.brands().map((b) => b.name)
    expect(WANTED.filter((w) => !names.includes(w))).toEqual([])
    expect(catalog.models.every((m) => m.source && m.evidence && m.layout)).toBe(true)
    expect(new Set(catalog.models.map((m) => m.id)).size).toBe(catalog.models.length)
  })
  it('todo modelo gera sinal de ligar e desligar', async () => {
    const a = await app(), done = new Set<string>(), bad: string[] = []
    for (const m of a.catalog.models) {
      const k = JSON.stringify([m.control, m.caps]); if (done.has(k)) continue; done.add(k)
      try {
        const caps = await a.catalog.capabilities(m.control, m.caps), on = clampState({ ...DEFAULT_STATE, power: true }, caps)
        for (const s of [on, { ...on, power: false }]) if (!(await buildSignals(m.control, a.m.services, { id: 'x', caps }, s, null)).signals[0].pulses.length) bad.push(m.id)
      } catch (e: any) { bad.push(`${m.id}: ${e.message}`) }
    }
    expect(bad).toEqual([])
  })
  it('busca sem acento e por pedaço', async () => { const { catalog } = await app(); expect(catalog.search('akb7375').some((m) => m.brand === 'LG')).toBe(true); expect(catalog.search('zzzz')).toEqual([]) })
  it('candidatos começam pela marca', async () => { const { catalog } = await app(), c = catalog.candidates('LG'); expect(c[0].fromBrand).toBe(true); expect(c.at(-1)!.fromBrand).toBe(false) })
})
describe('atualização da base', () => {
  const model = { id: 'nova/x1', brand: 'Marca Nova', name: 'X1', type: 'unit', control: { kind: 'irremote', protocol: 'COOLIX' }, layout: 'midea', evidence: 'user', source: 'teste' }
  const pack = JSON.stringify({ schema: 1, version: '9999.1', models: [model] }), sha = createHash('sha256').update(pack).digest('hex')
  const net = (s: string, v = '9999.1') => async (u: string) => (u.endsWith('manifest.json') ? JSON.stringify({ schema: 1, version: v, url: 'pack.json', sha256: s }) : pack)
  it('acrescenta modelos sem recompilar', async () => { const { catalog } = await app(), n = catalog.models.length; expect(await catalog.update('https://x.test/manifest.json', net(sha))).toEqual({ version: '9999.1', models: 1 }); expect(catalog.get('nova/x1')?.brand).toBe('Marca Nova'); expect(catalog.models.length).toBe(n + 1) })
  it('recusa arquivo adulterado, HTTP e protocolo desconhecido', async () => {
    const { catalog } = await app()
    await expect(catalog.update('https://x.test/manifest.json', net('00'))).rejects.toThrow('assinatura')
    await expect(catalog.update('http://x.test/manifest.json', net(sha))).rejects.toThrow('HTTPS')
    await expect(catalog.install(pack.replace('COOLIX', 'INVENTADO'))).rejects.toThrow('INVENTADO')
    expect(catalog.version).toBe(catalogFile().version)
  })
  it('sem novidade, não baixa', async () => { const { catalog } = await app(); expect(await catalog.update('https://x.test/manifest.json', net(sha, '0'))).toBeNull() })
})
describe('segredos', () => {
  it('o cofre não grava texto puro', async () => {
    const s = new MemoryStore(); Object.defineProperty(s, 'persistent', { value: true })
    const v = new WebVault(s); await v.set('ha:token', 'segredo-123')
    expect(JSON.stringify(await s.all('keys'))).not.toContain('segredo'); expect(await v.get('ha:token')).toBe('segredo-123')
    await v.remove('ha:token'); expect(await v.get('ha:token')).toBeNull()
  })
  it('mensagens de erro não vazam credenciais', () => { expect(redact('GET /cm?user=a&password=abc123&x falhou')).not.toContain('abc123'); expect(redact('token: eyJabc.def.ghi')).not.toContain('eyJabc') })
})
