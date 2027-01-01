import { shortDate, timeWithSeconds } from '@/lib/format'
import type { BehaviorEvent } from '@/lib/types'
import { dayOf } from '@/lib/zoned'
import { SimulationBadge } from '../cameras/camera-status'
import { EventPhoto, ExperimentalBadge, LevelLabel, sourceOf } from './event-look'

/** "14:32:10", com a data na frente quando não foi hoje. */
export const eventTime = (iso: string, now = Date.now()) =>
  dayOf(Date.parse(iso)) === dayOf(now) ? timeWithSeconds(iso) : `${shortDate(iso)} ${timeWithSeconds(iso)}`

/** Um acontecimento em uma lista. Tocar em qualquer parte abre os detalhes. */
export function EventRow({ event, onOpen, camera = true }: { event: BehaviorEvent; onOpen: () => void; camera?: boolean }) {
  return (
    <li data-event={event.rule} className="relative flex gap-3 py-3 focus-within:bg-raised/50 hover:bg-raised/50">
      <EventPhoto event={event} className="h-[4.75rem] w-14 shrink-0 rounded-field" />
      <div className="min-w-0 flex-1">
        <h3 className="leading-snug font-semibold">
          {/* A área do botão cobre a linha inteira. */}
          <button type="button" onClick={onOpen} className="text-left after:absolute after:inset-0 after:rounded-field">
            {event.title}
          </button>
        </h3>
        <p className="mt-0.5 text-sm text-soft">{event.text}</p>
        <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <LevelLabel level={event.level} />
          <time dateTime={event.occurred_at} className="text-soft tabular-nums">
            {eventTime(event.occurred_at)}
          </time>
          {camera && <span className="truncate text-soft">{event.sensor_name ? (event.environment_name ?? event.camera_name) : sourceOf(event)}</span>}
          {event.active && <span className="font-medium text-lens">em andamento</span>}
          {event.experimental && <ExperimentalBadge />}
          {camera && event.is_simulation && <SimulationBadge />}
        </p>
      </div>
    </li>
  )
}
