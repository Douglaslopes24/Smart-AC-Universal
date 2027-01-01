import {
  ArrowLeftRight, BrickWall, Car, ClockAlert, DoorClosed, Fence, FlaskConical, Footprints, Gauge, Hourglass, MoveHorizontal, Radar, Repeat, Route, ShieldAlert,
  type LucideIcon,
} from 'lucide-react'
import { StillPhoto } from '@/components/still-photo'
import { Status } from '@/components/ui'
import { eventPhoto, levels } from '@/lib/behavior'
import type { BehaviorEvent, Level } from '@/lib/types'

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
  vehicle: Car,
  unusual: ClockAlert,
  climbing: BrickWall,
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

/** Foto de quem estava em cena. Sem ela, o desenho do tipo de acontecimento. ``whole`` mostra o corpo todo. */
export function EventPhoto({ event, pass, ...look }: { event: BehaviorEvent; pass?: number; whole?: boolean; className: string }) {
  return <StillPhoto src={eventPhoto(event.id, pass)} icon={ruleIcon(event.rule)} {...look} />
}
