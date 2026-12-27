import { Aes128 } from '../security/aes.ts'
import { fromBase64, toBase64 } from '../ir/pulses.ts'
import type { AcState, Capabilities, Fan, Mode, SwingH, SwingV } from '../state/types.ts'
import { CommError, type Datagram, type Udp } from '../platform/types.ts'
import { udpRequest } from '../util/udp.ts'

/** Protocolo local Gree (UDP 7000), usado por Gree e várias marcas que ela fabrica. */
export const GREE_PORT = 7000
export type GreeCipher = 'ecb' | 'gcm'
const text = new TextEncoder(), untext = new TextDecoder()
const GENERIC = { ecb: 'a3K8Bx%2r8Y7#xDh', gcm: '{yxAHAY_Lm6pbC/<' }
const NONCE = Uint8Array.from([0x54, 0x40, 0x78, 0x44, 0x49, 0x67, 0x5a, 0x51, 0x6c, 0x5e, 0x63, 0x13])
const AAD = text.encode('qualcomm-test')

export async function greeSeal(obj: unknown, kind: GreeCipher, key = GENERIC[kind]): Promise<{ pack: string; tag?: string }> {
  const plain = text.encode(JSON.stringify(obj))
  if (kind === 'ecb') {
    const pad = 16 - (plain.length % 16), b = new Uint8Array(plain.length + pad).fill(pad)
    b.set(plain)
    return { pack: toBase64(new Aes128(text.encode(key)).encryptEcb(b)) }
  }
  const k = await crypto.subtle.importKey('raw', text.encode(key), 'AES-GCM', false, ['encrypt'])
  const r = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv: NONCE, additionalData: AAD }, k, plain))
  return { pack: toBase64(r.slice(0, -16)), tag: toBase64(r.slice(-16)) }
}
export async function greeOpen(m: { pack: string; tag?: string }, kind: GreeCipher, key = GENERIC[kind]): Promise<any> {
  const data = fromBase64(m.pack)
  let plain: Uint8Array
  if (kind === 'ecb') plain = new Aes128(text.encode(key)).decryptEcb(data)
  else {
    if (!m.tag) throw new CommError('protocol', 'Resposta Gree sem autenticação')
    const tag = fromBase64(m.tag), all = new Uint8Array(data.length + tag.length)
    all.set(data); all.set(tag, data.length)
    const k = await crypto.subtle.importKey('raw', text.encode(key), 'AES-GCM', false, ['decrypt'])
    plain = new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: NONCE, additionalData: AAD }, k, all))
  }
  const s = untext.decode(plain)
  return JSON.parse(s.slice(0, s.lastIndexOf('}') + 1))
}

export const GREE_HELLO = text.encode('{"t":"scan"}')
export interface GreeInfo { host: string; port: number; mac: string; name: string; brand: string; model: string; cipher: GreeCipher }
export async function parseGreeHello(m: Datagram): Promise<GreeInfo | null> {
  try {
    const o = JSON.parse(untext.decode(m.data))
    if (o.t !== 'pack' || typeof o.pack !== 'string') return null
    let cipher: GreeCipher = o.tag ? 'gcm' : 'ecb', p: any
    try { p = await greeOpen(o, cipher) } catch { cipher = 'gcm'; p = await greeOpen(o, cipher) }
    const mac = String(p.mac || p.cid || o.cid || '')
    return mac ? { host: m.host, port: m.port, mac, name: p.name || '', brand: p.brand || 'Gree', model: p.model || '', cipher } : null
  } catch { return null }
}

const MODES: Mode[] = ['auto', 'cool', 'dry', 'fan', 'heat']
const FANS: Fan[] = ['auto', 'min', 'low', 'medium', 'high', 'max']
const SV: SwingV[] = ['off', 'auto', 'highest', 'high', 'middle', 'low', 'lowest']
const SH: SwingH[] = ['off', 'auto', 'leftMax', 'left', 'middle', 'right', 'rightMax']
const COLS = ['Pow', 'Mod', 'SetTem', 'TemSen', 'WdSpd', 'Health', 'Blo', 'SwhSlp', 'Lig', 'SwUpDn', 'SwingLfRig', 'Quiet', 'Tur', 'SvSt']

export const GREE_CAPS: Capabilities = {
  modes: ['auto', 'cool', 'heat', 'dry', 'fan'], fans: FANS, temp: { min: 16, max: 30, step: 1 }, swingV: SV, swingH: SH,
  features: ['sleep', 'turbo', 'eco', 'quiet', 'light', 'ionizer', 'clean'],
}

export interface GreeAuth { key: string; cipher: GreeCipher }

export class GreeClient {
  readonly dev: { host: string; port?: number; mac: string }
  private udp: Udp
  private auth: GreeAuth | null
  constructor(udp: Udp, dev: { host: string; port?: number; mac: string }, auth: GreeAuth | null = null) { this.udp = udp; this.dev = dev; this.auth = auth }

  private async ask(pack: object, bind: boolean, kind: GreeCipher, key: string | undefined, want: string, timeoutMs = 4000): Promise<any> {
    const sealed = await greeSeal(pack, kind, key)
    const msg = text.encode(JSON.stringify({ cid: 'app', i: bind ? 1 : 0, t: 'pack', uid: 0, tcid: this.dev.mac, ...sealed }))
    const raw = await udpRequest(this.udp, msg, this.dev.host, this.dev.port ?? GREE_PORT, (m) => {
      if (m.host !== this.dev.host) return undefined
      try { const o = JSON.parse(untext.decode(m.data)); return o.pack ? o : undefined } catch { return undefined }
    }, { timeoutMs })
    let p: any
    try { p = await greeOpen(raw, kind, key) } catch { throw new CommError('auth', 'O aparelho Gree não aceitou a chave') }
    if (String(p.t).toLowerCase() !== want) throw new CommError('protocol', 'Resposta inesperada do aparelho Gree')
    return p
  }

  /** Obtém a chave própria do aparelho. Só deve ser chamado quando o usuário decide cadastrá-lo. */
  async bind(): Promise<GreeAuth> {
    let last: unknown
    for (const cipher of ['ecb', 'gcm'] as const) {
      try {
        const r = await this.ask({ t: 'bind', mac: this.dev.mac, uid: 0 }, true, cipher, undefined, 'bindok', 2500)
        return (this.auth = { key: String(r.key), cipher })
      } catch (e) { last = e }
    }
    throw last
  }
  private async need() { return this.auth ?? this.bind() }

  async read(): Promise<AcState> {
    const a = await this.need()
    const r = await this.ask({ t: 'status', mac: this.dev.mac, cols: COLS }, false, a.cipher, a.key, 'dat')
    const v = Object.fromEntries((r.cols as string[]).map((c, i) => [c, Number(r.dat[i])])) as Record<string, number>
    // O sensor vem com deslocamento de 40 em boa parte dos firmwares.
    const sensor = !v.TemSen ? null : v.TemSen > 60 ? v.TemSen - 40 : v.TemSen >= 40 ? v.TemSen - 40 : v.TemSen
    return {
      power: v.Pow === 1, mode: MODES[v.Mod] ?? 'auto', temp: v.SetTem || 24, fan: FANS[v.WdSpd] ?? 'auto', swingV: SV[v.SwUpDn] ?? (v.SwUpDn > 6 ? 'auto' : 'off'),
      swingH: SH[v.SwingLfRig] ?? 'off', sleep: v.SwhSlp > 0, turbo: v.Tur === 1, eco: v.SvSt === 1, quiet: v.Quiet > 0, light: v.Lig !== 0, ionizer: v.Health === 1,
      clean: v.Blo === 1, beep: false, followMe: false, windFree: false, roomTemp: sensor,
    }
  }

  async write(s: AcState): Promise<void> {
    const a = await this.need()
    const v: Record<string, number> = {
      Pow: +s.power, Mod: MODES.indexOf(s.mode), TemUn: 0, SetTem: Math.round(s.temp), WdSpd: Math.max(0, FANS.indexOf(s.fan === 'mediumHigh' ? 'high' : s.fan)),
      SwUpDn: Math.max(0, SV.indexOf(s.swingV)), SwingLfRig: Math.max(0, SH.indexOf(s.swingH)), SwhSlp: +s.sleep, SlpMod: +s.sleep, Tur: +s.turbo, SvSt: +s.eco,
      Quiet: s.quiet ? 2 : 0, Lig: +s.light, Health: +s.ionizer, Blo: +s.clean,
    }
    const r = await this.ask({ t: 'cmd', mac: this.dev.mac, opt: Object.keys(v), p: Object.values(v) }, false, a.cipher, a.key, 'res')
    if (r.r !== undefined && r.r !== 200) throw new CommError('refused', `O aparelho Gree recusou o comando (${r.r})`)
  }
}
