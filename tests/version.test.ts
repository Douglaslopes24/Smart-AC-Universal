import { expect, test } from 'vitest'
import { isNewer } from '../core/util/version.ts'

test('compara versões por número, e não por texto', () => {
  for (const [a, b, r] of [['v1.1.0', '1.0.0', true], ['1.10.0', '1.9.3', true], ['1.1.0', '1.1.0', false], ['1.0.9', '1.1.0', false], ['v2.0.0', '1.99.99', true]] as const) expect(isNewer(a, b), `${a} > ${b}`).toBe(r)
})
test('resposta estranha nunca vira aviso de versão nova', () => { for (const t of ['', 'latest', 'v2', '2.0.0-beta', 'undefined']) expect(isNewer(t, '1.0.0'), t).toBe(false) })
