import { Aes128, hexBytes, toHex } from '../security/aes.ts'
import { CommError, sleep, type Datagram, type Udp } from '../platform/types.ts'
import { broadlinkToSignal, signalToBroadlink, type IrSignal } from '../ir/pulses.ts'
import { udpRequest } from '../util/udp.ts'
import { BROADLINK_IR } from './broadlinkModels.ts'

/** Protocolo local dos emissores Broadlink (RM mini, RM pro, RM4 mini, RM4 pro). */
export const BROADLINK_PORT = 80
const KEY = hexBytes('097628343fe99e23765c1513accf8b02')
const IV = hexBytes('562e17996d093d28ddb3ba695a2e6f58')
const MAGIC = hexBytes('5aa5aa555aa5aa55')

export const checksum = (b: Uint8Array, seed = 0xbeaf) => b.reduce((a, x) => (a + x) & 0xffff, seed)
const u16 = (b: Uint8Array, i: number) => b[i] | (b[i + 1] << 8)
const put16 = (b: Uint8Array, i: number, v: number) => { b[i] = v & 0xff; b[i + 1] = (v >> 8) & 0xff }

export interface BroadlinkInfo { host: string; port: number; mac: string; type: number; name: string; model: string; locked: boolean }

export function helloPacket(now = new Date(), localIp = '0.0.0.0', localPort = 0): Uint8Array {
  const p = new Uint8Array(0x30), tz = -now.getTimezoneOffset() / 60
  new DataView(p.buffer).setInt32(0x08, Math.trunc(tz), true)
  put16(p, 0x0c, now.getFullYear())
  p[0x0e] = now.getMinutes(); p[0x0f] = now.getHours(); p[0x10] = now.getFullYear() % 100
  p[0x11] = now.getDay() || 7; p[0x12] = now.getDate(); p[0x13] = now.getMonth() + 1
  localIp.split('.').reverse().forEach((x, i) => { p[0x18 + i] = +x })
  put16(p, 0x1c, localPort)
  p[0x26] = 6
  put16(p, 0x20, checksum(p))
  return p
}

export function parseHello(m: Datagram): BroadlinkInfo | null {
  const d = m.data
  if (d.length < 0x40 || toHex(d.subarray(0, 8)) !== toHex(MAGIC)) return null
  const type = u16(d, 0x34), known = BROADLINK_IR[type]
  const raw = d.subarray(0x40), end = raw.indexOf(0)
  return {
    host: m.host, port: m.port, mac: toHex(d.slice(0x3a, 0x40).reverse()), type,
    name: new TextDecoder().decode(raw.subarray(0, end < 0 ? Math.min(raw.length, 60) : end)).trim(),
    model: known?.name ?? `Broadlink 0x${type.toString(16)}`, locked: !!d[0x7f],
  }
}

export class BroadlinkClient {
  private aes = new Aes128(KEY)
  private id = 0
  private count = 0x8000 + Math.floor(Math.random() * 0x7fff)
  private queue: Promise<unknown> = Promise.resolve()
  private udp: Udp
  readonly dev: { host: string; port?: number; mac: string; type: number }

  constructor(udp: Udp, dev: { host: string; port?: number; mac: string; type: number }) { this.udp = udp; this.dev = dev }

  private async packet(command: number, payload: Uint8Array): Promise<Uint8Array> {
    this.count = ((this.count + 1) | 0x8000) & 0xffff
    const count = this.count, head = new Uint8Array(0x38)
    head.set(MAGIC)
    put16(head, 0x24, this.dev.type); put16(head, 0x26, command); put16(head, 0x28, count)
    head.set(hexBytes(this.dev.mac).reverse(), 0x2a)
    new DataView(head.buffer).setUint32(0x30, this.id, true)
    put16(head, 0x34, checksum(payload))
    const padded = new Uint8Array(Math.ceil(payload.length / 16) * 16)
    padded.set(payload)
    const body = this.aes.encryptCbc(padded, IV), all = new Uint8Array(0x38 + body.length)
    all.set(head); all.set(body, 0x38)
    put16(all, 0x20, checksum(all))
    return udpRequest(this.udp, all, this.dev.host, this.dev.port ?? BROADLINK_PORT, (m) => {
      const r = m.data
      if (m.host !== this.dev.host || r.length < 0x30 || u16(r, 0x28) !== count) return undefined
      const sum = u16(r, 0x20), copy = r.slice()
      copy[0x20] = copy[0x21] = 0
      if (checksum(copy) !== sum) throw new CommError('protocol', 'O Broadlink enviou uma resposta corrompida')
      const err = u16(r, 0x22)
      if (err) throw brError(err)
      return r.length > 0x38 ? this.aes.decryptCbc(r.slice(0x38), IV) : new Uint8Array(0)
    })
  }

  async auth(): Promise<void> {
    this.id = 0
    this.aes = new Aes128(KEY)
    const p = new Uint8Array(0x50)
    p.fill(0x31, 0x04, 0x14)
    p[0x1e] = 1; p[0x2d] = 1
    p.set(new TextEncoder().encode('Smart AC'), 0x30)
    const r = await this.packet(0x65, p)
    this.id = new DataView(r.buffer).getUint32(0, true)
    this.aes = new Aes128(r.slice(4, 20))
  }

  /** Executa um comando IR; renova a sessão uma vez se ela expirou. */
  private command(code: number, data: Uint8Array = new Uint8Array(0)): Promise<Uint8Array> {
    const run = async () => {
      if (!this.id) await this.auth()
      try { return await this.raw(code, data) } catch (e) {
        if (!(e instanceof CommError) || e.code !== 'auth') throw e
        await this.auth()
        return this.raw(code, data)
      }
    }
    const next = this.queue.then(run, run)
    this.queue = next.catch(() => {})
    return next
  }

  private async raw(code: number, data: Uint8Array): Promise<Uint8Array> {
    const framed = BROADLINK_IR[this.dev.type]?.framed ?? true, at = framed ? 2 : 0
    const p = new Uint8Array(at + 4 + data.length)
    if (framed) put16(p, 0, data.length + 4)
    p[at] = code
    p.set(data, at + 4)
    const r = await this.packet(0x6a, p)
    return framed ? r.slice(6, u16(r, 0) + 2) : r.slice(4)
  }

  async sendIr(s: IrSignal): Promise<void> { await this.command(0x02, signalToBroadlink(s)) }

  /** Coloca o emissor em modo de aprendizado e espera um botão do controle original. */
  async learn(timeoutMs = 20000, aborted: () => boolean = () => false): Promise<IrSignal> {
    await this.command(0x03)
    for (const end = Date.now() + timeoutMs; Date.now() < end && !aborted(); ) {
      await sleep(900)
      try {
        const d = await this.command(0x04)
        if (d.length > 4 && d[0] === 0x26) return broadlinkToSignal(d)
      } catch (e) { if (!(e instanceof CommError) || e.code !== 'protocol') throw e }
    }
    throw new CommError('timeout', 'Nenhum sinal foi captado')
  }

  /** Temperatura do cabo com sensor (RM4) ou do sensor interno (RM pro). */
  async temperature(): Promise<number | null> {
    const framed = BROADLINK_IR[this.dev.type]?.framed ?? true
    const r = await this.command(framed ? 0x24 : 0x01)
    if (r.length < 2) return null
    const t = ((r[0] << 24) >> 24) + r[1] / (framed ? 100 : 10)
    return t > -30 && t < 70 && t !== 0 ? Math.round(t * 10) / 10 : null
  }
}

function brError(code: number): CommError {
  const n = (code << 16) >> 16
  if (n === -1 || n === -7) return new CommError('auth', 'O Broadlink recusou a sessão')
  if (n === -5 || n === -10) return new CommError('protocol', 'O emissor ainda não captou nenhum sinal')
  return new CommError('protocol', `O Broadlink devolveu o erro ${n}`)
}
