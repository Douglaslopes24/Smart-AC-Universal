import { useQuery, useQueryClient } from '@tanstack/react-query'
import { History, MapPinned, SlidersHorizontal } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Button, Dialog, LoadError, Loading, Notice } from '@/components/ui'
import { api, ApiError } from '@/lib/api'
import { EVENT, levels, stages } from '@/lib/behavior'
import { length, number, timeWithSeconds } from '@/lib/format'
import { useLive } from '@/lib/realtime'
import { CLIPS_KEY, replayLink } from '@/lib/recordings'
import { overtake } from '@/lib/refresh'
import { useCan } from '@/lib/session'
import type { BehaviorEvent, BehaviorNews, Clip } from '@/lib/types'
import { zoneKinds } from '@/lib/zones'
import { SimulationBadge } from '../cameras/camera-status'
import { ClipProgress } from '../recordings/clip-look'
import { ClipVideo } from '../recordings/ClipVideo'
import { EventPhoto, ExperimentalBadge, LevelLabel } from './event-look'
import { eventTime } from './EventRow'

/** A gravação abre um pouco antes, para dar tempo de ver como começou. */
const LEAD_MS = 5000
const PREPARING_MS = 3000

/** Vídeo do momento. Ele fica pronto alguns segundos depois do fim da margem configurada. */
function Video({ event }: { event: BehaviorEvent }) {
  const { data: clip, error, refetch } = useQuery({
    queryKey: [...CLIPS_KEY, 'um', event.clip_id],
    queryFn: () => api.get<Clip>(`/clips/${event.clip_id}`),
    refetchInterval: ({ state }) => (state.data && ['ready', 'failed'].includes(state.data.status) ? false : PREPARING_MS),
  })
  if (error instanceof ApiError && error.status === 404) return <p className="text-sm text-soft">O vídeo deste acontecimento já foi apagado.</p>
  if (error) return <LoadError error={error} retry={() => void refetch()} />
  if (!clip) return <Loading />
  if (clip.status === 'ready') return <ClipVideo key={clip.id} clip={clip} at={event.occurred_at} />
  return (
    <div className="grid gap-2 rounded-field bg-deep p-4">
      <ClipProgress status={clip.status} error={clip.error} />
      {clip.status !== 'failed' && <p className="text-sm text-soft">O vídeo inclui o que vem depois do acontecimento. Ele aparece aqui quando ficar pronto.</p>}
    </div>
  )
}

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

function Body({ event, onReplay }: { event: BehaviorEvent; onReplay?: (at: number) => void }) {
  const can = useCan()
  const replayAt = Date.parse(event.occurred_at) - LEAD_MS
  const { details, stage, level, zone_id, zone_kind, zone_name, camera_id } = event
  const seconds = (Date.parse(event.ended_at) - Date.parse(event.started_at)) / 1000
  const video = event.clip_id !== null && can('recordings.view')
  return (
    <div className="grid gap-5">
      {event.experimental && (
        <Notice tone="attention" title="Resultado experimental">
          Este reconhecimento ainda não foi validado o bastante. Confira a imagem antes de agir.
        </Notice>
      )}
      {video && <Video event={event} />}
      <div className="grid grid-cols-[minmax(0,6.5rem)_minmax(0,1fr)] items-start gap-4 sm:grid-cols-[minmax(0,9rem)_minmax(0,1fr)]">
        <EventPhoto event={event} whole className="aspect-[3/4] w-full rounded-field" />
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
        <Fact label="Situação" hint={stages[stage].hint}>
          {stages[stage].label}
        </Fact>
        <Fact label="Nível" hint={levels[level].hint}>
          {levels[level].label}
        </Fact>
        <Fact label="Duração">{event.active ? 'Em andamento' : length(seconds)}</Fact>
        {zone_name && <Fact label={zone_kind ? zoneKinds[zone_kind].label : 'Zona'}>{zone_name}</Fact>}
      </dl>
      {details.passes && details.passes.length > 1 && <Passes event={event} passes={details.passes} />}
      {camera_id && (
        <div className="flex flex-wrap justify-end gap-2">
          {zone_id && can('zones.manage') && (
            <Link to={`/cameras/${camera_id}/zonas?zona=${zone_id}`} className={action}>
              <MapPinned aria-hidden className="size-4" />
              Ajustar a zona
            </Link>
          )}
          {!zone_id && can('cameras.manage') && (
            <Link to={`/configuracoes/cameras/${camera_id}`} className={action}>
              <SlidersHorizontal aria-hidden className="size-4" />
              Ajustar a câmera
            </Link>
          )}
          {can('recordings.view') &&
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
 */
export function EventDialog({
  id,
  known,
  onClose,
  onReplay,
}: {
  id: string | null
  known?: BehaviorEvent
  onClose: () => void
  onReplay?: (at: number) => void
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
      description={event && `${event.camera_name}, ${eventTime(event.occurred_at)}`}
      wide
    >
      {event && !gone ? (
        <Body event={event} onReplay={onReplay} />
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
