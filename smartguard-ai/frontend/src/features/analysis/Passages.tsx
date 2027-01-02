import { useQuery } from '@tanstack/react-query'
import { ArrowRight, Footprints, History } from 'lucide-react'
import { useId, useState } from 'react'
import { Link } from 'react-router-dom'
import { StillPhoto } from '@/components/still-photo'
import { Button, Checkbox, Dialog, Empty, LoadError, Loading, Notice } from '@/components/ui'
import { EventRows } from '@/features/behavior/RecentEvents'
import { KindIcon } from '@/features/zones/KindIcon'
import { ZoneLayer } from '@/features/zones/ZoneLayer'
import { api } from '@/lib/api'
import { useCameraNames, useCameras } from '@/lib/cameras'
import { directionText, groupOf, kindName, kindOf, speedText } from '@/lib/detection'
import { length, number, percent, shortDate, timeWithSeconds } from '@/lib/format'
import { replayLink } from '@/lib/recordings'
import { useCan } from '@/lib/session'
import type { ObjectGroup, Passage, PassageDetail, ZoneCrossing } from '@/lib/types'
import { usePages } from '@/lib/use-pages'
import { isLine, useZones, zoneKinds } from '@/lib/zones'

const photoOf = ({ id }: Passage) => `/api/v1/tracks/${id}/photo.jpg`
const secondsOf = (item: Passage) => (Date.parse(item.ended_at) - Date.parse(item.started_at)) / 1000
/** O vídeo abre um pouco antes, para a pessoa aparecer entrando. */
const LEAD_MS = 3000

function Direction({ heading }: { heading: number }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <ArrowRight aria-hidden className="size-4 shrink-0" style={{ transform: `rotate(${heading}deg)` }} />
      {directionText(heading)}
    </span>
  )
}

export function PassagePhoto({ item, className }: { item: Passage; className: string }) {
  return <StillPhoto src={item.photo ? photoOf(item) : null} icon={groupOf(kindOf(item.kind).group).icon} whole className={className} />
}

function Card({ item, camera, onOpen }: { item: Passage; camera: string; onOpen: () => void }) {
  const name = kindName(item.kind)
  const time = timeWithSeconds(item.started_at)
  return (
    <article className="relative flex min-w-0 flex-col overflow-hidden rounded-card border border-line bg-panel focus-within:border-lens hover:border-faint">
      <PassagePhoto item={item} className="aspect-[4/5] w-full" />
      <div className="grid gap-0.5 p-2.5 text-sm">
        <h3 className="flex flex-wrap items-baseline justify-between gap-x-2">
          <span className="text-[0.95rem] font-semibold">{name}</span>
          <time dateTime={item.started_at} className="text-soft tabular-nums">
            {time}
          </time>
        </h3>
        <p className="truncate" title={camera}>
          {camera}
        </p>
        <p className="text-soft">{item.active ? 'Em cena agora' : `À vista por ${length(secondsOf(item))}`}</p>
        {item.heading !== null && (
          <p className="text-soft">
            <Direction heading={item.heading} />
          </p>
        )}
      </div>
      <button type="button" onClick={onOpen} aria-label={`${name}, ${camera}, ${time}: ver detalhes`} className="absolute inset-0 rounded-card" />
    </article>
  )
}

/** Por onde o objeto passou, sobre a imagem atual da câmera, com o contorno das zonas que ele atravessou. */
function Path({ item, camera }: { item: PassageDetail; camera: string }) {
  const tip = useId()
  const main = useCameras().data?.find(({ id }) => id === item.camera_id)?.streams.main
  const zones = useZones(item.camera_id).data?.filter((zone) => item.zones.some(({ zone_id }) => zone_id === zone.id)) ?? []
  if (item.path.length < 2) return null
  const ratio = main ? main.width / main.height : 16 / 9
  const points = item.path.map(([, x, y, w, h]) => `${((x + w / 2) * 1000).toFixed(1)},${((y + h) * 1000).toFixed(1)}`)
  const [startX, startY] = points[0]!.split(',')
  return (
    <figure>
      {/* Mais baixa do que a tela, para a foto, os dados e o caminho caberem juntos. */}
      <div className="relative mx-auto overflow-hidden rounded-field bg-black" style={{ aspectRatio: ratio, width: `min(100%, ${(36 * ratio).toFixed(1)}dvh)` }}>
        <img src={`/api/v1/cameras/${item.camera_id}/snapshot.jpg?stream=sub`} alt={`Imagem atual de ${camera}`} className="absolute inset-0 size-full opacity-80" />
        <ZoneLayer zones={zones} ratio={ratio} names={false} />
        <svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden className="absolute inset-0 size-full">
          <defs>
            <marker id={tip} viewBox="0 0 10 10" refX="6" refY="5" markerWidth="5" markerHeight="5" orient="auto">
              <path d="M0 0 10 5 0 10Z" fill="#fff" stroke="rgb(0 0 0 / 0.6)" strokeWidth={0.8} />
            </marker>
          </defs>
          <polyline points={points.join(' ')} fill="none" stroke="rgb(0 0 0 / 0.6)" strokeWidth={6} strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
          <polyline points={points.join(' ')} fill="none" stroke="#fff" strokeWidth={3} strokeLinejoin="round" vectorEffect="non-scaling-stroke" markerEnd={`url(#${tip})`} />
          <line x1={startX} y1={startY} x2={startX} y2={startY} stroke="#fff" strokeWidth={14} strokeLinecap="round" vectorEffect="non-scaling-stroke" />
          <line x1={startX} y1={startY} x2={startX} y2={startY} stroke="#16191d" strokeWidth={7} strokeLinecap="round" vectorEffect="non-scaling-stroke" />
        </svg>
      </div>
      <figcaption className="mt-1.5 text-sm text-soft">Caminho percorrido, desenhado sobre a imagem atual da câmera. O círculo é o começo e a seta, o fim.</figcaption>
    </figure>
  )
}

/** Zonas em que o objeto esteve, na ordem, com o horário e quanto tempo ficou em cada uma. */
function Crossed({ zones }: { zones: ZoneCrossing[] }) {
  return (
    <section>
      <h3 className="font-semibold">Zonas por onde passou</h3>
      <ul className="divide-y divide-line">
        {zones.map(({ zone_id, name, kind, entered_at, left_at, side }) => (
          <li key={zone_id + entered_at} className="flex items-center gap-3 py-2">
            <KindIcon kind={kind} />
            <div className="min-w-0 flex-1">
              <p className="truncate">{name}</p>
              <p className="text-sm text-soft">{zoneKinds[kind].label}</p>
            </div>
            <p className="shrink-0 text-right tabular-nums">
              <time dateTime={entered_at}>{timeWithSeconds(entered_at)}</time>
              <span className="block text-sm text-soft">
                {isLine(kind) ? (side === 'ab' ? 'De A para B' : 'De B para A') : `por ${length((Date.parse(left_at) - Date.parse(entered_at)) / 1000)}`}
              </span>
            </p>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Details({ item, camera }: { item: Passage; camera: string }) {
  const can = useCan()
  const { data } = useQuery({
    queryKey: ['passage', item.id],
    queryFn: () => api.get<PassageDetail>(`/tracks/${item.id}`),
    staleTime: item.active ? 0 : Infinity,
  })
  const still = item.still_ms / 1000
  const rows: [string, React.ReactNode][] = [
    ['Quando', `${shortDate(item.started_at)} ${timeWithSeconds(item.started_at)}`],
    ['À vista por', item.active ? 'Ainda em cena' : length(secondsOf(item))],
    ...(still >= 5 ? ([[kindOf(item.kind).she ? 'Parada por' : 'Parado por', length(still)]] as [string, string][]) : []),
    ...(item.heading !== null ? ([['Direção', <Direction key="d" heading={item.heading} />]] as [string, React.ReactNode][]) : []),
    ...(item.distance >= 1 ? ([['Distância percorrida', `cerca de ${number(item.distance)} m`]] as [string, string][]) : []),
    ...(item.top_speed >= 0.3 ? ([['Velocidade máxima', `cerca de ${speedText(item.top_speed)}`]] as [string, string][]) : []),
    ['Certeza da IA', percent(item.score * 100)],
  ]
  return (
    <div className="grid gap-5">
      <div className="grid items-start gap-4 sm:grid-cols-[minmax(0,13rem)_minmax(0,1fr)]">
        <PassagePhoto item={item} className="max-h-72 min-h-40 w-full rounded-field bg-black" />
        <dl className="grid grid-cols-2 gap-3">
          {rows.map(([label, value]) => (
            <div key={label}>
              <dt className="text-sm text-soft">{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      </div>
      {data && <Path item={data} camera={camera} />}
      {data && data.zones.length > 0 && <Crossed zones={data.zones} />}
      {data && data.events.length > 0 && (
        <section>
          <h3 className="mb-3 font-semibold">O que o sistema percebeu</h3>
          <EventRows items={data.events} camera={false} />
        </section>
      )}
      {can('recordings.view') && (
        <div className="flex justify-end">
          <Link
            to={replayLink(item.camera_id, Date.parse(item.started_at) - LEAD_MS)}
            className="inline-flex min-h-11 items-center gap-2 rounded-field bg-lens px-4 text-[0.95rem] font-semibold text-lens-ink hover:brightness-110"
          >
            <History aria-hidden className="size-4" />
            Ver na gravação
          </Link>
        </div>
      )}
    </div>
  )
}

/** Tudo sobre uma passagem. Fechado enquanto nenhuma foi escolhida. */
export function PassageDialog({ item, camera, onClose }: { item: Passage | null; camera: string; onClose: () => void }) {
  return (
    <Dialog open={item !== null} onClose={onClose} title={item ? kindName(item.kind) : ''} description={item && camera} wide>
      {item && <Details item={item} camera={camera} />}
    </Dialog>
  )
}

/** Histórico do que passou, do mais novo para o mais antigo. */
export function Passages({ cameraId, group, from, to }: { cameraId: string; group: ObjectGroup; from: number; to: number }) {
  const names = useCameraNames()
  const [parked, setParked] = useState(false)
  const [open, setOpen] = useState<Passage | null>(null)
  const list = usePages<Passage>(
    ['passages'],
    '/tracks',
    {
      camera_id: cameraId, group, since: new Date(from).toISOString(), until: new Date(to).toISOString(), parked: parked || undefined, limit: 24,
    },
    to > Date.now() ? 20_000 : undefined,
  )
  const nameOf = (item: Passage) => names.get(item.camera_id) ?? 'Câmera excluída'
  return (
    <>
      {group !== 'person' && (
        <div className="mb-2">
          <Checkbox label="Mostrar também o que ficou parado" checked={parked} onChange={(event) => setParked(event.target.checked)} />
        </div>
      )}
      {list.isPending ? (
        <Loading />
      ) : list.error && !list.items.length ? (
        <LoadError error={list.error} retry={() => void list.refetch()} />
      ) : list.items.length === 0 ? (
        <Empty icon={Footprints} title="Nenhuma passagem neste período">
          As fotos e os trajetos ficam guardados pelo prazo escolhido em Configurações, Inteligência artificial.
        </Empty>
      ) : (
        <>
          {list.error && <Notice tone="attention" title="A lista pode estar desatualizada">{list.error.message}</Notice>}
          <div data-passages className="grid grid-cols-[repeat(auto-fill,minmax(min(46%,9.5rem),1fr))] gap-3">
            {list.items.map((item) => (
              <Card key={item.id} item={item} camera={nameOf(item)} onOpen={() => setOpen(item)} />
            ))}
          </div>
          {list.hasNextPage && (
            <div className="mt-5 flex justify-center">
              <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
                Carregar mais
              </Button>
            </div>
          )}
        </>
      )}
      <PassageDialog item={open} camera={open ? nameOf(open) : ''} onClose={() => setOpen(null)} />
    </>
  )
}
