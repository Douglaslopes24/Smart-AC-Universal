import { useQueryClient } from '@tanstack/react-query'
import { Clapperboard, Download, History, Lock, LockOpen, Play, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Button, Dialog, Empty, IconButton, LoadError, Loading, Notice, SelectField, Status, useConfirm, useToast } from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import { useCameras } from '@/lib/cameras'
import { bytes, dateTime, length, shortDate, timeWithSeconds } from '@/lib/format'
import { clipFile, CLIPS_KEY, replayLink, useClips } from '@/lib/recordings'
import { useCan } from '@/lib/session'
import type { Clip } from '@/lib/types'
import { SimulationBadge } from '../cameras/camera-status'
import { clipKinds, ClipProgress } from './clip-look'

const seconds = (clip: Clip) =>
  clip.duration_ms ? clip.duration_ms / 1000 : (Date.parse(clip.ended_at) - Date.parse(clip.started_at)) / 1000

function Card({ clip, onOpen }: { clip: Clip; onOpen: () => void }) {
  const can = useCan()
  const client = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const { label, icon: Icon } = clipKinds[clip.kind]
  const name = clip.title || label
  const ready = clip.status === 'ready'

  const run = async (action: () => Promise<unknown>, done: string) => {
    try {
      await action()
      toast(done)
    } catch (error) {
      toast(errorMessage(error), 'critical')
    }
    void client.invalidateQueries({ queryKey: CLIPS_KEY })
  }
  const remove = async () => {
    const yes = await confirm({
      title: 'Excluir este vídeo?',
      body: 'O arquivo é apagado do servidor. A gravação contínua do mesmo horário não muda.',
      confirm: 'Excluir vídeo',
      danger: true,
    })
    if (yes) await run(() => api.delete(`/clips/${clip.id}`), 'Vídeo excluído')
  }
  return (
    <article className="flex min-w-0 flex-col overflow-hidden rounded-card border border-line bg-panel">
      <div className="relative aspect-video bg-black">
        {ready ? (
          <button type="button" onClick={onOpen} aria-label={`Assistir: ${name}, ${clip.camera_name}`} className="group absolute inset-0">
            <img src={clipFile(clip.id, 'thumb.jpg')} alt="" loading="lazy" className="size-full object-cover" />
            <span className="absolute inset-0 grid place-items-center bg-black/10 transition group-hover:bg-black/40">
              <span className="grid size-12 place-items-center rounded-full bg-black/65 text-white">
                <Play aria-hidden className="size-5" />
              </span>
            </span>
          </button>
        ) : (
          <div className="absolute inset-0 grid place-items-center bg-deep p-4 text-center">
            <ClipProgress status={clip.status} error={clip.error} />
          </div>
        )}
        {clip.is_simulation && <SimulationBadge className="absolute top-2 right-2" />}
        {ready && (
          <span className="absolute right-2 bottom-2 rounded-[5px] bg-black/75 px-1.5 py-0.5 text-xs font-semibold text-white tabular-nums">
            {length(seconds(clip))}
          </span>
        )}
      </div>
      <div className="flex flex-1 flex-col gap-1 p-3">
        <h3 className="flex items-center gap-1.5 font-semibold">
          <Icon aria-hidden className="size-4 shrink-0 text-soft" />
          <span className="truncate" title={name}>
            {name}
          </span>
        </h3>
        <p className="truncate text-sm">{clip.camera_name}</p>
        <p className="text-sm text-soft">
          {shortDate(clip.occurred_at)} {timeWithSeconds(clip.occurred_at)}
          {clip.size !== null && `, ${bytes(clip.size)}`}
        </p>
        <p className="mt-auto pt-1 text-sm text-soft">
          {clip.protected ? (
            <Status tone="attention" icon={Lock}>
              Guardado sem prazo
            </Status>
          ) : (
            clip.expires_at && `Guardado até ${shortDate(clip.expires_at)}`
          )}
        </p>
        <div className="-mx-2 -mb-1 flex">
          {ready && can('recordings.export') && (
            <a
              href={clipFile(clip.id, 'video.mp4', true)}
              aria-label="Baixar em MP4"
              title="Baixar em MP4"
              className="inline-grid size-11 place-items-center rounded-field text-soft hover:bg-raised hover:text-ink"
            >
              <Download aria-hidden className="size-5" />
            </a>
          )}
          {clip.camera_id && (
            <Link
              to={replayLink(clip.camera_id, clip.started_at)}
              aria-label="Ver na gravação contínua"
              title="Ver na gravação contínua"
              className="inline-grid size-11 place-items-center rounded-field text-soft hover:bg-raised hover:text-ink"
            >
              <History aria-hidden className="size-5" />
            </Link>
          )}
          {can('recordings.protect') && (
            <IconButton
              label={clip.protected ? 'Liberar' : 'Proteger'}
              icon={clip.protected ? LockOpen : Lock}
              onClick={() =>
                void run(
                  () => api.patch(`/clips/${clip.id}`, { protected: !clip.protected }),
                  clip.protected ? 'Vídeo liberado. Ele fica guardado por mais 7 dias.' : 'Vídeo protegido',
                )
              }
            />
          )}
          {can('recordings.delete') && !clip.protected && (
            <IconButton label="Excluir" icon={Trash2} className="ml-auto hover:text-critical" onClick={() => void remove()} />
          )}
        </div>
      </div>
    </article>
  )
}

function Watch({ clip, onClose }: { clip: Clip | null; onClose: () => void }) {
  const [failed, setFailed] = useState(false)
  const name = clip && (clip.title || clipKinds[clip.kind].label)
  return (
    <Dialog
      open={clip !== null}
      onClose={() => {
        setFailed(false)
        onClose()
      }}
      title={name ?? ''}
      description={clip && `${clip.camera_name}, ${dateTime(clip.occurred_at)}`}
      wide
    >
      {clip && (
        <div className="grid gap-3">
          {failed ? (
            <>
              <img src={clipFile(clip.id, 'photo.jpg')} alt={`Foto do momento em ${clip.camera_name}`} className="w-full rounded-field" />
              <Notice tone="attention" title="Este navegador não abre o formato deste vídeo">
                Baixe o arquivo e abra em um programa de vídeo.
              </Notice>
            </>
          ) : (
            <video
              src={clipFile(clip.id, 'video.mp4')}
              poster={clipFile(clip.id, 'photo.jpg')}
              controls
              autoPlay
              muted
              playsInline
              onError={() => setFailed(true)}
              className="aspect-video w-full rounded-field bg-black"
            />
          )}
          {clip.missing_ms > 0 && (
            <p className="text-sm text-soft">Faltam {length(clip.missing_ms / 1000)} de imagem neste período. A câmera não estava gravando.</p>
          )}
        </div>
      )}
    </Dialog>
  )
}

export function ClipsPage() {
  const cameras = useCameras()
  const [camera, setCamera] = useState('')
  const [kind, setKind] = useState('')
  const [guarded, setGuarded] = useState('')
  const [open, setOpen] = useState<Clip | null>(null)
  const clips = useClips({ camera_id: camera, kind, protected: guarded })
  const filtered = Boolean(camera || kind || guarded)
  return (
    <>
      <div className="mb-4 grid gap-3 sm:grid-cols-3 lg:max-w-3xl">
        <SelectField label="Câmera" value={camera} onChange={(event) => setCamera(event.target.value)}>
          <option value="">Todas</option>
          {cameras.data?.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </SelectField>
        <SelectField label="Tipo" value={kind} onChange={(event) => setKind(event.target.value)}>
          <option value="">Todos</option>
          <option value="event">Eventos</option>
          <option value="moment">Momentos salvos</option>
          <option value="export">Trechos salvos</option>
        </SelectField>
        <SelectField label="Prazo" value={guarded} onChange={(event) => setGuarded(event.target.value)}>
          <option value="">Todos</option>
          <option value="true">Só os protegidos</option>
          <option value="false">Só os que vencem</option>
        </SelectField>
      </div>
      {clips.isPending ? (
        <Loading />
      ) : clips.error && !clips.items.length ? (
        <LoadError error={clips.error} retry={() => void clips.refetch()} />
      ) : clips.items.length === 0 ? (
        <div className="rounded-card border border-line bg-panel">
          <Empty icon={Clapperboard} title={filtered ? 'Nenhum vídeo com esses filtros' : 'Nenhum vídeo salvo'}>
            {filtered ? 'Troque os filtros para ver outros.' : 'Salve um momento na página da câmera, ou um trecho da gravação em Assistir.'}
          </Empty>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,17rem),1fr))] gap-4">
            {clips.items.map((clip) => (
              <Card key={clip.id} clip={clip} onOpen={() => setOpen(clip)} />
            ))}
          </div>
          {clips.hasNextPage && (
            <div className="mt-5 flex justify-center">
              <Button busy={clips.isFetchingNextPage} onClick={() => void clips.fetchNextPage()}>
                Carregar mais
              </Button>
            </div>
          )}
        </>
      )}
      <Watch clip={open} onClose={() => setOpen(null)} />
    </>
  )
}
