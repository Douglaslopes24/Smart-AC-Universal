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
  /** Quantas imagens chegam fora de ordem ("quadros B"). Ausente em medidas antigas. */
  reorder?: number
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

// ---------------------------------------------------------------- gravação

export type RecordingMode = 'continuous' | 'events' | 'off'
export type RecordingState = 'recording' | 'starting' | 'waiting' | 'off' | 'full' | 'unknown'

export interface RecordingStatus {
  state: RecordingState
  mode?: RecordingMode
  since: string | null
  detail: string | null
  last_at: string | null
  kbps: number | null
}

export interface RecordingStatuses {
  cameras: Record<string, RecordingStatus>
  unknown: RecordingStatus
}

export interface StorageStatus {
  level: 'ok' | 'attention' | 'critical'
  code: 'filling' | 'recycling' | 'full' | 'stopped' | null
  percent: number
  total: number
  used: number
  free: number
  /** ``null`` enquanto a primeira contagem não terminou. */
  recordings: number | null
  clips: number | null
  per_day: number | null
  fits_days: number | null
  cameras: { id: string; bytes: number; oldest: string; newest: string }[]
  /** Gravações que não pertencem a nenhuma câmera do cadastro. */
  lost: { folders: number; bytes: number; removing: boolean } | null
  checked_at: string
}

export interface RecordingSettings {
  retention_days: number
  clip_retention_days: number
  pre_seconds: number
  post_seconds: number
  warn_percent: number
  limit_percent: number
}

/** Ajustes de uma câmera. ``null`` segue o padrão do sistema. */
export interface CameraRecording {
  mode: RecordingMode
  stream: StreamKind
  audio: boolean
  retention_days: number | null
  pre_seconds: number | null
  post_seconds: number | null
}

export interface Period {
  started_at: string
  ended_at: string
}

export interface RecordingLock extends Period {
  id: string
  camera_id: string
  note: string | null
  created_at: string
  created_by_name: string | null
}

export type ClipKind = 'event' | 'moment' | 'export'
export type ClipStatus = 'waiting' | 'processing' | 'ready' | 'failed'

export interface ClipMark extends Period {
  id: string
  kind: ClipKind
  status: ClipStatus
  title: string | null
  occurred_at: string
}

export interface Clip extends ClipMark {
  camera_id: string | null
  camera_name: string
  is_simulation: boolean
  duration_ms: number | null
  missing_ms: number
  size: number | null
  codec: string | null
  width: number | null
  height: number | null
  protected: boolean
  expires_at: string | null
  error: string | null
  created_at: string
}

export interface RecordingTimeline {
  spans: Period[]
  locks: RecordingLock[]
  clips: ClipMark[]
}

// ---------------------------------------------------------------- análise de imagens

export type ObjectGroup = 'person' | 'vehicle' | 'motorcycle' | 'bicycle' | 'animal' | 'object'
export type DetectionState = 'active' | 'late' | 'starting' | 'waiting' | 'off' | 'error' | 'unknown'

/** Quantos objetos de cada tipo, por exemplo ``{ person: 2, car: 1 }``. */
export type Counts = Record<string, number>

export interface CameraAnalysis {
  state: DetectionState
  since: string | null
  detail: string | null
  /** Imagens recebidas e imagens analisadas pela IA, por segundo. */
  fps: number | null
  analysed: number | null
  /** Tempo de cada análise, em milissegundos. */
  ms: number | null
  counts: Counts
}

export interface AnalysisEngine {
  enabled: boolean
  problem: string | null
  warning: string | null
  model: string | null
  device: 'cpu' | 'intel' | 'nvidia' | null
  library: string | null
  workers: number | null
  /** Parte ocupada da capacidade de análise, de 0 a 1. */
  load: number | null
  at: string
  models: { name: string; title: string; license: string }[]
  /** ``null`` quando o Frigate não faz parte da instalação. */
  frigate: { online: boolean; version: string | null } | null
}

export interface AnalysisStatus {
  /** ``null`` quando o serviço de análise está parado. */
  engine: AnalysisEngine | null
  cameras: Record<string, CameraAnalysis>
  unknown: CameraAnalysis
}

/** Objeto em cena agora. Posições entre 0 e 1: canto superior esquerdo, largura e altura. */
export interface SeenTrack {
  id: string
  /** Número temporário. Não identifica ninguém. */
  n: number
  kind: string
  score: number
  box: [number, number, number, number]
  /** Falso quando a posição é prevista, porque algo passou na frente. */
  seen: boolean
  since: number
  speed: number
  still: number
}

export interface TrackFrame {
  camera: string
  at: number
  /** Idade da imagem ao sair do servidor, em milissegundos. */
  age: number
  tracks: SeenTrack[]
  ended: string[]
}

export interface Passage extends Period {
  id: string
  camera_id: string
  engine: 'native' | 'frigate'
  number: number
  kind: string
  score: number
  active: boolean
  still_ms: number
  /** Metros, aproximados. */
  moved: number
  distance: number
  /** Metros por segundo, aproximados. */
  top_speed: number
  /** Graus: 0 é a direita da imagem e 90 é em direção à câmera. */
  heading: number | null
  photo: boolean
}

export interface PassageDetail extends Passage {
  path: [number, number, number, number, number][]
}

export interface PassageMark extends Period {
  group: ObjectGroup
  count: number
}

export interface PassagesToday {
  since: string
  total: Counts
  cameras: Record<string, Counts>
}

interface Movement {
  kind: string
  passages: number
  peak: number
  seconds: number
}
export interface MovementBucket extends Movement {
  start: string
}
export interface CameraMovement extends Movement {
  camera_id: string
}

export interface DetectionSettings {
  enabled: boolean
  model: string
  device: 'auto' | 'cpu' | 'intel' | 'nvidia'
  history_days: number
}

export interface CameraDetection {
  enabled: boolean
  engine: 'native' | 'frigate'
  objects: ObjectGroup[]
  sensitivity: 'low' | 'normal' | 'high'
  detail: 'light' | 'normal' | 'high'
  fps: number
}
