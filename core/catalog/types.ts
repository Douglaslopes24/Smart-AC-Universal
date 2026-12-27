import type { Capabilities } from '../state/types.ts'

/** Como comandar o aparelho por infravermelho. */
export type IrControl =
  | { kind: 'irremote'; protocol: string; model?: number }
  | { kind: 'codeset'; id: string }
  | { kind: 'learned' }

/**
 * documented: a documentação do protocolo cita este modelo.
 * captured:   sinais reais deste modelo foram decodificados e conferem com o protocolo.
 * codes:      usa os sinais capturados do controle original, repetidos como estão.
 * user:       cadastrado ou ajustado pelo usuário.
 */
export type Evidence = 'documented' | 'captured' | 'codes' | 'user'

export interface AcModel {
  id: string
  brand: string
  name: string
  /** 'remote' quando o nome é o do controle remoto; 'unit' quando é o do aparelho. */
  type: 'remote' | 'unit'
  /** Ano ou geração, só quando a fonte informa. */
  generation?: string
  control: IrControl
  layout: string
  evidence: Evidence
  source: string
  notes?: string
  /** Substitui as funções medidas do protocolo. */
  caps?: Capabilities
}

export interface CatalogFile {
  schema: 1
  version: string
  models: AcModel[]
  /** Capacidades por protocolo ou "PROTOCOLO:modelo". */
  protocols: Record<string, Capabilities>
}
