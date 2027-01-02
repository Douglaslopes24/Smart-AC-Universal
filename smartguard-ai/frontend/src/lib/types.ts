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
  /** ``gaps``: o que foi pedido e não tinha gravação. Não ocupa tempo no vídeo. */
  details: { gaps?: { from: string; to: string }[] }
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

export type Hazard = 'fire' | 'smoke' | 'water'

/** Como vai a busca por fogo, fumaça e água em uma câmera. */
export interface HazardSearch {
  state: 'starting' | 'waiting' | 'active' | 'error'
  detail: string | null
  /** De 0 a 1, o ponto da última imagem mais parecido com cada perigo procurado. */
  peaks: Partial<Record<Hazard, number>>
}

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
  /** ``null`` quando a câmera não procura nenhum perigo do ambiente. */
  around: HazardSearch | null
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
  /** O modelo que procura fogo, fumaça e água. */
  environment: { model: string | null; title: string | null; license: string | null; ready: boolean; problem: string | null }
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
  /** Altura dos pés na imagem, só quando um carro ou muro baixo esconde as pernas. */
  foot?: number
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
  zones: ZoneCrossing[]
  events: BehaviorEvent[]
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

// ---------------------------------------------------------------- zonas e comportamento

export type Level = 'info' | 'attention' | 'suspect' | 'critical'
export type ZoneKind = 'protected' | 'watch' | 'ignore' | 'access' | 'line' | 'dwell' | 'entry' | 'exit'
/** Uma zona ignorada também pode esconder fogo, fumaça e água: um fogão, uma piscina. */
export type ZoneObject = ObjectGroup | Hazard
/** De 0 a 1, a partir do canto superior esquerdo da imagem. */
export type Point = [number, number]
/** Lado permitido de uma linha. A fica à esquerda de quem a percorre do primeiro ao último ponto. */
export type Side = 'ab' | 'ba'

/** Uma faixa de horário. 0 é segunda-feira. Terminando antes de começar, ela passa da meia-noite. */
export interface Schedule {
  days: number[]
  start: string
  end: string
}

export interface ZoneDraft {
  name: string
  kind: ZoneKind
  points: Point[]
  enabled: boolean
  objects: ZoneObject[]
  max_seconds: number | null
  side: Side | null
  /** Graus na imagem: 0 é a direita e 90 é em direção à câmera. */
  heading: number | null
  schedules: Schedule[]
  sensitivity: 'low' | 'normal' | 'high'
  level: Level
  notify: boolean
}

export interface Zone extends ZoneDraft {
  id: string
  camera_id: string
}

export interface ZoneCrossing {
  zone_id: string
  name: string
  kind: ZoneKind
  entered_at: string
  left_at: string
  side: Side | null
}

export interface ZoneTotal {
  zone_id: string
  camera_id: string
  visits: number
  ab: number
  ba: number
  /** Segundos. */
  average: number
  longest: number
}

/** Detecção: algo foi visto. Suspeita: um comportamento foi medido. Confirmado: o fato se manteve o bastante. */
export type Stage = 'detection' | 'suspicion' | 'confirmed'

export interface BehaviorEvent {
  id: string
  /** Um sensor sem câmera por perto só tem o nome dele. */
  camera_id: string | null
  camera_name: string | null
  sensor_id: string | null
  sensor_name: string | null
  environment_name: string | null
  is_simulation: boolean
  zone_id: string | null
  zone_name: string | null
  zone_kind: ZoneKind | null
  rule: string
  stage: Stage
  level: Level
  experimental: boolean
  notify: boolean
  kind: string
  track_id: string | null
  started_at: string
  occurred_at: string
  ended_at: string
  active: boolean
  confirmed_at: string | null
  box: Box | null
  /** ``box`` é onde está agora, e o de cima onde estava quando virou acontecimento. */
  details: Record<string, unknown> & { passes?: [string, number][]; box?: Box }
  clip_id: string | null
  /** Ausente em um acontecimento que não soma nada à nota de risco. */
  incident_id: string | null
  title: string
  text: string
}

/** Retângulo de 0 a 1: esquerda, topo, largura e altura. */
export type Box = [number, number, number, number]

export interface BehaviorNews {
  news: 'new' | 'stage' | 'end'
  event: BehaviorEvent
}

export interface BehaviorRule {
  key: string
  label: string
  description: string
  experimental: boolean
  /** Pode ser desligado em uma câmera. Os outros só existem em zonas desenhadas para eles. */
  by_camera: boolean
  family: 'behavior' | 'environment'
  /** Quanto soma à nota de risco, se ninguém mudou. */
  points: number
  theme: Theme
}

export interface BehaviorMark {
  id: string
  occurred_at: string
  ended_at: string
  level: Level
  title: string
  /** Vídeo do momento. Acontecimentos próximos dividem o mesmo. */
  clip_id: string | null
}

export interface BehaviorToday {
  since: string
  total: number
  levels: Record<Level, number>
  rules: Record<string, number>
  cameras: Record<string, number>
}

export interface BehaviorSettings {
  standing_seconds: number
  pacing_turns: number
  approaches: number
  repeated: number
  repeated_minutes: number
  areas: number
  /** Quantas câmeras alguém percorre, e em quanto tempo. */
  cameras: number
  cameras_minutes: number
  /** Metros por segundo. */
  running_speed: number
  clip_level: Level
  history_days: number
}

/** Ajustes de uma câmera. ``null`` segue o padrão do sistema. */
export interface CameraBehavior {
  enabled: boolean
  schedules: Schedule[]
  off: string[]
  standing_seconds: number | null
  pacing_turns: number | null
  level: Level
  notify: boolean
}

// ---------------------------------------------------------------- incidentes

/** Do que trata um incidente. Um vazamento de água e alguém no quintal são duas histórias. */
export type Theme = 'people' | 'fire' | 'water'
/** O que uma pessoa concluiu. ``harmless``: aconteceu, mas era normal. ``mistaken``: o sistema se enganou. */
export type Review = 'pending' | 'confirmed' | 'harmless' | 'mistaken'

/** Uma linha da explicação. A soma dos pontos é a nota. */
export interface RiskReason {
  key: string
  points: number
  text: string
}

export interface Incident {
  id: string
  theme: Theme
  title: string
  started_at: string
  ended_at: string
  open: boolean
  score: number
  level: Level
  stage: Stage
  notify: boolean
  /** Quantos acontecimentos ele juntou. */
  events: number
  camera_ids: string[]
  sources: { kind: 'camera' | 'sensor'; id: string | null; name: string }[]
  environment_name: string | null
  is_simulation: boolean
  /** Os vídeos ficam guardados até aqui. Ausente quando seguem o prazo de qualquer vídeo. */
  keep_until: string | null
  review: Review
  note: string | null
  reviewer: string | null
  reviewed_at: string | null
  reasons: RiskReason[]
  /** O que dá nome e foto ao incidente. */
  lead: BehaviorEvent | null
}

export interface RiskChange {
  at: string
  score: number
  level: Level
  cause: string
  text: string
}

export interface IncidentDetail extends Incident {
  timeline: BehaviorEvent[]
  history: RiskChange[]
}

export interface IncidentNews {
  /** ``score``: a nota, o nome ou a situação mudou. ``update``: só ficou mais longo. */
  news: 'new' | 'score' | 'update' | 'end' | 'review'
  incident: Incident
}

/** O risco deste momento: a maior nota entre os incidentes em andamento que ninguém descartou. */
export interface RiskNow {
  score: number
  level: Level
  incident_id: string | null
  open: number
  critical_today: number
  /** Suspeitos ou críticos que ninguém conferiu. */
  pending: number
}

export interface RiskPeriod extends Schedule {
  name: string
  points: number
}

export interface RiskSettings {
  /** Só o que difere dos pontos iniciais de cada tipo. Zero: não conta e não abre incidente. */
  weights: Record<string, number>
  cameras: number
  people: number
  periods: RiskPeriod[]
  gap_minutes: number
  keep_level: 'suspect' | 'critical' | 'never'
  keep_days: number
}

// ---------------------------------------------------------------- ambiente e sensores

export type Watchfulness = 'off' | 'low' | 'normal' | 'high'

export interface EnvironmentSettings {
  enabled: boolean
  confirm_minutes: number
}

export type CameraEnvironment = Record<Hazard, Watchfulness> & { notify: boolean }

export type SensorKind = 'smoke' | 'heat' | 'gas' | 'co' | 'temperature' | 'leak' | 'flood'
/** ``silent``: não responde. ``missing``: não existe mais no Home Assistant. ``unknown``: sem contato com ele. */
export type SensorState = 'on' | 'off' | 'silent' | 'missing' | 'unknown'

export interface SensorLive {
  state: SensorState
  value: number | null
  changed_at: string | null
}

export interface SensorDraft {
  name: string
  kind: SensorKind
  external_id: string
  environment_id: string | null
  camera_id: string | null
  enabled: boolean
  /** Só para quem mede um número: a partir de quanto avisar. */
  limit: number | null
  level: Level
  notify: boolean
}

export interface Sensor extends SensorDraft {
  id: string
  source: string
  unit: string | null
  live: SensorLive
}

export interface IntegrationStatus {
  state: 'off' | 'connecting' | 'online' | 'error' | 'unknown'
  detail: string | null
  version: string | null
  since: string | null
}

export interface HomeAssistant {
  enabled: boolean
  address: string
  verify_tls: boolean
  has_token: boolean
  status: IntegrationStatus
}

/** Um item do Home Assistant que pode ser um sensor de segurança. */
export interface FoundSensor {
  external_id: string
  name: string
  kind: SensorKind | null
  numeric: boolean
  state: string
  value: number | null
  unit: string | null
  /** Já cadastrado como este sensor. */
  sensor_id: string | null
}

// ---------------------------------------------------------------- alertas no celular

export type Channel = 'telegram' | 'whatsapp'
/** O que pode dar errado com a própria vigilância. */
export type AlertTopic = 'cameras' | 'storage' | 'server'

export interface ChannelStatus {
  state: IntegrationStatus['state']
  detail: string | null
  since: string | null
  /** As mensagens vão para um servidor de testes. */
  simulation: boolean
  /** Quem é o robô ou o número, como o aplicativo respondeu. Vazio enquanto não há resposta. */
  info: {
    name?: string | null
    username?: string | null
    phone?: string | null
    /** O pedido de aprovação dos modelos está a caminho. */
    creating?: boolean
  }
}

export interface ChannelState {
  channel: Channel
  label: string
  enabled: boolean
  has_token: boolean
  status: ChannelStatus
}

export interface WhatsAppChannel extends ChannelState {
  phone_id: string
  account_id: string
}

/** Uma mensagem que a Meta precisa aprovar antes de o WhatsApp entregar a qualquer hora. */
export interface MessageTemplate {
  kind: string
  name: string
  label: string
  language: string
  header: 'IMAGE' | 'VIDEO' | null
  body: string
  /** O que vai no lugar de cada número, para a Meta entender o modelo. */
  example: string[]
  /** Como a Meta responde. Nulo enquanto o modelo não existe na conta. */
  status: string | null
  reason: string | null
}

/** Uma conversa que o robô viu nas últimas 24 horas. */
export interface TelegramChat {
  id: string
  name: string
  group: boolean
  username: string | null
  /** Quando abriu o robô pelo endereço mostrado no painel, se foi por ele. */
  invited_at: string | null
  at: string
  recipient_id: string | null
}

export interface RecipientDraft {
  name: string
  channel: Channel
  address: string
  enabled: boolean
  min_level: Level
  /** Tipos de acontecimento que não interessam. */
  off: string[]
  /** Vazio quer dizer todas. */
  camera_ids: string[]
  schedules: Schedule[]
  always_critical: boolean
  system: AlertTopic[]
  photo: boolean
  video: boolean
  can_answer: boolean
}

export interface Recipient extends RecipientDraft {
  id: string
  paused_until: string | null
  /** Por que as mensagens não chegam a esta pessoa. */
  problem: string | null
  last_sent_at: string | null
}

export interface SentMessage {
  id: string
  recipient_id: string | null
  recipient_name: string
  channel: Channel
  kind: 'incident' | 'video' | 'system' | 'test'
  level: Level
  title: string
  /** O texto como foi enviado. Nulo enquanto espera: ele é escrito na hora do envio. */
  body: string | null
  happened_at: string
  incident_id: string | null
  status: 'waiting' | 'sending' | 'sent' | 'failed' | 'canceled'
  attempts: number
  next_at: string
  error: string | null
  created_at: string
  sent_at: string | null
  media: 'photo' | 'video' | null
  is_simulation: boolean
}

export interface AlertSettings {
  /** Como o painel é aberto no celular de quem recebe. */
  panel_url: string
  repeat_minutes: number
  offline_minutes: number
  most_per_hour: number
  history_days: number
}

/** Movimento de uma hora de um dia da semana, somado em todas as semanas do período. 0 é segunda-feira. */
export interface RhythmSlot {
  weekday: number
  hour: number
  kind: string
  passages: number
}
export interface Rhythm {
  /** Primeiro e último dia da conta, sem o de hoje. */
  first: string
  last: string
  /** Dias observados de segunda a domingo. */
  days: number[]
  slots: RhythmSlot[]
}
export interface Stays {
  /** Por quantos dias as passagens ficam guardadas. */
  kept_days: number
  /** Limites em segundos entre uma contagem e a seguinte. */
  steps: number[]
  counts: number[]
  median: number
  longest: Passage[]
}
export interface RepeatPlace {
  camera_id: string | null
  camera_name: string | null
  zone_id: string | null
  zone_name: string | null
  rule: string
  events: number
  most: number | null
  interval: number | null
}
export interface Repeats {
  times: { start: string; count: number }[]
  places: RepeatPlace[]
}
export interface CameraSummary {
  camera_id: string
  levels: Partial<Record<Level, number>>
  incidents: number
  /** Segundos em que a câmera existiu no período, e em quantos ficou sem imagem. */
  watched: number
  offline: number
  drops: number
}
