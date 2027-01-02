import { Cctv, Maximize, Minimize } from 'lucide-react'
import { useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Button, Empty, LoadError, Loading, PageHeader, Status, toneIcon, toneText } from '@/components/ui'
import { FullscreenNotices } from '@/layout/Notices'
import { levels, LEVELS } from '@/lib/behavior'
import { countByState, groupCameras, useCameras, useEnvironments } from '@/lib/cameras'
import { cx } from '@/lib/cx'
import { describeCounts, groups, sumGroup, useDetection } from '@/lib/detection'
import { useFullscreen } from '@/lib/fullscreen'
import { incidentLink, isDismissed, useIncidents } from '@/lib/incidents'
import { useCan } from '@/lib/session'
import type { Camera, Counts, Incident, Level, StreamKind } from '@/lib/types'
import { AddCameraLink } from './AddCameraLink'
import { SimulationBadge } from './camera-status'
import { LiveVideo } from './LiveVideo'

const COLUMNS_KEY = 'sg-colunas'
const ALL = 'todas'
const NONE = 'sem-ambiente'

/** A moldura da câmera em que algo acontece, mais grossa quanto mais sério. */
const frames: Record<Level, string> = {
  info: 'border-info',
  attention: 'border-attention',
  suspect: 'border-suspect ring-2 ring-suspect',
  critical: 'border-critical ring-3 ring-critical',
}

/** O incidente mais sério em andamento em cada câmera. Os que alguém já descartou não contam. */
function worstByCamera(incidents: Incident[]): Map<string, Incident> {
  const found = new Map<string, Incident>()
  for (const incident of incidents.toSorted((a, b) => LEVELS.indexOf(a.level) - LEVELS.indexOf(b.level)))
    if (incident.open && !isDismissed(incident)) for (const id of incident.camera_ids) found.set(id, incident)
  return found
}

/** Quantas pessoas e veículos há agora na imagem. */
function Seen({ counts }: { counts: Counts }) {
  const shown = groups.map(({ key, icon }) => ({ key, icon, count: sumGroup(counts, key) })).filter(({ count }) => count > 0)
  if (!shown.length) return null
  return (
    <p className="pointer-events-none absolute top-2 left-2 flex gap-2.5 rounded-full bg-black/70 px-2.5 py-1 text-sm font-semibold text-white">
      <span className="sr-only">{describeCounts(counts)}</span>
      {shown.map(({ key, icon: Icon, count }) => (
        <span key={key} aria-hidden className="flex items-center gap-1 tabular-nums">
          <Icon className="size-4" />
          {count}
        </span>
      ))}
    </p>
  )
}

/** O que acontece agora na câmera. Leva direto ao incidente, e não à câmera. */
function Happening({ incident }: { incident: Incident }) {
  const { label, tone } = levels[incident.level]
  const Icon = toneIcon[tone]
  return (
    <Link
      to={incidentLink(incident.id)}
      title={incident.title}
      className="on-video absolute top-2 right-2 z-10 flex items-center gap-1.5 rounded-full bg-black/80 px-2.5 py-1 text-sm font-semibold text-white hover:underline"
    >
      <Icon aria-hidden className={cx('size-4', toneText[tone])} />
      {label}
      <span className="sr-only">: {incident.title}</span>
    </Link>
  )
}

interface TileProps {
  camera: Camera
  place?: string
  stream: StreamKind
  counts?: Counts
  /** O incidente mais sério em andamento nesta câmera. */
  incident?: Incident
}

function Tile({ camera, place, stream, counts, incident }: TileProps) {
  return (
    <article
      data-happening={incident?.level}
      className={cx('relative min-h-0 overflow-hidden rounded-card border bg-black focus-within:border-lens', incident ? frames[incident.level] : 'border-line')}
    >
      <LiveVideo camera={camera} stream={stream} small className="aspect-video h-full w-full" />
      <div className="pointer-events-none absolute inset-x-0 bottom-0 flex items-end justify-between gap-2 bg-gradient-to-t from-black/85 to-transparent px-3 pt-8 pb-2 text-white">
        <p className="min-w-0 leading-tight">
          <span className="block truncate font-semibold">{camera.name}</span>
          {place && <span className="block truncate text-sm text-white/80">{place}</span>}
        </p>
        {camera.is_simulation && <SimulationBadge className="shrink-0" />}
      </div>
      {counts && camera.status.status === 'online' && <Seen counts={counts} />}
      <Link to={`/cameras/${camera.id}`} className="absolute inset-0" aria-label={`Abrir ${camera.name}`} />
      {incident && <Happening incident={incident} />}
    </article>
  )
}

/** Colunas que mostram todas as câmeras sem rolagem em uma tela larga. */
const wallColumns = (count: number) => Math.max(1, Math.ceil(Math.sqrt(count)))

export function CamerasPage() {
  const can = useCan()
  const cameras = useCameras()
  const environments = useEnvironments()
  const detection = useDetection()
  const open = useIncidents({ open: true, limit: 50 }, can('incidents.view'))
  const happening = useMemo(() => worstByCamera(open.items), [open.items])
  const [params, setParams] = useSearchParams()
  const [columns, setColumns] = useState(() => localStorage.getItem(COLUMNS_KEY) ?? 'auto')
  const wall = useRef<HTMLDivElement>(null)
  const fullscreen = useFullscreen(wall)

  const enabled = useMemo(() => cameras.data?.filter((camera) => camera.enabled) ?? [], [cameras.data])
  const groups = useMemo(() => groupCameras(enabled, environments.data ?? []), [enabled, environments.data])
  const selected = params.get('ambiente') ?? ALL
  const shown = useMemo(() => {
    const chosen = groups.filter((group) => selected === ALL || (group.environment?.id ?? NONE) === selected)
    return (chosen.length ? chosen : groups).flatMap((group) =>
      group.cameras.map((camera) => ({ camera, place: group.environment?.name })),
    )
  }, [groups, selected])

  if (cameras.isPending) return <Loading />
  if (!cameras.data) return <LoadError error={cameras.error} retry={() => void cameras.refetch()} />

  const count = countByState(cameras.data)
  const manage = can('cameras.manage')
  const filters = groups.map(({ environment }) => ({ value: environment?.id ?? NONE, label: environment?.name ?? 'Sem ambiente' }))
  const chooseColumns = (value: string) => {
    localStorage.setItem(COLUMNS_KEY, value)
    setColumns(value)
  }
  const template = fullscreen.active
    ? `repeat(${wallColumns(shown.length)}, minmax(0, 1fr))`
    : columns === 'auto'
      ? 'repeat(auto-fill, minmax(min(100%, 21rem), 1fr))'
      : `repeat(${columns}, minmax(0, 1fr))`

  return (
    <>
      <PageHeader
        title="Câmeras"
        description={
          count.total > 0 && (
            <span className="flex flex-wrap gap-x-4 gap-y-1">
              <Status tone="ok">{count.online === 1 ? '1 no ar' : `${count.online} no ar`}</Status>
              {count.offline > 0 && <Status tone="critical">{count.offline} fora do ar</Status>}
            </span>
          )
        }
        actions={
          enabled.length > 0 && (
            <>
              <label className="flex items-center gap-2 text-sm text-soft">
                Colunas
                <select
                  value={columns}
                  onChange={(event) => chooseColumns(event.target.value)}
                  className="min-h-11 rounded-field border border-line bg-deep px-2 text-base text-ink"
                >
                  <option value="auto">Automático</option>
                  {[1, 2, 3, 4, 6].map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              </label>
              {fullscreen.supported && (
                <Button icon={Maximize} onClick={fullscreen.toggle}>
                  Tela cheia
                </Button>
              )}
              {manage && <AddCameraLink />}
            </>
          )
        }
      />
      {enabled.length === 0 ? (
        <div className="rounded-card border border-line bg-panel">
          <Empty
            icon={Cctv}
            title={cameras.data.length ? 'Todas as câmeras estão desativadas' : 'Nenhuma câmera cadastrada'}
            action={manage && <AddCameraLink />}
          >
            {manage
              ? 'O sistema procura câmeras e gravadores na rede, ou você informa o endereço.'
              : 'Quem administra o sistema precisa cadastrar as câmeras.'}
          </Empty>
        </div>
      ) : (
        <>
          {filters.length > 1 && (
            <div role="group" aria-label="Ambiente" className="-mx-4 mb-4 flex gap-2 overflow-x-auto px-4 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:px-0">
              {[{ value: ALL, label: 'Todas' }, ...filters].map(({ value, label }) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={selected === value}
                  onClick={() => setParams(value === ALL ? {} : { ambiente: value }, { replace: true })}
                  className={cx(
                    'min-h-10 shrink-0 rounded-full border px-4 text-sm font-medium',
                    selected === value ? 'border-lens bg-lens-wash text-ink' : 'border-line text-soft hover:border-faint hover:text-ink',
                  )}
                >
                  {label}
                </button>
              ))}
            </div>
          )}
          <div ref={wall} className={cx(fullscreen.active && 'on-video flex h-full flex-col bg-black text-ink')}>
            {/* O aviso ocupa uma faixa só dele: por cima, esconderia parte de uma câmera. */}
            {fullscreen.active && <FullscreenNotices />}
            <div
              style={{ gridTemplateColumns: template }}
              className={cx('grid gap-3', fullscreen.active && 'min-h-0 flex-1 auto-rows-fr content-center gap-1.5 p-1.5')}
            >
              {shown.map(({ camera, place }) => (
                // Uma câmera sozinha ocupa a tela toda: vale usar a melhor imagem.
                <Tile
                  key={camera.id}
                  camera={camera}
                  place={place}
                  stream={shown.length === 1 ? 'main' : 'sub'}
                  counts={detection.of(camera.id)?.counts}
                  incident={happening.get(camera.id)}
                />
              ))}
            </div>
            {fullscreen.active && (
              <Button icon={Minimize} small onClick={fullscreen.toggle} className="fixed right-3 bottom-3 z-10 opacity-60 hover:opacity-100">
                Sair da tela cheia
              </Button>
            )}
          </div>
        </>
      )}
    </>
  )
}
