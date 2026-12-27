import type { IrControl } from '../catalog/types.ts'
import type { AcState } from '../state/types.ts'
import type { IrSignal } from '../ir/pulses.ts'

export type EmitterType = 'phone' | 'broadlink' | 'esp32' | 'esp32-ble' | 'tasmota'
/** Emissor cadastrado. Segredos ficam no cofre, referenciados por `secret`. */
export interface EmitterConfig {
  id: string
  type: EmitterType
  name: string
  host?: string
  port?: number
  mac?: string
  devType?: number
  bleId?: string
  secret?: string
  model?: string
  /** O hardware consegue captar sinais do controle original? */
  canLearn: boolean
}
export interface EmitContext { control: IrControl; state: AcState; prev: AcState | null }
export interface Emitter {
  send(signal: IrSignal, ctx?: EmitContext): Promise<void>
  /** Confirma que o emissor responde, sem emitir nada. */
  test(): Promise<string>
  learn?(timeoutMs: number, aborted: () => boolean): Promise<IrSignal>
  temperature?(): Promise<number | null>
}
