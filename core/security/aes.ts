/** AES-128 mínimo (ECB por bloco e CBC sem preenchimento), exigido pelos protocolos locais Broadlink e Gree. */
const S = new Uint8Array(256), INV = new Uint8Array(256)
{
  let p = 1, q = 1
  do {
    p = (p ^ (p << 1) ^ (p & 0x80 ? 0x11b : 0)) & 0xff
    q ^= q << 1; q ^= q << 2; q ^= q << 4; q &= 0xff
    if (q & 0x80) q ^= 0x09
    const r = (n: number) => ((q << n) | (q >> (8 - n))) & 0xff
    S[p] = (q ^ r(1) ^ r(2) ^ r(3) ^ r(4) ^ 0x63) & 0xff
  } while (p !== 1)
  S[0] = 0x63
  for (let i = 0; i < 256; i++) INV[S[i]] = i
}
const mul = (a: number, b: number) => {
  let r = 0
  for (; b; b >>= 1) { if (b & 1) r ^= a; a = ((a << 1) ^ (a & 0x80 ? 0x11b : 0)) & 0xff }
  return r
}
const TABLE = [2, 3, 9, 11, 13, 14].reduce((t, k) => ({ ...t, [k]: Uint8Array.from({ length: 256 }, (_, i) => mul(i, k)) }), {} as Record<number, Uint8Array>)

export class Aes128 {
  private w = new Uint8Array(176)
  constructor(key: Uint8Array) {
    if (key.length !== 16) throw new Error('A chave AES precisa ter 16 bytes')
    const w = this.w
    w.set(key)
    let rc = 1
    for (let i = 16; i < 176; i += 4) {
      let t = [w[i - 4], w[i - 3], w[i - 2], w[i - 1]]
      if (i % 16 === 0) { t = [S[t[1]] ^ rc, S[t[2]], S[t[3]], S[t[0]]]; rc = mul(rc, 2) }
      for (let j = 0; j < 4; j++) w[i + j] = w[i - 16 + j] ^ t[j]
    }
  }

  encryptBlock(b: Uint8Array): Uint8Array {
    const w = this.w, m2 = TABLE[2], m3 = TABLE[3]
    let s = b.map((x, i) => x ^ w[i])
    for (let r = 1; r <= 10; r++) {
      const t = new Uint8Array(16)
      for (let i = 0; i < 16; i++) t[i] = S[s[(i + 4 * (i % 4)) % 16]]
      if (r < 10) for (let c = 0; c < 16; c += 4) {
        const [a, b1, c1, d] = [t[c], t[c + 1], t[c + 2], t[c + 3]]
        t[c] = m2[a] ^ m3[b1] ^ c1 ^ d; t[c + 1] = a ^ m2[b1] ^ m3[c1] ^ d
        t[c + 2] = a ^ b1 ^ m2[c1] ^ m3[d]; t[c + 3] = m3[a] ^ b1 ^ c1 ^ m2[d]
      }
      s = t.map((x, i) => x ^ w[r * 16 + i])
    }
    return s
  }

  decryptBlock(b: Uint8Array): Uint8Array {
    const w = this.w, m9 = TABLE[9], mb = TABLE[11], md = TABLE[13], me = TABLE[14]
    let s = b.map((x, i) => x ^ w[160 + i])
    for (let r = 9; r >= 0; r--) {
      const t = new Uint8Array(16)
      for (let i = 0; i < 16; i++) t[(i + 4 * (i % 4)) % 16] = INV[s[i]]
      s = t.map((x, i) => x ^ w[r * 16 + i])
      if (r) for (let c = 0; c < 16; c += 4) {
        const [a, b1, c1, d] = [s[c], s[c + 1], s[c + 2], s[c + 3]]
        s[c] = me[a] ^ mb[b1] ^ md[c1] ^ m9[d]; s[c + 1] = m9[a] ^ me[b1] ^ mb[c1] ^ md[d]
        s[c + 2] = md[a] ^ m9[b1] ^ me[c1] ^ mb[d]; s[c + 3] = mb[a] ^ md[b1] ^ m9[c1] ^ me[d]
      }
    }
    return s
  }

  private blocks(d: Uint8Array, f: (b: Uint8Array, i: number) => Uint8Array) {
    if (d.length % 16) throw new Error('Tamanho inválido para AES')
    const out = new Uint8Array(d.length)
    for (let i = 0; i < d.length; i += 16) out.set(f(d.slice(i, i + 16), i), i)
    return out
  }
  encryptEcb(d: Uint8Array) { return this.blocks(d, (b) => this.encryptBlock(b)) }
  decryptEcb(d: Uint8Array) { return this.blocks(d, (b) => this.decryptBlock(b)) }
  encryptCbc(d: Uint8Array, iv: Uint8Array) {
    let last = iv
    return this.blocks(d, (b) => (last = this.encryptBlock(b.map((x, i) => x ^ last[i]))))
  }
  decryptCbc(d: Uint8Array, iv: Uint8Array) {
    return this.blocks(d, (b, at) => { const p = at ? d.subarray(at - 16, at) : iv; return this.decryptBlock(b).map((x, i) => x ^ p[i]) })
  }
}
export const hexBytes = (h: string) => Uint8Array.from(h.replace(/[^0-9a-f]/gi, '').match(/../g) ?? [], (x) => parseInt(x, 16))
export const toHex = (b: Uint8Array) => Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('')
