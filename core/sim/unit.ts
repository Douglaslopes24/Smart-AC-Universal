import type { IrControl } from '../catalog/types.ts'
import { codesetSignal, packSignal, type CodeSet } from '../ir/codeset.ts'
import type { IrEngine } from '../ir/engine.ts'
import type { IrSignal } from '../ir/pulses.ts'
import { clampState, DEFAULT_STATE, type AcState, type Capabilities, type Fan, type Mode, type SwingV } from '../state/types.ts'

export interface UnitSpec { id: string; name: string; room: string; brand: string; model: string; caps: Capabilities; control?: IrControl; codeset?: CodeSet; roomTemp: number }
/** Protocolos irmãos com o mesmo quadro: o decodificador pode responder pelo outro nome. */
const TWINS: Record<string, string> = { KELON168: 'WHIRLPOOL_AC', TEKNOPOINT: 'TCL112AC' }

/** Um ar-condicionado "físico" da casa virtual: tem estado próprio, que o aplicativo só conhece se houver canal de retorno. */
export class VirtualUnit {
  readonly spec: UnitSpec
  state: AcState
  /** Tirado da tomada: não ouve nada. */
  plugged = true
  received = 0
  private subs = new Set<() => void>()
  private index: Map<string, AcState> | null = null
  private ir: IrEngine
  constructor(spec: UnitSpec, ir: IrEngine) {
    this.spec = spec; this.ir = ir
    this.state = { ...clampState({ ...DEFAULT_STATE, temp: 23 }, spec.caps), roomTemp: spec.roomTemp }
  }
  onChange(cb: () => void) { this.subs.add(cb); return () => void this.subs.delete(cb) }
  set(patch: Partial<AcState>) {
    this.state = { ...clampState({ ...this.state, ...patch }, this.spec.caps), roomTemp: this.state.roomTemp }
    for (const s of this.subs) s()
  }
  /** O receptor infravermelho: só reage se o sinal for mesmo o deste aparelho. */
  receive(signal: IrSignal): boolean {
    if (!this.plugged) return false
    const next = this.understand(signal)
    if (!next) return false
    this.received++
    this.set(next)
    return true
  }
  private understand(sig: IrSignal): AcState | null {
    const c = this.spec.control
    if (c?.kind === 'irremote') {
      const d = this.ir.decode(sig, { prev: { protocol: c.protocol, model: c.model, state: this.state } })
      if (!d?.state || (d.protocol !== c.protocol && d.protocol !== TWINS[c.protocol])) return null
      // Comandos de desligar costumam não trazer o resto do estado.
      return d.state.power ? d.state : { ...this.state, power: false }
    }
    if (c?.kind === 'codeset' && this.spec.codeset) {
      const set = this.spec.codeset
      this.index ??= indexCodes(set)
      const hit = this.index.get(packSignal(sig.pulses, set.pairs.map((p) => [...p])) ?? '')
      return hit ? (hit.power ? hit : { ...this.state, power: false }) : null
    }
    return null
  }
  /** Sinal que o controle original deste aparelho emitiria. */
  originalRemote(patch: Partial<AcState>): IrSignal | null {
    const c = this.spec.control, next = clampState({ ...this.state, ...patch }, this.spec.caps)
    if (c?.kind === 'irremote') return this.ir.encode(c.protocol, next, { model: c.model, prev: this.state })
    return this.spec.codeset ? codesetSignal(this.spec.codeset, next) : null
  }
  /** Física simples: a sala caminha para a temperatura pedida, ou para a de fora. */
  tick(outside: number, seconds: number) {
    const s = this.state, room = s.roomTemp ?? this.spec.roomTemp
    const heating = s.mode === 'heat' || (s.mode === 'auto' && room < s.temp - 1)
    const active = this.plugged && s.power && s.mode !== 'fan' && (heating ? room < s.temp : room > s.temp)
    const target = active ? s.temp : outside, rate = active ? (s.turbo ? 0.02 : 0.01) : 0.0015
    const next = Math.round((room + (target - room) * Math.min(1, rate * seconds)) * 100) / 100
    if (Math.round(next * 2) !== Math.round(room * 2)) { this.state = { ...s, roomTemp: next }; for (const f of this.subs) f() } else this.state = { ...s, roomTemp: next }
  }
}

function indexCodes(set: CodeSet): Map<string, AcState> {
  const out = new Map<string, AcState>([[set.off, { ...DEFAULT_STATE, power: false }]])
  for (const [mode, fans] of Object.entries(set.codes)) for (const [fan, swings] of Object.entries(fans)) for (const [swing, list] of Object.entries(swings)) list.forEach((code, i) => {
    if (!code || out.has(code)) return
    const special = ['turbo', 'quiet', 'eco'].includes(fan) ? { [fan]: true } : { fan: fan as Fan }
    out.set(code, { ...DEFAULT_STATE, power: true, mode: mode as Mode, swingV: swing as SwingV, temp: list.length === 1 ? 24 : set.caps.temp.min + i * set.caps.temp.step, ...special })
  })
  return out
}
