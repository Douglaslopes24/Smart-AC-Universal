import { useMutation, useQuery } from '@tanstack/react-query'
import {
  ArrowLeft, Bookmark, Camera as CameraIcon, History, Maximize, Minimize, ScanSearch, SlidersHorizontal, Volume2, VolumeX,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Button, Empty, IconButton, LoadError, Loading, Panel, useToast } from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import { useCameras, useEnvironments } from '@/lib/cameras'
import { cx } from '@/lib/cx'
import { useDetection } from '@/lib/detection'
import { dateTime } from '@/lib/format'
import { useFullscreen } from '@/lib/fullscreen'
import { takePhoto } from '@/lib/photo'
import { replayLink, useRecordingStatus } from '@/lib/recordings'
import { useCan } from '@/lib/session'
import type { Camera, CameraStatusEvent, Clip, Page, RecordingStatus, StreamKind } from '@/lib/types'
import { RecordingLabel } from '../recordings/RecordingLabel'
import { CameraStatusLabel, describeStream, SimulationBadge } from './camera-status'
import { LiveVideo } from './LiveVideo'
import { NowPanel } from './NowPanel'
import { TrackOverlay } from './TrackOverlay'

const BOXES_KEY = 'sg-caixas'

const quality: { value: StreamKind; label: string }[] = [
  { value: 'main', label: 'Melhor imagem' },
  { value: 'sub', label: 'Menos dados' },
]

function Details({ camera, place, recording }: { camera: Camera; place?: string; recording?: RecordingStatus }) {
  const { status } = camera
  const rows: [string, string][] = [
    ['Ambiente', place ?? 'Sem ambiente'],
    ...(camera.channel ? ([['Canal do gravador', String(camera.channel)]] as [string, string][]) : []),
    ...(camera.manufacturer ? ([['Equipamento', [camera.manufacturer, camera.model].filter(Boolean).join(' ')]] as [string, string][]) : []),
    ...(camera.streams.main ? ([['Imagem principal', describeStream(camera.streams.main)]] as [string, string][]) : []),
    ...(camera.streams.sub ? ([['Imagem secundária', describeStream(camera.streams.sub)]] as [string, string][]) : []),
  ]
  return (
    <Panel title="Situação" actions={<CameraStatusLabel state={status.status} />}>
      {status.since && (
        <p className="mb-3 text-sm text-soft">
          {status.status === 'online' ? 'Sem interrupção' : 'Sem imagem'} desde {dateTime(status.since)}.{' '}
          {status.reason}
        </p>
      )}
      {camera.enabled && recording && (
        <p className="mb-3">
          <RecordingLabel status={recording} />
        </p>
      )}
      <dl className="grid gap-3 text-[0.95rem]">
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt className="text-sm text-soft">{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {!camera.streams.main && camera.enabled && (
        <p className="mt-3 text-sm text-soft">A resolução e os quadros por segundo aparecem depois da primeira medição.</p>
      )}
    </Panel>
  )
}

function ConnectionHistory({ id }: { id: string }) {
  const { data } = useQuery({
    queryKey: ['camera-events', id],
    queryFn: () => api.get<Page<CameraStatusEvent>>(`/cameras/${id}/events`, { limit: 12 }),
  })
  if (!data?.items.length) return null
  return (
    <Panel title="Conexão" description="Quando a câmera caiu e quando voltou.">
      <ul className="-my-1 divide-y divide-line">
        {data.items.map((event) => (
          <li key={event.id} className="py-2.5">
            <div className="flex items-center justify-between gap-3">
              <CameraStatusLabel state={event.status} />
              <time dateTime={event.at} className="text-sm text-soft">
                {dateTime(event.at)}
              </time>
            </div>
            {event.reason && <p className="mt-0.5 text-sm text-soft">{event.reason}</p>}
          </li>
        ))}
      </ul>
    </Panel>
  )
}

export function CameraPage() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const can = useCan()
  const toast = useToast()
  const cameras = useCameras()
  const environments = useEnvironments()
  const stage = useRef<HTMLDivElement>(null)
  const video = useRef<HTMLVideoElement>(null)
  const fullscreen = useFullscreen(stage, video)
  const [stream, setStream] = useState<StreamKind>('main')
  const [hasAudio, setHasAudio] = useState(false)
  const [muted, setMuted] = useState(true)
  const camera = cameras.data?.find((item) => item.id === id)
  const recording = useRecordingStatus().of(id)
  const analysis = useDetection().of(id)
  const [boxes, setBoxes] = useState(() => localStorage.getItem(BOXES_KEY) !== 'nao')
  const moment = useMutation({
    mutationFn: () => api.post<Clip>('/clips', { camera_id: id, at: new Date().toISOString() }),
    onSuccess: (clip) => {
      const wait = Math.ceil((Date.parse(clip.ended_at) - Date.now()) / 1000) + 10
      toast(`Momento salvo. O vídeo fica pronto em cerca de ${wait} segundos, em Gravações.`)
    },
    onError: (error) => toast(errorMessage(error), 'critical'),
  })

  useEffect(() => {
    setHasAudio(false)
    setMuted(true)
  }, [id])

  if (cameras.isPending) return <Loading />
  if (!cameras.data) return <LoadError error={cameras.error} retry={() => void cameras.refetch()} />
  if (!camera)
    return (
      <Empty icon={CameraIcon} title="Esta câmera não existe mais" action={<Link to="/cameras">Ver todas as câmeras</Link>} />
    )
  const place = environments.data?.find((item) => item.id === camera.environment_id)?.name
  const analysed = camera.enabled && analysis !== undefined && analysis.state !== 'off'
  const toggleBoxes = () => {
    localStorage.setItem(BOXES_KEY, boxes ? 'nao' : 'sim')
    setBoxes(!boxes)
  }

  return (
    <>
      <header className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-2">
        <Link
          to="/cameras"
          aria-label="Voltar para todas as câmeras"
          className="-ml-2 inline-grid size-11 place-items-center rounded-field text-soft hover:bg-raised hover:text-ink"
        >
          <ArrowLeft aria-hidden className="size-5" />
        </Link>
        <h1 className="min-w-0 text-2xl font-bold tracking-tight">{camera.name}</h1>
        {camera.is_simulation && <SimulationBadge />}
        {cameras.data.length > 1 && (
          <select
            aria-label="Trocar de câmera"
            value={camera.id}
            onChange={(event) => void navigate(`/cameras/${event.target.value}`)}
            className="ml-auto min-h-11 max-w-full rounded-field border border-line bg-deep px-3 text-base"
          >
            {cameras.data.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        )}
      </header>

      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_21rem] xl:gap-5">
        <div className="min-w-0">
          <div ref={stage} className="relative overflow-hidden rounded-card border border-line bg-black">
            <LiveVideo
              key={camera.id}
              camera={camera}
              stream={stream}
              muted={muted}
              videoRef={video}
              onAudio={setHasAudio}
              className={fullscreen.active ? 'h-dvh' : 'aspect-video max-h-[78dvh] w-full'}
            />
            {analysed && boxes && <TrackOverlay key={`caixas-${camera.id}`} cameraId={camera.id} video={video} />}
            {fullscreen.active && (
              <Button icon={Minimize} small onClick={fullscreen.toggle} className="absolute top-3 right-3 opacity-60 hover:opacity-100">
                Sair da tela cheia
              </Button>
            )}
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {camera.has_sub && (
              <div role="group" aria-label="Qualidade" className="flex rounded-field border border-line p-0.5">
                {quality.map(({ value, label }) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={stream === value}
                    onClick={() => setStream(value)}
                    className={cx(
                      'min-h-10 rounded-[6px] px-3 text-sm font-medium',
                      stream === value ? 'bg-lens-wash text-ink' : 'text-soft hover:text-ink',
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>
            )}
            <div className="ml-auto flex flex-wrap gap-2">
              {analysed && (
                <Button icon={ScanSearch} aria-pressed={boxes} onClick={toggleBoxes}>
                  {boxes ? 'Esconder detecções' : 'Mostrar detecções'}
                </Button>
              )}
              {hasAudio && (
                <Button icon={muted ? VolumeX : Volume2} aria-pressed={!muted} onClick={() => setMuted((value) => !value)}>
                  {muted ? 'Ouvir' : 'Silenciar'}
                </Button>
              )}
              <IconButton
                label="Tirar foto"
                icon={CameraIcon}
                onClick={() => {
                  if (!takePhoto(video.current, camera.name)) toast('Espere a imagem aparecer para tirar a foto.', 'attention')
                }}
              />
              {fullscreen.supported && <IconButton label="Tela cheia" icon={Maximize} onClick={fullscreen.toggle} />}
              {can('recordings.export') && recording && recording.state !== 'off' && (
                <Button icon={Bookmark} busy={moment.isPending} onClick={() => moment.mutate()}>
                  Salvar momento
                </Button>
              )}
              {can('recordings.view') && (
                <Button icon={History} onClick={() => void navigate(replayLink(camera.id))}>
                  Gravações
                </Button>
              )}
              {can('cameras.manage') && (
                <Button icon={SlidersHorizontal} onClick={() => void navigate(`/configuracoes/cameras/${camera.id}`)}>
                  Configurar
                </Button>
              )}
            </div>
          </div>
        </div>
        <div className="grid gap-4">
          {camera.enabled && <NowPanel cameraId={camera.id} />}
          <Details camera={camera} place={place} recording={recording} />
          <ConnectionHistory id={camera.id} />
        </div>
      </div>
    </>
  )
}
