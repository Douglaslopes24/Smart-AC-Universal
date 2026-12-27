import createModule from './wasm/irengine.mjs'
import type { AcState, Fan, Mode, SwingH, SwingV } from '../state/types.ts'
import type { IrSignal } from './pulses.ts'

/** Motor de protocolos: IRremoteESP8266 em WebAssembly. */
const MODE_ID: Record<Mode, number> = { auto: 0, cool: 1, heat: 2, dry: 3, fan: 4 }
const FAN_ID: Record<Fan, number> = { auto: 0, min: 1, low: 2, medium: 3, high: 4, max: 5, mediumHigh: 6 }
const SV_ID: Record<SwingV, number> = { off: -1, auto: 0, highest: 1, high: 2, middle: 3, low: 4, lowest: 5, upperMiddle: 6 }
const SH_ID: Record<SwingH, number> = { off: -1, auto: 0, leftMax: 1, left: 2, middle: 3, right: 4, rightMax: 5, wide: 6 }
const flip = <T extends string>(m: Record<T, number>) =>
  Object.fromEntries(Object.entries(m).map(([k, v]) => [v, k])) as Record<number, T>
const MODE_OF = flip(MODE_ID), FAN_OF = flip(FAN_ID), SV_OF = flip(SV_ID), SH_OF = flip(SH_ID)

const NO_SENSOR = -1000
const FIELDS = 19
/** Alguns protocolos tratam Sleep como tempo até desligar; usamos 8 horas. */
const SLEEP_MIN = 480

export interface Decoded {
  protocol: string
  bits: number
  model: number
  text: string
  /** Ausente quando o protocolo é reconhecido mas não descreve um estado completo. */
  state: AcState | null
}

export interface EncodeOptions { model?: number; prev?: AcState | null; sensorTemp?: number | null }

export class IrEngine {
  readonly protocols: ReadonlyMap<string, number>
  private m: any
  private desired: number
  private before: number
  private out: number

  private constructor(m: any) {
    this.m = m
    if (m._ac_field_count() !== FIELDS) throw new Error('Motor IR incompatível com esta versão do aplicativo')
    this.desired = m._malloc(FIELDS * 4)
    this.before = m._malloc(FIELDS * 4)
    this.out = m._malloc((FIELDS + 3) * 4)
    const list = new Map<string, number>()
    for (let i = 1; i <= m._ac_last_protocol(); i++) {
      if (m._ac_supported(i)) list.set(m.UTF8ToString(m._ac_protocol_name(i)), i)
    }
    this.protocols = list
  }

  static async load() { return new IrEngine(await createModule()) }

  private write(ptr: number, s: AcState, sensor: number | null | undefined) {
    const h = sensor ?? null
    this.m.HEAP32.set([
      +s.power, MODE_ID[s.mode], Math.round(s.temp * 10), FAN_ID[s.fan], SV_ID[s.swingV], SH_ID[s.swingH],
      +s.quiet, +s.turbo, +s.eco, +s.light, +s.ionizer, +s.clean, +s.beep, s.sleep ? SLEEP_MIN : -1, -1,
      0, +(s.followMe && h !== null), s.followMe && h !== null ? Math.round(h * 10) : NO_SENSOR, +s.windFree,
    ], ptr >> 2)
  }

  private id(protocol: string) {
    const id = this.protocols.get(protocol)
    if (!id) throw new Error(`Protocolo não suportado: ${protocol}`)
    return id
  }

  encode(protocol: string, state: AcState, opt: EncodeOptions = {}): IrSignal {
    const m = this.m, id = this.id(protocol)
    this.write(this.desired, state, opt.sensorTemp)
    // Sem estado anterior, evita acionar por engano as teclas de alternância (luz, swing, turbo).
    // A tecla liga/desliga conta como pressionada: quem toca no controle quer mudar o aparelho.
    this.write(this.before, opt.prev ?? { ...state, power: !state.power }, null)
    const n = m._ac_encode(id, opt.model ?? -1, this.desired, this.before)
    if (n <= 0) throw new Error(`Não foi possível gerar o sinal ${protocol}`)
    const at = m._ac_pulses() >> 2
    return { frequency: m._ac_frequency() || 38000, pulses: Array.from(m.HEAPU32.subarray(at, at + n)) }
  }

  /** Reconhece um sinal capturado. Devolve null se nenhum protocolo de A/C combina. */
  decode(signal: IrSignal, opt: { tolerance?: number; prev?: { protocol: string; model?: number; state: AcState } } = {}): Decoded | null {
    const m = this.m, n = Math.min(signal.pulses.length, m._ac_max_pulses())
    if (n < 4) return null
    m.HEAPU16.set(signal.pulses.slice(0, n).map((x) => Math.min(65535, Math.round(x / 2))), m._ac_raw_buffer() >> 1)
    if (opt.prev) this.write(this.before, opt.prev.state, null)
    const id = m._ac_decode(n, opt.tolerance ?? 25, this.out, opt.prev ? this.before : 0,
      opt.prev ? this.id(opt.prev.protocol) : 0, opt.prev?.model ?? -1)
    if (id <= 0) return null
    const o: Int32Array = m.HEAP32.slice(this.out >> 2, (this.out >> 2) + FIELDS + 3)
    const v = o.subarray(3)
    const protocol = m.UTF8ToString(m._ac_protocol_name(id))
    if (!this.protocols.has(protocol)) return null
    return {
      protocol, bits: o[0], model: o[1], text: m.UTF8ToString(m._ac_text()),
      state: !o[2] ? null : {
        power: !!v[0] && v[1] !== -1, mode: MODE_OF[v[1]] ?? 'auto', temp: v[2] / 10, fan: FAN_OF[v[3]] ?? 'auto',
        swingV: SV_OF[v[4]] ?? 'off', swingH: SH_OF[v[5]] ?? 'off', quiet: !!v[6], turbo: !!v[7], eco: !!v[8],
        light: !!v[9], ionizer: !!v[10], clean: !!v[11], beep: !!v[12], sleep: v[13] >= 0, followMe: !!v[16],
        windFree: !!v[18], roomTemp: v[17] === NO_SENSOR ? null : v[17] / 10,
      },
    }
  }

  modelId(name: string): number { 
    const m = this.m, bytes = new TextEncoder().encode(name + '\0'), p = m._malloc(bytes.length)
    new Uint8Array(m.HEAP32.buffer).set(bytes, p)
    const id = m._ac_model_from_name(p)
    m._free(p)
    return id
  }
}
