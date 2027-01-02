import { Siren } from 'lucide-react'
import { Link } from 'react-router-dom'
import { StillPhoto } from '@/components/still-photo'
import { cx } from '@/lib/cx'
import { incidentLink, isDismissed, sourcesText } from '@/lib/incidents'
import type { Incident } from '@/lib/types'
import { EventPhoto, LevelLabel } from '../behavior/event-look'
import { SimulationBadge } from '../cameras/camera-status'
import { incidentTime, ReviewLabel, RiskBadge } from './incident-look'

const frame = 'h-[4.75rem] w-14 shrink-0 rounded-field'

/** Um incidente em uma lista. Tocar em qualquer parte abre a página dele. */
export function IncidentRow({ incident }: { incident: Incident }) {
  const { id, title, lead, level, score, open, events, review, started_at } = incident
  return (
    <li data-incident={id} className={cx('relative flex gap-3 py-3 focus-within:bg-raised/50 hover:bg-raised/50', isDismissed(incident) && 'text-soft')}>
      {lead ? <EventPhoto event={lead} className={frame} /> : <StillPhoto src={null} icon={Siren} className={frame} />}
      <div className="min-w-0 flex-1">
        <h3 className="leading-snug font-semibold">
          {/* A área do endereço cobre a linha inteira. */}
          <Link to={incidentLink(id)} className="after:absolute after:inset-0 after:rounded-field">
            {title}
          </Link>
        </h3>
        {lead && <p className="mt-0.5 text-sm text-soft">{lead.text}</p>}
        <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <LevelLabel level={level} />
          <time dateTime={started_at} className="text-soft tabular-nums">
            {incidentTime(incident)}
          </time>
          <span className="truncate text-soft">{sourcesText(incident)}</span>
          {events > 1 && <span className="text-soft tabular-nums">{events} acontecimentos</span>}
          {open && <span className="font-medium text-lens">em andamento</span>}
          {review !== 'pending' && <ReviewLabel review={review} />}
          {incident.is_simulation && <SimulationBadge />}
        </p>
      </div>
      <RiskBadge score={score} level={level} className="pt-0.5" />
    </li>
  )
}
