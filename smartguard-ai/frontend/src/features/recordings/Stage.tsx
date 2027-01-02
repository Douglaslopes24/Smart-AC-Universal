import {
  Camera as CameraIcon,
  CircleOff,
  Film,
  LoaderCircle,
  Maximize,
  Minimize,
  Pause,
  Play,
  RotateCcw,
  RotateCw,
  StepBack,
  StepForward,
  Volume2,
  VolumeX,
  type LucideIcon,
} from 'lucide-react'
import { useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Button, IconButton, useToast } from '@/components/ui'
import { FullscreenNotices } from '@/layout/Notices'
import { cx } from '@/lib/cx'
import { number, shortDate, timeWithSeconds } from '@/lib/format'
import { useFullscreen } from '@/lib/fullscreen'
import { takePhoto } from '@/lib/photo'
import type { Camera } from '@/lib/types'
import { codecName, SimulationBadge } from '../cameras/camera-status'
import { RATES, type ReplayControls } from './use-replay'

const JUMP = 10_000

function Cover({ icon: Icon, spin, title, children, action }: { icon: LucideIcon; spin?: boolean; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="absolute inset-0 grid place-content-center justify-items-center gap-1.5 bg-black/75 p-4 text-center text-white">
      <Icon aria-hidden className={cx('size-7', spin && 'animate-spin')} />
      <p className="font-semibold">{title}</p>
      {children && <p className="max-w-sm text-sm text-balance text-white/80">{children}</p>}
      {action && <div className="mt-2 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  )
}

/** Vídeo da gravação com os controles. ``children`` é a linha do tempo, que também aparece em tela cheia. */
export function Stage({
  camera,
  replay,
  next,
  onLatest,
  children,
}: {
  camera: Camera
  replay: ReplayControls
  /** Começo do próximo trecho gravado depois do instante atual, se houver neste dia. */
  next: number | null
  /** Abre as últimas imagens gravadas. Ausente quando a câmera não tem gravação. */
  onLatest?: () => void
  children: ReactNode
}) {
  const toast = useToast()
  const box = useRef<HTMLDivElement>(null)
  const fullscreen = useFullscreen(box, replay.video)
  const [muted, setMuted] = useState(true)
  const { state, at, playing } = replay
  const ready = at !== null && state !== 'unsupported'
  const fps = camera.streams.main?.fps || 15

  const jump = (ms: number) => {
    const instant = replay.instant()
    // Voltar depois do fim serve para rever: já sai tocando.
    if (instant !== null) replay.seek(instant + ms, state === 'end' || undefined)
  }
  const frame = (direction: number) => {
    if (playing) replay.toggle()
    jump((direction * 1000) / fps)
  }
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.target !== event.currentTarget || !ready) return
    const actions: Record<string, () => void> = {
      ' ': replay.toggle, k: replay.toggle, ArrowLeft: () => jump(-JUMP), ArrowRight: () => jump(JUMP),
      ',': () => frame(-1), '.': () => frame(1),
    }
    const action = actions[event.key]
    if (!action) return
    event.preventDefault()
    action()
  }
  const stamp = ready ? new Date(at).toISOString() : null

  return (
    <div ref={box} className={cx(fullscreen.active && 'flex h-dvh flex-col bg-bg')}>
      {fullscreen.active && <FullscreenNotices />}
      <div
        tabIndex={0}
        role="group"
        aria-label={`Gravação de ${camera.name}. Espaço toca e pausa, setas andam 10 segundos.`}
        onKeyDown={onKeyDown}
        className={cx(
          'relative overflow-hidden bg-black',
          fullscreen.active ? 'min-h-0 flex-1' : 'aspect-video max-h-[66dvh] w-full rounded-card border border-line',
        )}
      >
        <video
          ref={replay.video}
          muted={muted}
          playsInline
          data-state={state}
          aria-label={`Gravação de ${camera.name}`}
          className="absolute inset-0 size-full object-contain"
          onClick={ready ? replay.toggle : undefined}
        />
        {state === 'idle' && (
          <Cover
            icon={Film}
            title={onLatest ? 'Escolha um horário na linha do tempo' : 'Esta câmera ainda não tem gravação'}
            action={
              onLatest && (
                <Button small icon={Play} onClick={onLatest}>
                  Ver as últimas imagens
                </Button>
              )
            }
          >
            {onLatest ? undefined : 'As imagens aparecem aqui alguns segundos depois de a câmera começar a gravar.'}
          </Cover>
        )}
        {state === 'loading' && <Cover icon={LoaderCircle} spin title="Abrindo a gravação" />}
        {state === 'empty' && (
          <Cover
            icon={CircleOff}
            title="Não há gravação neste horário"
            action={
              next !== null && (
                <Button small onClick={() => replay.seek(next, true)}>
                  Ir para {timeWithSeconds(new Date(next).toISOString())}
                </Button>
              )
            }
          />
        )}
        {state === 'end' && (
          <Cover
            icon={Film}
            title="Fim da gravação"
            action={
              <>
                <Button small icon={Play} onClick={replay.toggle}>
                  Continuar
                </Button>
                <Link
                  to={`/cameras/${camera.id}`}
                  className="inline-flex min-h-9 items-center rounded-field bg-lens px-3 text-sm font-semibold text-lens-ink"
                >
                  Ver ao vivo
                </Link>
              </>
            }
          >
            Um trecho novo fica disponível a cada 10 segundos.
          </Cover>
        )}
        {state === 'unsupported' && (
          <Cover icon={CircleOff} title={`Este navegador não abre ${codecName(camera.streams.main?.codec ?? 'este formato')}`}>
            A gravação está guardada. Salve o trecho em MP4 para abrir em outro programa, ou use um navegador com esse formato.
          </Cover>
        )}
        {state === 'error' && (
          <Cover
            icon={CircleOff}
            title="A gravação não abriu"
            action={
              <Button small onClick={() => at !== null && replay.seek(at, true)}>
                Tentar de novo
              </Button>
            }
          />
        )}
        <div className="pointer-events-none absolute inset-x-0 top-0 flex items-start justify-between gap-2 bg-gradient-to-b from-black/70 to-transparent p-3 pb-8 text-white">
          <p className="min-w-0 leading-tight">
            <span className="block truncate font-semibold">{camera.name}</span>
            {stamp && (
              <time dateTime={stamp} data-clock className="block text-sm tabular-nums">
                {shortDate(stamp)} {timeWithSeconds(stamp)}
              </time>
            )}
          </p>
          {camera.is_simulation && <SimulationBadge className="shrink-0" />}
        </div>
      </div>

      <div className={cx('mt-2', fullscreen.active && 'px-4 pb-3')}>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
          <div className="-ml-2 flex items-center">
            <IconButton label="Voltar 10 segundos" icon={RotateCcw} disabled={!ready} onClick={() => jump(-JUMP)} />
            <IconButton label="Quadro anterior" icon={StepBack} disabled={!ready} onClick={() => frame(-1)} />
            <button
              type="button"
              aria-label={playing ? 'Pausar' : 'Tocar'}
              title={playing ? 'Pausar' : 'Tocar'}
              disabled={!ready}
              onClick={replay.toggle}
              className="mx-1 inline-grid size-12 place-items-center rounded-full bg-lens text-lens-ink hover:brightness-110 disabled:opacity-50"
            >
              {playing ? <Pause aria-hidden className="size-5" /> : <Play aria-hidden className="size-5" />}
            </button>
            <IconButton label="Próximo quadro" icon={StepForward} disabled={!ready} onClick={() => frame(1)} />
            <IconButton label="Avançar 10 segundos" icon={RotateCw} disabled={!ready} onClick={() => jump(JUMP)} />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-2 text-sm text-soft">
              Velocidade
              <select
                value={replay.rate}
                onChange={(event) => replay.setRate(Number(event.target.value))}
                className="min-h-11 rounded-field border border-line bg-deep px-2 text-base text-ink"
              >
                {RATES.map((value) => (
                  <option key={value} value={value}>
                    {number(value, 2)}x
                  </option>
                ))}
              </select>
            </label>
            {replay.hasAudio && (
              <Button icon={muted ? VolumeX : Volume2} aria-pressed={!muted} onClick={() => setMuted(!muted)}>
                {muted ? 'Ouvir' : 'Silenciar'}
              </Button>
            )}
            <IconButton
              label="Baixar foto deste quadro"
              icon={CameraIcon}
              disabled={state !== 'ready'}
              onClick={() => {
                if (!takePhoto(replay.video.current, camera.name, replay.instant() ?? undefined)) toast('Espere a imagem aparecer.', 'attention')
              }}
            />
            {fullscreen.supported && (
              <IconButton
                label={fullscreen.active ? 'Sair da tela cheia' : 'Tela cheia'}
                icon={fullscreen.active ? Minimize : Maximize}
                onClick={fullscreen.toggle}
              />
            )}
          </div>
        </div>
        {children}
      </div>
    </div>
  )
}
