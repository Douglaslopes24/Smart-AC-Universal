import { AlarmSmoke, ArrowLeft, Cctv, History, ListTree, Siren } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Button, Empty, LoadError, Loading, Notice, Panel } from '@/components/ui'
import { ApiError } from '@/lib/api'
import { useCameras } from '@/lib/cameras'
import { cx } from '@/lib/cx'
import { isBurning, isEnvironmental } from '@/lib/environment'
import { shortDate, timeWithSeconds } from '@/lib/format'
import { themes, useIncident } from '@/lib/incidents'
import { replayLink } from '@/lib/recordings'
import { useCan } from '@/lib/session'
import type { BehaviorEvent, Incident, IncidentDetail } from '@/lib/types'
import { EventPhoto, ExperimentalBadge, LevelLabel, sourceOf } from '../behavior/event-look'
import { EventDialog } from '../behavior/EventDialog'
import { EventScene, EventVideo } from '../behavior/EventMedia'
import { SimulationBadge } from '../cameras/camera-status'
import { Messages } from '../settings/alerts/Messages'
import { Explanation } from './Explanation'
import { incidentPeriod } from './incident-look'
import { ReviewPanel } from './ReviewPanel'

/** A gravação abre um pouco antes, para dar tempo de ver como começou. */
const LEAD_MS = 5000
const FIRST = 12

const action = 'inline-flex min-h-11 items-center gap-2 rounded-field border border-line bg-raised px-4 text-[0.95rem] font-semibold hover:border-faint'

/** O que fazer antes de qualquer outra coisa, enquanto ainda está acontecendo. */
function Urgent({ incident }: { incident: IncidentDetail }) {
  const { open, level, theme, timeline } = incident
  if (timeline.some((event) => event.active && isBurning(event)))
    return (
      <Notice tone="critical" title="Confira agora">
        Se houver fogo, fumaça ou gás, saia do local e ligue 193, o número dos bombeiros.
      </Notice>
    )
  // Quem cruzou um muro pode continuar lá dentro, fora da vista das câmeras.
  if (open && theme === 'people' && level === 'critical')
    return (
      <Notice tone="critical" title="Está acontecendo agora">
        Veja a câmera ao vivo antes de ir até lá. Em caso de perigo, ligue 190, o número da polícia.
      </Notice>
    )
  return null
}

/** O acontecimento escolhido: o vídeo ou a foto, o que foi visto e para onde ir. */
function Shown({ event, incident, onMore }: { event: BehaviorEvent; incident: Incident; onMore: () => void }) {
  const can = useCan()
  const around = isEnvironmental(event)
  const video = event.clip_id !== null && can('recordings.view')
  return (
    <div className="grid gap-4">
      {video ? (
        <EventVideo event={event} still />
      ) : around ? (
        <EventScene event={event} />
      ) : (
        <EventPhoto event={event} whole className="aspect-[3/4] w-full max-w-48 rounded-field" />
      )}
      <div>
        {incident.events > 1 && <h2 className="text-lg font-semibold">{event.title}</h2>}
        <p>{event.text}</p>
        <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <LevelLabel level={event.level} />
          <span className="text-soft tabular-nums">
            {timeWithSeconds(event.occurred_at)}, {sourceOf(event)}
          </span>
          {event.active && <span className="font-medium text-lens">em andamento</span>}
          {event.experimental && <ExperimentalBadge />}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button icon={ListTree} onClick={onMore}>
          Mais detalhes
        </Button>
        {event.camera_id && can('recordings.view') && (
          <Link to={replayLink(event.camera_id, Date.parse(event.occurred_at) - LEAD_MS)} className={action}>
            <History aria-hidden className="size-4" />
            Ver na gravação
          </Link>
        )}
        {event.camera_id && can('live.view') && (
          <Link to={`/cameras/${event.camera_id}`} className={action}>
            <Cctv aria-hidden className="size-4" />
            Ver ao vivo
          </Link>
        )}
      </div>
    </div>
  )
}

/** Tudo o que o incidente juntou, na ordem. Escolher um troca o vídeo. */
function Timeline({ events, shown, onShow }: { events: BehaviorEvent[]; shown: string; onShow: (id: string) => void }) {
  const [all, setAll] = useState(false)
  const visible = all ? events : events.slice(0, FIRST)
  return (
    <Panel title={`O que aconteceu: ${events.length} acontecimentos`}>
      <ol data-timeline className="-mx-2 grid gap-0.5">
        {visible.map((event) => (
          <li
            key={event.id}
            data-event={event.rule}
            className={cx('relative flex gap-3 rounded-field px-2 py-2', event.id === shown ? 'bg-lens-wash' : 'hover:bg-raised/60')}
          >
            <EventPhoto event={event} className="h-14 w-[2.6rem] shrink-0 rounded-[6px]" />
            <div className="min-w-0 flex-1">
              <h3 className="text-[0.95rem] leading-snug font-semibold">
                <button
                  type="button"
                  aria-pressed={event.id === shown}
                  onClick={() => onShow(event.id)}
                  className="text-left after:absolute after:inset-0 after:rounded-field"
                >
                  {event.title}
                </button>
              </h3>
              <p className="mt-0.5 flex flex-wrap gap-x-3 text-sm text-soft">
                <time dateTime={event.occurred_at} className="tabular-nums">
                  {timeWithSeconds(event.occurred_at)}
                </time>
                <span className="truncate">{sourceOf(event)}</span>
                {event.active && <span className="font-medium text-lens">em andamento</span>}
              </p>
            </div>
          </li>
        ))}
      </ol>
      {events.length > visible.length && (
        <Button small variant="ghost" className="mt-2" onClick={() => setAll(true)}>
          Mostrar os outros {events.length - visible.length}
        </Button>
      )}
    </Panel>
  )
}

function Places({ incident }: { incident: Incident }) {
  // O incidente guarda o nome de onde foi, mesmo depois que a câmera é apagada. Aí não há mais para onde ir.
  const cameras = useCameras().data ?? []
  return (
    <Panel title="Onde foi">
      <ul className="-my-1 grid">
        {incident.sources.map(({ kind, id, name }) => {
          const Icon = kind === 'camera' ? Cctv : AlarmSmoke
          return (
            <li key={`${kind}${id}${name}`} className="flex min-h-11 items-center gap-3">
              <Icon aria-hidden className="size-5 shrink-0 text-soft" />
              <span className="min-w-0 flex-1 truncate">{name}</span>
              {kind === 'camera' && cameras.some((camera) => camera.id === id) && (
                <Link to={`/cameras/${id}`} aria-label={`Ver ${name} ao vivo`} className="font-medium text-lens underline underline-offset-4">
                  Ao vivo
                </Link>
              )}
            </li>
          )
        })}
      </ul>
      {incident.keep_until && (
        <p className="mt-3 border-t border-line pt-3 text-sm text-soft">
          Este incidente e os vídeos dele ficam guardados até {shortDate(incident.keep_until)}.
        </p>
      )}
    </Panel>
  )
}

/** Quem foi avisado no celular. Só para quem cuida dos alertas, porque mostra o nome das pessoas. */
function Told({ incident }: { incident: Incident }) {
  return (
    <Panel
      title="Alertas enviados"
      actions={
        <Link to="/configuracoes/alertas" className="font-medium text-lens underline underline-offset-4">
          Ajustar
        </Link>
      }
    >
      <Messages filters={{ incident_id: incident.id }} empty={<p className="text-soft">Ninguém recebeu este incidente no celular.</p>} />
    </Panel>
  )
}

function Body({ incident }: { incident: IncidentDetail }) {
  const { timeline, lead } = incident
  // Fica no que estava à vista: trocar o vídeo sozinho, no meio, atrapalharia quem está olhando.
  const [shown, setShown] = useState(lead?.id ?? timeline[0]?.id)
  const [more, setMore] = useState(false)
  const can = useCan()
  const media = useRef<HTMLDivElement>(null)
  const event = timeline.find((item) => item.id === shown) ?? lead ?? timeline[0]
  const show = (id: string) => {
    setShown(id)
    media.current?.scrollIntoView({ block: 'nearest' })
  }
  return (
    <div className="grid gap-4">
      <Urgent incident={incident} />
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(20rem,1fr)] xl:gap-5">
        <div ref={media} className="grid scroll-mt-4 gap-4 xl:gap-5">
          <Panel>
            {event ? (
              <Shown event={event} incident={incident} onMore={() => setMore(true)} />
            ) : (
              <p className="text-soft">Os acontecimentos deste incidente já foram apagados pelo prazo de guarda.</p>
            )}
          </Panel>
          <ReviewPanel key={incident.id} incident={incident} />
        </div>
        <div className="grid gap-4 xl:gap-5">
          <Explanation incident={incident} />
          {timeline.length > 1 && event && <Timeline events={timeline} shown={event.id} onShow={show} />}
          <Places incident={incident} />
          {can('alerts.manage') && <Told incident={incident} />}
        </div>
      </div>
      {event && <EventDialog id={more ? event.id : null} known={event} onClose={() => setMore(false)} alone />}
    </div>
  )
}

/** Um incidente: o que foi visto, por que recebeu a nota e o que alguém concluiu. */
export function IncidentPage() {
  const { id = '' } = useParams()
  const { data: incident, error, refetch } = useIncident(id)
  if (error instanceof ApiError && [404, 422].includes(error.status))
    return (
      <Empty
        icon={Siren}
        title="Este incidente não existe mais"
        action={
          <Link to="/incidentes" className={action}>
            Ver os incidentes
          </Link>
        }
      >
        Incidentes são apagados depois do prazo de guarda.
      </Empty>
    )
  if (!incident) return error ? <LoadError error={error} retry={() => void refetch()} /> : <Loading />
  const { icon: Theme, label } = themes[incident.theme]
  return (
    <>
      <header className="mb-4 flex items-start gap-1">
        <Link
          to="/incidentes"
          aria-label="Voltar para os incidentes"
          className="-ml-2 inline-grid size-11 shrink-0 place-items-center rounded-field text-soft hover:bg-raised hover:text-ink"
        >
          <ArrowLeft aria-hidden className="size-5" />
        </Link>
        <div className="min-w-0 pt-1">
          <h1 className="text-2xl leading-tight font-bold tracking-tight sm:text-[1.75rem]">{incident.title}</h1>
          <p className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[0.95rem] text-soft">
            <span className="tabular-nums">{incidentPeriod(incident)}</span>
            {incident.open && <span className="font-medium text-lens">em andamento</span>}
            <span className="inline-flex items-center gap-1.5">
              <Theme aria-hidden className="size-4" />
              {label}
            </span>
            {incident.environment_name && <span>{incident.environment_name}</span>}
            {incident.is_simulation && <SimulationBadge />}
          </p>
        </div>
      </header>
      <Body key={incident.id} incident={incident} />
    </>
  )
}
