import { useQuery } from '@tanstack/react-query'
import { LoadError, Loading } from '@/components/ui'
import { api, ApiError } from '@/lib/api'
import { eventPhoto } from '@/lib/behavior'
import { clipFile, CLIPS_KEY } from '@/lib/recordings'
import { useCan } from '@/lib/session'
import type { BehaviorEvent, Clip } from '@/lib/types'
import { photoComing, usePhoto } from '@/lib/use-photo'
import { ClipProgress } from '../recordings/clip-look'
import { ClipVideo } from '../recordings/ClipVideo'

const PREPARING_MS = 3000

/** Vídeo do momento. Ele fica pronto alguns segundos depois do fim da margem configurada. Com ``still``, até lá vale a foto. */
export function EventVideo({ event, still }: { event: BehaviorEvent; still?: boolean }) {
  const { data: clip, error, refetch } = useQuery({
    queryKey: [...CLIPS_KEY, 'um', event.clip_id],
    queryFn: () => api.get<Clip>(`/clips/${event.clip_id}`),
    refetchInterval: ({ state }) => (state.data && ['ready', 'failed'].includes(state.data.status) ? false : PREPARING_MS),
  })
  if (error instanceof ApiError && error.status === 404) return <p className="text-sm text-soft">O vídeo deste acontecimento já foi apagado.</p>
  if (error) return <LoadError error={error} retry={() => void refetch()} />
  if (!clip) return <Loading />
  if (clip.status === 'ready') return <ClipVideo key={event.id} clip={clip} at={event.occurred_at} />
  return (
    <div className="grid gap-3">
      {still && <EventScene event={event} />}
      <div className="grid gap-2 rounded-field bg-deep p-4">
        <ClipProgress status={clip.status} error={clip.error} />
        {clip.status !== 'failed' && <p className="text-sm text-soft">O vídeo inclui o que vem depois do acontecimento. Ele aparece aqui quando ficar pronto.</p>}
      </div>
    </div>
  )
}

/** A imagem inteira do momento, com um contorno no que chamou a atenção. */
export function EventScene({ event }: { event: BehaviorEvent }) {
  const can = useCan()
  const { id, clip_id } = event
  const src = clip_id && (can('recordings.view') ? clipFile(clip_id, 'photo.jpg') : eventPhoto(id))
  const photo = usePhoto(src, photoComing(event.occurred_at))
  // A foto pode ser de outro acontecimento do mesmo vídeo. Só o servidor sabe se o contorno cabe nesta que abriu.
  const { data: scene } = useQuery({
    queryKey: ['behavior-scene', id, photo.url],
    queryFn: () => api.get<{ box: BehaviorEvent['box'] }>(`/behavior/events/${id}/scene`),
    enabled: event.box !== null && photo.open,
    staleTime: 0,
  })
  const box = scene?.box
  if (!src || photo.missing) return null
  return (
    <figure className="relative overflow-hidden rounded-field bg-black">
      <img {...photo.image} alt={`Imagem da câmera ${event.camera_name}`} className={photo.open ? 'w-full' : 'absolute size-px opacity-0'} />
      {!photo.open && <p className="grid aspect-video place-items-center p-4 text-center text-sm text-white/70">A foto do momento aparece aqui em instantes.</p>}
      {box && photo.open && (
        <span
          data-region
          className="absolute rounded-[4px] border-2 border-white shadow-[0_0_0_2px_rgb(0_0_0/0.6),inset_0_0_0_2px_rgb(0_0_0/0.6)]"
          style={{ left: `${box[0] * 100}%`, top: `${box[1] * 100}%`, width: `${box[2] * 100}%`, height: `${box[3] * 100}%` }}
        />
      )}
    </figure>
  )
}
