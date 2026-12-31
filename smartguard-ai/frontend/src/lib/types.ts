/** Formatos devolvidos pela API. */

export type Role = 'admin' | 'operator' | 'viewer'

export interface User {
  id: string
  username: string
  full_name: string
  role: Role
  is_active: boolean
  must_change_password: boolean
  created_at: string
  last_login_at: string | null
}

export interface Me {
  user: User
  permissions: string[]
  csrf: string
  site_name: string
  timezone: string
}

export interface Page<T> {
  items: T[]
  next: string | null
}

export interface Gpu {
  index: number
  name: string
  percent: number | null
  encoder_percent: number | null
  decoder_percent: number | null
  memory_used: number | null
  memory_total: number | null
  temperature: number | null
}

export interface Metrics {
  ts: string
  cpu: { percent: number; cores: number; load1: number; temperature: number | null }
  memory: { total: number; used: number; percent: number }
  disk: { path: string; total: number; used: number; free: number; percent: number } | null
  network: { recv_bps: number; sent_bps: number } | null
  gpus: Gpu[]
  uptime_seconds: number
}

export interface MetricsPoint {
  ts: string
  cpu: number
  memory: number
  disk: number | null
  gpu: number | null
}

export interface Service {
  name: string
  label: string
  status: 'online' | 'offline'
  since: string
  version: string | null
}

export interface Overview {
  version: string
  metrics: Metrics | null
  services: Service[]
}

export interface SystemLog {
  id: number
  at: string
  level: string
  service: string
  logger: string
  message: string
  context: Record<string, unknown>
  exception: string | null
}

export interface AuditEntry {
  id: string
  at: string
  username: string | null
  action: string
  entity: string | null
  entity_id: string | null
  ip: string | null
  details: Record<string, unknown>
}

export interface LoginSession {
  id: string
  created_at: string
  last_seen_at: string
  expires_at: string
  ip: string | null
  user_agent: string | null
  current: boolean
}

// ---------------------------------------------------------------- câmeras

export type StreamKind = 'main' | 'sub'
export type CameraState = 'online' | 'offline' | 'connecting' | 'unknown' | 'disabled'

export interface StreamInfo {
  codec: string
  width: number
  height: number
  fps: number | null
  kbps: number | null
  audio: string | null
}

export interface CameraStatus {
  status: CameraState
  since: string | null
  code: string | null
  reason: string | null
  kbps: number | null
}

export interface Camera {
  id: string
  name: string
  environment_id: string | null
  device_id: string | null
  channel: number | null
  position: number
  enabled: boolean
  is_simulation: boolean
  manufacturer: string | null
  model: string | null
  streams: Partial<Record<StreamKind, StreamInfo>>
  has_sub: boolean
  status: CameraStatus
}

export interface CameraSource {
  main_url: string | null
  sub_url: string | null
  username: string
  has_password: boolean
}

export interface CameraStatusEvent {
  id: number
  at: string
  status: 'online' | 'offline'
  reason: string | null
}

export interface Environment {
  id: string
  name: string
  position: number
  cameras: number
}

export interface Brand {
  key: string
  label: string
  hint: string
}

export interface Device {
  id: string
  name: string
  brand: string
  host: string
  rtsp_port: number
  username: string
  channels: number
  has_password: boolean
  cameras: number
}

export interface StreamTest {
  ok: boolean
  code?: string | null
  message?: string | null
  info?: StreamInfo | null
  image?: string | null
}

export interface FoundDevice {
  host: string
  name: string
  model: string
  onvif_port: number | null
  onvif_path: string
  rtsp_port: number | null
  brand: string
  known: boolean
}

export interface NetworkScan {
  networks: string[]
  seconds: number
  devices: FoundDevice[]
}

export interface OnvifChannel {
  number: number
  name: string
  main_url: string
  sub_url: string | null
  main: { codec: string; width: number; height: number; fps: number | null }
  sub: { codec: string; width: number; height: number; fps: number | null } | null
}

export interface OnvifDevice {
  manufacturer: string
  model: string
  firmware: string
  port: number
  channels: OnvifChannel[]
}
