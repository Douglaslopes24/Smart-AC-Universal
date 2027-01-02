import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AlarmSmoke, History, MapPinned, Siren, SlidersHorizontal } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Button, Dialog, LoadError, Loading, Notice } from '@/components/ui'
import { api, ApiError } from '@/lib/api'
import { environmentStages, EVENT, levels, stages } from '@/lib/behavior'
import { isBurning, isEnvironmental } from '@/lib/environment'
import { length, number, timeWithSeconds } from '@/lib/format'
import { incidentLink } from '@/lib/incidents'
import { useLive } from '@/lib/realtime'
import { replayLink } from '@/lib/recordings'
import { overtake } from '@/lib/refresh'
import { useCan } from '@/lib/session'
import type { BehaviorEvent, BehaviorNews } from '@/lib/types'
import { zoneKinds } from '@/lib/zones'
import { SimulationBadge } from '../cameras/camera-status'
import { EventPhoto, ExperimentalBadge, LevelLabel, sourceOf } from './event-look'
import { EventScene, EventVideo } from './EventMedia'
import { eventTime } from './EventRow'

/** A gravação abre um pouco antes, para dar tempo de ver como começou. */
const LEAD_MS = 5000
/** Fotos de cada passagem, lado a lado: só quem olha pode dizer se é a mesma pessoa. */
function Passes({ event, passes }: { event: BehaviorEvent; passes: [string, number][] }) {
  return (
    <section>
      <h3 className="mb-2 font-semibold">As passagens</h3>
      <ol className="grid grid-cols-[repeat(auto-fill,minmax(5.5rem,1fr))] gap-2">
        {passes.map(([id, at], index) => (
          <li key={id + at}>
            <EventPhoto event={event} pass={index} whole className="aspect-[3/4] w-full rounded-field" />
            <p className="mt-1 text-center text-sm text-soft tabular-nums">{timeWithSeconds(new Date(at).toISOString())}</p>
          </li>
        ))}
      </ol>
      {!event.details.in_sight && (
        <p className="mt-2 text-sm text-soft">
          O sistema comparou as cores das roupas, e não os rostos. Compare as fotos antes de concluir que é a mesma pessoa.
        </p>
      )}
    </section>
  )
}

function Fact({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <div>
      <dt className="text-sm text-soft">{label}</dt>
      <dd>{children}</dd>
      {hint && <dd className="text-sm text-soft">{hint}</dd>}
    </div>
  )
}

const action = 'inline-flex min-h-11 items-center gap-2 rounded-field border border-line bg-raised px-4 text-[0.95rem] font-semibold hover:border-faint'

function Body({ event, onReplay, alone }: { event: BehaviorEvent; onReplay?: (at: number) => void; alone?: boolean }) {
  const can = useCan()
  const replayAt = Date.parse(event.occurred_at) - LEAD_MS
  const { details, stage, level, zone_id, zone_kind, zone_name, camera_id, sensor_name } = event
  const around = isEnvironmental(event)
  const situation = (around ? environmentStages : stages)[stage]
  const seconds = (Date.parse(event.ended_at) - Date.parse(event.started_at)) / 1000
  const video = event.clip_id !== null && can('recordings.view')
  const incident = alone ? null : event.incident_id
  return (
    <div className="grid gap-5">
      {event.experimental && (
        <Notice tone="attention" title="Resultado experimental">
          Este reconhecimento ainda não foi validado o bastante. Confira a imagem antes de agir.
        </Notice>
      )}
      {event.active && isBurning(event) && (
        <Notice tone="critical" title="Confira agora">
          Se houver fogo, fumaça ou gás, saia do local e ligue 193, o número dos bombeiros.
        </Notice>
      )}
      {around && <EventScene event={event} />}
      {video && <EventVideo event={event} />}
      <div className={around ? undefined : 'grid grid-cols-[minmax(0,6.5rem)_minmax(0,1fr)] items-start gap-4 sm:grid-cols-[minmax(0,9rem)_minmax(0,1fr)]'}>
        {!around && <EventPhoto event={event} whole className="aspect-[3/4] w-full rounded-field" />}
        <div className="grid gap-3">
          <p>{event.text}</p>
          <p className="flex flex-wrap items-center gap-2">
            <LevelLabel level={level} />
            {event.experimental && <ExperimentalBadge />}
            {event.is_simulation && <SimulationBadge />}
          </p>
          {typeof details.speed === 'number' && typeof details.limit === 'number' && (
            <p className="text-sm text-soft">Corrida conta a partir de {number(details.limit * 3.6)} km/h. As velocidades são aproximadas.</p>
          )}
        </div>
      </div>
      <dl className="grid gap-4 sm:grid-cols-2">
        {/* Um sensor não suspeita: ele acionou ou não. */}
        {!(around && sensor_name) && (
          <Fact label="Situação" hint={situation.hint}>
            {situation.label}
          </Fact>
        )}
        <Fact label="Nível" hint={levels[level].hint}>
          {levels[level].label}
        </Fact>
        <Fact label="Duração">{event.active ? 'Em andamento' : length(seconds)}</Fact>
        {zone_name && <Fact label={zone_kind ? zoneKinds[zone_kind].label : 'Zona'}>{zone_name}</Fact>}
        {around && event.environment_name && <Fact label="Ambiente">{event.environment_name}</Fact>}
      </dl>
      {around && !sensor_name && (
        <p className="text-sm text-soft">A câmera ajuda a perceber mais cedo, mas não substitui um detector certificado.</p>
      )}
      {details.passes && details.passes.length > 1 && <Passes event={event} passes={details.passes} />}
      {(camera_id || sensor_name || incident) && (
        <div className="flex flex-wrap justify-end gap-2">
          {incident && (
            <Link to={incidentLink(incident)} className={action}>
              <Siren aria-hidden className="size-4" />
              Ver o incidente
            </Link>
          )}
          {sensor_name && can('settings.manage') && (
            <Link to="/configuracoes/ambiente" className={action}>
              <AlarmSmoke aria-hidden className="size-4" />
              Ver os sensores
            </Link>
          )}
          {zone_id && can('zones.manage') && (
            <Link to={`/cameras/${camera_id}/zonas?zona=${zone_id}`} className={action}>
              <MapPinned aria-hidden className="size-4" />
              Ajustar a zona
            </Link>
          )}
          {camera_id && !sensor_name && !zone_id && can('cameras.manage') && (
            <Link to={`/configuracoes/cameras/${camera_id}`} className={action}>
              <SlidersHorizontal aria-hidden className="size-4" />
              Ajustar a câmera
            </Link>
          )}
          {camera_id &&
            can('recordings.view') &&
            (onReplay ? (
              <Button variant="primary" icon={History} onClick={() => onReplay(replayAt)}>
                Ver na gravação
              </Button>
            ) : (
              <Link
                to={replayLink(camera_id, replayAt)}
                className="inline-flex min-h-11 items-center gap-2 rounded-field bg-lens px-4 text-[0.95rem] font-semibold text-lens-ink hover:brightness-110"
              >
                <History aria-hidden className="size-4" />
                Ver na gravação
              </Link>
            ))}
        </div>
      )}
    </div>
  )
}

/**
 * Tudo o que se sabe de um acontecimento. Aberto, ele acompanha o que muda.
 * ``onReplay`` é para a própria página de gravações: lá o vídeo só precisa ir até o instante.
 * ``alone`` é para a página do incidente, que não precisa de um caminho até ela mesma.
 */
export function EventDialog({
  id,
  known,
  onClose,
  onReplay,
  alone,
}: {
  id: string | null
  known?: BehaviorEvent
  onClose: () => void
  onReplay?: (at: number) => void
  alone?: boolean
}) {
  const client = useQueryClient()
  const key = ['behavior-event', id]
  const { data: event, error, refetch } = useQuery({
    queryKey: key,
    queryFn: () => api.get<BehaviorEvent>(`/behavior/events/${id}`),
    enabled: id !== null,
    placeholderData: known,
  })
  useLive<BehaviorNews>(EVENT, (news) => {
    if (news.event.id !== id) return
    client.setQueryData(key, news.event)
    void overtake(client, key)
  })
  const gone = error instanceof ApiError && error.status === 404
  return (
    <Dialog
      open={id !== null}
      onClose={onClose}
      title={event?.title ?? 'Acontecimento'}
      description={event && `${sourceOf(event)}, ${eventTime(event.occurred_at)}`}
      wide
    >
      {event && !gone ? (
        <Body event={event} onReplay={onReplay} alone={alone} />
      ) : gone ? (
        <p className="text-soft">Este acontecimento já foi apagado pelo prazo de guarda.</p>
      ) : error ? (
        <LoadError error={error} retry={() => void refetch()} />
      ) : (
        <Loading />
      )}
    </Dialog>
  )
}
