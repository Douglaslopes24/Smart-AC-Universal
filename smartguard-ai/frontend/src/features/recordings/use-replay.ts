import { useCallback, useEffect, useRef, useState } from 'react'
import { Replay, type ReplayState } from '@/lib/replay'

export const RATES = [0.25, 0.5, 1, 2, 4, 8]

/** Tocador da gravação de uma câmera. Trocar de câmera mantém o instante, para comparar o mesmo momento. */
export function useReplay(cameraId: string | undefined, start: number | null) {
  const video = useRef<HTMLVideoElement>(null)
  const replay = useRef<Replay | null>(null)
  const [state, setState] = useState<ReplayState>('idle')
  const [at, setAt] = useState<number | null>(start)
  const [playing, setPlaying] = useState(start !== null)
  const [rate, setRate] = useState(1)
  const [hasAudio, setHasAudio] = useState(false)
  // Cada salto pedido por quem usa. A linha do tempo acompanha saltos, e não o andar normal do vídeo.
  const [jumps, setJumps] = useState(0)
  const latest = useRef({ at, playing, rate })
  latest.current = { at, playing, rate }

  useEffect(() => {
    if (!cameraId || !video.current) return
    const player = new Replay(video.current, cameraId, {
      onState: setState,
      onTime: setAt,
      onAudio: setHasAudio,
      onPlaying: setPlaying,
    })
    replay.current = player
    setState('idle')
    setHasAudio(false)
    const { at: instant, playing: running, rate: speed } = latest.current
    player.setRate(speed)
    if (instant !== null) player.seek(instant, running)
    return () => {
      player.stop()
      replay.current = null
    }
  }, [cameraId])

  const seek = useCallback((instant: number, play?: boolean) => {
    const target = Math.min(instant, Date.now())
    setAt(target)
    setJumps((value) => value + 1)
    if (play !== undefined) setPlaying(play)
    replay.current?.seek(target, play)
  }, [])

  const toggle = () => {
    if (playing) replay.current?.pause()
    else replay.current?.play()
    setPlaying(!playing)
  }

  return {
    video,
    state,
    at,
    playing,
    rate,
    hasAudio,
    jumps,
    seek,
    toggle,
    setRate: (value: number) => {
      setRate(value)
      replay.current?.setRate(value)
    },
    /** Instante exato do quadro na tela. O estado ``at`` é atualizado poucas vezes por segundo. */
    instant: () => replay.current?.now ?? at,
  }
}

export type ReplayControls = ReturnType<typeof useReplay>
