/** Leitura e escrita de pacotes mDNS (RFC 6762), só o necessário para descobrir serviços. */
export interface DnsRecord { name: string; type: number; data: any }
export const TYPE = { A: 1, PTR: 12, TXT: 16, SRV: 33 }

export function mdnsQuery(services: string[]): Uint8Array {
  const out: number[] = [0, 0, 0, 0, 0, services.length, 0, 0, 0, 0, 0, 0]
  for (const s of services) {
    for (const l of s.replace(/\.$/, '').split('.')) out.push(l.length, ...new TextEncoder().encode(l))
    out.push(0, 0, TYPE.PTR, 0x80, 1) // bit QU: pede resposta direta para esta porta
  }
  return Uint8Array.from(out)
}

export function parseMdns(b: Uint8Array): DnsRecord[] {
  const v = new DataView(b.buffer, b.byteOffset, b.length), dec = new TextDecoder()
  const name = (at: number, depth = 0): [string, number] => {
    const parts: string[] = []
    for (let end = -1; ; ) {
      if (at >= b.length || depth > 20) throw new Error('nome DNS inválido')
      const n = b[at]
      if (n === 0) return [parts.join('.'), end < 0 ? at + 1 : end]
      if ((n & 0xc0) === 0xc0) {
        const [rest] = name(((n & 0x3f) << 8) | b[at + 1], depth + 1)
        return [[...parts, rest].join('.'), at + 2]
      }
      parts.push(dec.decode(b.subarray(at + 1, at + 1 + n)))
      at += n + 1
    }
  }
  const out: DnsRecord[] = []
  try {
    let at = 12
    for (let i = v.getUint16(4); i > 0; i--) at = name(at)[1] + 4
    for (let i = v.getUint16(6) + v.getUint16(8) + v.getUint16(10); i > 0; i--) {
      const [n, p] = name(at), type = v.getUint16(p), len = v.getUint16(p + 8), d = p + 10
      if (d + len > b.length) break
      at = d + len
      if (type === TYPE.A && len === 4) out.push({ name: n, type, data: b.subarray(d, d + 4).join('.') })
      else if (type === TYPE.PTR) out.push({ name: n, type, data: name(d)[0] })
      else if (type === TYPE.SRV) out.push({ name: n, type, data: { port: v.getUint16(d + 4), target: name(d + 6)[0] } })
      else if (type === TYPE.TXT) {
        const txt: Record<string, string> = {}
        for (let q = d; q < d + len; q += b[q] + 1) { const [k, ...r] = dec.decode(b.subarray(q + 1, q + 1 + b[q])).split('='); if (k) txt[k.toLowerCase()] = r.join('=') }
        out.push({ name: n, type, data: txt })
      }
    }
  } catch { /* pacote truncado: devolve o que deu para ler */ }
  return out
}

/** Usado pela casa virtual e pelos testes. */
export function encodeMdnsAnswer(service: string, instance: string, host: string, ip: string, port: number, txt: Record<string, string>): Uint8Array {
  const nm = (s: string) => [...s.split('.').flatMap((l) => { const e = [...new TextEncoder().encode(l)]; return [e.length, ...e] }), 0]
  // O nome da instância pode ter pontos e espaços; é um rótulo só.
  const inst = (() => { const e = [...new TextEncoder().encode(instance)]; return [e.length, ...e, ...nm(service)] })()
  const rec = (n: number[], type: number, d: number[]) => [...n, 0, type, 0, 1, 0, 0, 0, 120, d.length >> 8, d.length & 255, ...d]
  const t = Object.entries(txt).flatMap(([k, v]) => { const e = [...new TextEncoder().encode(`${k}=${v}`)]; return [e.length, ...e] })
  return Uint8Array.from([0, 0, 0x84, 0, 0, 0, 0, 4, 0, 0, 0, 0, ...rec(nm(service), TYPE.PTR, inst), ...rec(inst, TYPE.SRV, [0, 0, 0, 0, port >> 8, port & 255, ...nm(host)]),
    ...rec(inst, TYPE.TXT, t.length ? t : [0]), ...rec(nm(host), TYPE.A, ip.split('.').map(Number))])
}
