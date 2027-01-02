import { CirclePause, LoaderCircle, VideoOff } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode, type RefObject } from 'react'
import { cx } from '@/lib/cx'
import { sinceText } from '@/lib/format'
import { canPlayLive, LivePlayer, type PlayerState } from '@/lib/live-player'
import type { Camera, StreamKind } from '@/lib/types'
import { useNow } from '@/lib/use-now'
import { useOnScreen } from '@/lib/use-visibility'
import { codecName } from './camera-status'

const PHOTO_MS = 10_000

function Cover({ icon, title, children, small }: { icon: ReactNode; title: string; children?: ReactNode; small?: boolean }) {
  return (
    <div className="absolute inset-0 grid place-content-center justify-items-center gap-1.5 bg-black/70 p-4 text-center text-white">
      {icon}
      <p className={cx('font-semibold', small && 'text-sm')}>{title}</p>
      {children && <p className={cx('max-w-sm text-balance text-white/80', small ? 'text-xs' : 'text-sm')}>{children}</p>}
    </div>
  )
}

/** Fotos em sequência, para navegadores que não abrem o formato da câmera. */
function PhotoLoop({ camera, stream, active }: { camera: Camera; stream: StreamKind; active: boolean }) {
  const [tick, setTick] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    const timer = setInterval(() => setTick(Date.now()), PHOTO_MS)
    return () => clearInterval(timer)
  }, [active])
  return (
    <img
      src={`/api/v1/cameras/${camera.id}/snapshot.jpg?stream=${stream}&t=${tick}`}
      alt={`Última foto de ${camera.name}`}
      className="absolute inset-0 size-full object-contain"
    />
  )
}

export interface LiveVideoProps {
  camera: Camera
  stream: StreamKind
  small?: boolean
  muted?: boolean
  videoRef?: RefObject<HTMLVideoElement | null>
  onAudio?: (available: boolean) => void
  className?: string
  /** O que é desenhado sobre a imagem. O aviso de que ela não está chegando fica por cima. */
  children?: ReactNode
}

/** Imagem ao vivo de uma câmera, com aviso claro quando não há imagem. */
export function LiveVideo({ camera, stream, small, muted = true, videoRef, onAudio, className, children }: LiveVideoProps) {
  const box = useRef<HTMLDivElement>(null)
  const own = useRef<HTMLVideoElement>(null)
  const ref = videoRef ?? own
  const visible = useOnScreen(box)
  const now = useNow(15_000)
  const [state, setState] = useState<PlayerState>('connecting')
  // Formatos que este navegador recusou nesta câmera.
  const [refused, setRefused] = useState<StreamKind[]>(canPlayLive() ? [] : ['main', 'sub'])
  const audio = useRef(onAudio)
  useEffect(() => {
    audio.current = onAudio
  })

  const { status } = camera.status
  const kinds: StreamKind[] = camera.has_sub ? [stream, stream === 'main' ? 'sub' : 'main'] : ['main']
  const chosen = kinds.find((kind) => !refused.includes(kind))
  const watching = visible && camera.enabled && status !== 'offline'

  useEffect(() => {
    const video = ref.current
    if (!video || !watching || !chosen) return
    setState('connecting')
    const player = new LivePlayer(video, `/live/${camera.id}/${chosen}`, {
      onState: (next) => {
        if (next === 'unsupported') setRefused((list) => (list.includes(chosen) ? list : [...list, chosen]))
        else setState(next)
      },
      onAudio: (available) => audio.current?.(available),
    })
    return () => player.stop()
  }, [camera.id, chosen, ref, watching])

  const codec = camera.streams[stream]?.codec
  return (
    <div ref={box} className={cx('relative overflow-hidden bg-black', className)}>
      <video
        ref={ref}
        muted={muted}
        playsInline
        autoPlay
        aria-label={`Vídeo ao vivo de ${camera.name}`}
        data-state={chosen ? state : 'photos'}
        className="absolute inset-0 size-full object-contain"
      />
      {watching && !chosen && <PhotoLoop camera={camera} stream={stream} active={visible} />}
      {watching && !chosen && (
        <p className="absolute inset-x-0 top-0 bg-black/70 px-3 py-1.5 text-xs text-white">
          Este navegador não abre {codec ? codecName(codec) : 'o formato desta câmera'}. Mostrando uma foto a cada 10 segundos.
        </p>
      )}
      {children}
      {!camera.enabled && (
        <Cover small={small} icon={<CirclePause aria-hidden className="size-7" />} title="Câmera desativada" />
      )}
      {camera.enabled && status === 'offline' && (
        <Cover small={small} icon={<VideoOff aria-hidden className="size-7 text-[#ff8a83]" />} title="Fora do ar">
          {camera.status.reason} {camera.status.since && `Sem imagem desde ${sinceText(camera.status.since, now)}.`}
        </Cover>
      )}
      {watching && chosen && state !== 'playing' && (
        <Cover
          small={small}
          icon={<LoaderCircle aria-hidden className="size-7 animate-spin" />}
          title={state === 'interrupted' ? 'A imagem parou. Reconectando' : 'Abrindo a imagem'}
        />
      )}
    </div>
  )
}
