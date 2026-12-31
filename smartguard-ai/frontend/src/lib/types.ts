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
