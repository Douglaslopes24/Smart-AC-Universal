import type { IrSignal } from '../ir/pulses.ts'

/** Contrato entre o núcleo e o hardware. Um recurso ausente significa "este dispositivo não tem". */
export interface Datagram { data: Uint8Array; host: string; port: number }
export interface UdpSocket {
  send(data: Uint8Array, host: string, port: number): Promise<void>
  onMessage(cb: (m: Datagram) => void): void
  close(): void
}
export interface NetworkInfo { ssid: string | null; address: string; broadcast: string }
export interface Udp {
  open(opt?: { broadcast?: boolean; port?: number }): Promise<UdpSocket>
  network(): Promise<NetworkInfo | null>
}
export interface HttpRequest { method?: 'GET' | 'POST'; url: string; headers?: Record<string, string>; body?: string; timeoutMs?: number }
export interface HttpResponse { status: number; body: string }

export interface PhoneIr {
  /** Pergunta ao hardware; nunca presumir que existe. */
  info(): Promise<{ available: boolean; ranges: [number, number][] }>
  transmit(signal: IrSignal): Promise<void>
}
export interface SocketLike {
  send(data: string): void
  close(): void
  onopen: (() => void) | null
  onmessage: ((e: { data: any }) => void) | null
  onclose: ((e?: any) => void) | null
  onerror: ((e?: any) => void) | null
}
export interface BleDevice { id: string; name: string; rssi: number }
export interface Ble {
  scan(service: string, ms: number, found: (d: BleDevice) => void): Promise<void>
  /** Conecta, escreve os blocos em ordem, espera a resposta e desconecta. */
  exchange(id: string, service: string, write: string, notify: string, chunks: Uint8Array[], timeoutMs: number): Promise<Uint8Array>
}
export interface SecretStore {
  /** Descrição para a tela de segurança. */
  readonly level: string
  get(name: string): Promise<string | null>
  set(name: string, value: string): Promise<void>
  remove(name: string): Promise<void>
}
export interface AlarmScheduler {
  /** Substitui todos os alarmes. Devolve se o sistema garante horário exato. */
  sync(alarms: { id: string; at: number }[]): Promise<{ exact: boolean }>
  onAlarm(cb: (id: string) => unknown): void
}
export interface Platform {
  kind: 'android' | 'web' | 'simulation'
  label: string
  ir?: PhoneIr
  udp?: Udp
  http?: (r: HttpRequest) => Promise<HttpResponse>
  ble?: Ble
  socket: (url: string) => SocketLike
  secrets: SecretStore
  alarms?: AlarmScheduler
  /** Permissões do sistema necessárias para procurar aparelhos. */
  requestDiscoveryPermission?: () => Promise<boolean>
}

export class CommError extends Error {
  readonly code: 'timeout' | 'refused' | 'auth' | 'unsupported' | 'protocol' | 'offline'
  constructor(code: CommError['code'], message: string) { super(message); this.code = code; this.name = 'CommError' }
}
export const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms))
