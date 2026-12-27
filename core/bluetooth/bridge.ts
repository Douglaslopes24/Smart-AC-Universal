import { CommError } from '../platform/types.ts'

/**
 * Protocolo Bluetooth da ponte ESP32. Uma mensagem JSON é dividida em blocos:
 * [0x01 início | 0x00 meio | 0x02 fim, somáveis] + até 180 bytes. A resposta usa o mesmo formato, já remontada.
 */
export const BLE = {
  service: '7a1c0001-5a2e-4c0b-9b7e-5341c0a1b2c3',
  write: '7a1c0002-5a2e-4c0b-9b7e-5341c0a1b2c3',
  notify: '7a1c0003-5a2e-4c0b-9b7e-5341c0a1b2c3',
}
const SIZE = 180
export function bleFrames(msg: object): Uint8Array[] {
  const b = new TextEncoder().encode(JSON.stringify(msg)), out: Uint8Array[] = []
  for (let i = 0; i < b.length; i += SIZE) {
    const part = b.subarray(i, i + SIZE), f = new Uint8Array(part.length + 1)
    f[0] = (i === 0 ? 1 : 0) | (i + SIZE >= b.length ? 2 : 0)
    f.set(part, 1)
    out.push(f)
  }
  return out
}
export function joinFrames(frames: Uint8Array[]): Uint8Array {
  const out = new Uint8Array(frames.reduce((n, f) => n + f.length - 1, 0))
  let at = 0
  for (const f of frames) { out.set(f.subarray(1), at); at += f.length - 1 }
  return out
}
export function parseBleReply(b: Uint8Array): any {
  let o: any
  try { o = JSON.parse(new TextDecoder().decode(b)) } catch { throw new CommError('protocol', 'Resposta Bluetooth ilegível') }
  if (o.error === 'auth') throw new CommError('auth', 'A ponte recusou a senha')
  if (o.error) throw new CommError('protocol', `A ponte devolveu: ${o.error}`)
  return o
}
