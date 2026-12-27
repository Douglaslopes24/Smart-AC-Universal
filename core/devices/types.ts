import type { AcState, Capabilities, Confidence } from '../state/types.ts'
import type { IrControl } from '../catalog/types.ts'

export type Link =
  | { type: 'ir'; control: IrControl; emitterId: string }
  | { type: 'daikin'; host: string }
  | { type: 'gree'; host: string; port?: number; mac: string }
  | { type: 'ha'; entityId: string }

export interface Look {
  skin: 'original' | 'modern'
  /** Ordem dos botões secundários; os ausentes seguem a ordem do layout. */
  order: string[]
  hidden: string[]
  /** Cor do corpo do controle original; null usa a do layout. */
  body: string | null
  background: string
}
export interface Shortcut { id: string; name: string; patch: Partial<AcState> }
export interface Device {
  id: string
  name: string
  room: string
  brand: string
  model: string
  modelId?: string
  layout: string
  link: Link
  /** Usado quando o canal principal falha (ex.: Home Assistant fora do ar → infravermelho). */
  fallback?: Link
  caps: Capabilities
  look: Look
  /** Temperatura usada ao ligar; null mantém a última. */
  defaultTemp: number | null
  shortcuts: Shortcut[]
  createdAt: number
}
export interface LiveState {
  state: AcState
  confidence: Confidence
  /** Comando a caminho; o visual já mostra o pedido. */
  pending: boolean
  /** online/offline: canal com retorno. oneway: emissor sem retorno. */
  comm: 'online' | 'offline' | 'oneway' | 'unknown'
  updatedAt: number | null
  lastCommand: string | null
  error: string | null
}
export interface LearnedSet { deviceId: string; commands: Record<string, { frequency: number; pulses: number[] }> }
