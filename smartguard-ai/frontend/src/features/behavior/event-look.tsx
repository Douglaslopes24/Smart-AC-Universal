import {
  ArrowLeftRight, BrickWall, Car, ClockAlert, DoorClosed, Fence, FlaskConical, Footprints, Gauge, Hourglass, MoveHorizontal, Radar, Repeat, Route, ShieldAlert,
  Waypoints,
  type LucideIcon,
} from 'lucide-react'
import { StillPhoto } from '@/components/still-photo'
import { Status } from '@/components/ui'
import { eventPhoto, levels } from '@/lib/behavior'
import { environmentIcons } from '@/lib/environment'
import type { BehaviorEvent, Level } from '@/lib/types'
import { photoComing } from '@/lib/use-photo'

const icons: Record<string, LucideIcon> = {
  intrusion: ShieldAlert,
  crossing: Fence,
  wrong_way: ArrowLeftRight,
  running: Gauge,
  restricted_dwell: Hourglass,
  access_dwell: DoorClosed,
  dwell: Hourglass,
  standing: Hourglass,
  pacing: MoveHorizontal,
  approaches: Radar,
  repeated: Repeat,
  roaming: Route,
  touring: Waypoints,
  vehicle: Car,
  unusual: ClockAlert,
  climbing: BrickWall,
  ...environmentIcons,
}
export const ruleIcon = (rule: string): LucideIcon => icons[rule] ?? Footprints

export function LevelLabel({ level, className }: { level: Level; className?: string }) {
  const { label, tone } = levels[level]
  return (
    <Status tone={tone} className={className}>
      {label}
    </Status>
  )
}

/** Método ainda sem validação com vídeo real suficiente. */
export function ExperimentalBadge() {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-attention px-2 py-0.5 text-xs font-semibold text-attention">
      <FlaskConical aria-hidden className="size-3" />
      Experimental
    </span>
  )
}

/** De onde veio, em uma ou duas palavras: a câmera ou, quando foi um sensor, o nome dele. */
export const sourceOf = (event: BehaviorEvent) => event.sensor_name ?? event.camera_name ?? ''

/** Foto de quem estava em cena. Sem ela, o desenho do tipo de acontecimento. ``whole`` mostra o corpo todo. */
export function EventPhoto({ event, pass, ...look }: { event: BehaviorEvent; pass?: number; whole?: boolean; className: string }) {
  const { box, track_id } = event
  return (
    <StillPhoto
      src={event.track_id || event.clip_id ? eventPhoto(event.id, pass) : null}
      icon={ruleIcon(event.rule)}
      coming={photoComing(event.occurred_at)}
      // Sem ninguém em cena, a foto é da imagem toda.
      focus={track_id ? undefined : box ? [box[0] + box[2] / 2, box[1] + box[3] / 2] : [0.5, 0.5]}
      {...look}
    />
  )
}
