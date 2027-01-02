import { useEffect, useRef, type RefObject } from 'react'
import { kindName, kindOf } from '@/lib/detection'
import { useLive, useRealtime } from '@/lib/realtime'
import { contentBox, LiveClock, placeTag, TrackHistory, type Area, type Drawn } from '@/lib/track-view'
import type { ObjectGroup, TrackFrame } from '@/lib/types'

/** Cores fixas: o fundo é sempre a imagem da câmera, e não o tema do painel. */
const colors: Record<ObjectGroup, string> = {
  person: '#8fb0ff',
  vehicle: '#ff9d57',
  motorcycle: '#3ddcb0',
  bicycle: '#3ddcb0',
  animal: '#dd93f2',
  object: '#e6e9ee',
}

/** Caixa e caminho de um objeto. */
function outline(pen: CanvasRenderingContext2D, track: Drawn, area: Area): Area {
  const color = colors[kindOf(track.kind).group]
  const at = ([x, y]: [number, number]): [number, number] => [area.x + x * area.w, area.y + y * area.h]
  const [x, y] = at([track.box[0], track.box[1]])
  const [w, h] = [track.box[2] * area.w, track.box[3] * area.h]

  pen.lineJoin = pen.lineCap = 'round'
  // O caminho dos últimos segundos, mais forte perto de agora.
  track.trail.slice(1).forEach((point, index) => {
    pen.globalAlpha = (0.9 * (index + 1)) / track.trail.length
    pen.strokeStyle = color
    pen.lineWidth = 2
    pen.beginPath()
    pen.moveTo(...at(track.trail[index]!))
    pen.lineTo(...at(point))
    pen.stroke()
  })

  pen.globalAlpha = track.seen ? 1 : 0.55
  pen.setLineDash(track.seen ? [] : [5, 5])
  for (const [stroke, width] of [['rgb(0 0 0 / 0.55)', 4], [color, 2]] as const) {
    pen.strokeStyle = stroke
    pen.lineWidth = width
    pen.beginPath()
    pen.roundRect(x, y, w, h, 3)
    pen.stroke()
  }
  pen.setLineDash([])
  pen.globalAlpha = 1
  return { x, y, w, h }
}

/** Nome e número do objeto, sem cobrir o nome de outro. */
function label(pen: CanvasRenderingContext2D, track: Drawn, box: Area, area: Area, taken: Area[]) {
  const text = `${kindName(track.kind)} ${track.n}`
  const size = area.w < 560 ? 11 : 13
  pen.font = `600 ${size}px 'Archivo Variable', system-ui, sans-serif`
  const tag = placeTag(box, pen.measureText(text).width + 12, size + 7, area, taken)
  if (!tag) return
  taken.push(tag)
  pen.fillStyle = 'rgb(10 12 15 / 0.78)'
  pen.beginPath()
  pen.roundRect(tag.x, tag.y, tag.w, tag.h, 4)
  pen.fill()
  pen.fillStyle = colors[kindOf(track.kind).group]
  pen.fillRect(tag.x, tag.y + 3, 3, tag.h - 6)
  pen.fillStyle = '#fff'
  pen.textBaseline = 'middle'
  pen.fillText(text, tag.x + 8, tag.y + tag.h / 2 + 0.5)
}

/** Pessoas primeiro, e as mais próximas antes: são os nomes que não podem faltar. */
const importance = (track: Drawn) => (track.kind === 'person' ? 1 : 0) + track.box[2] * track.box[3]

/** Caixas em volta de quem está em cena, no quadro certo do vídeo. A lista ao lado diz o mesmo em palavras. */
export function TrackOverlay({ cameraId, video }: { cameraId: string; video: RefObject<HTMLVideoElement | null> }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const history = useRef(new TrackHistory())
  const { watch } = useRealtime()
  useEffect(() => watch(cameraId), [cameraId, watch])
  useLive<TrackFrame>('track.frame', (frame) => {
    if (frame.camera === cameraId) history.current.add(frame, Date.now())
  })

  useEffect(() => {
    const pen = canvas.current?.getContext('2d')
    if (!pen) return
    const clock = new LiveClock()
    let frame = 0
    let blank = true
    let followed: HTMLVideoElement | null = null
    /** Anota o horário de cada quadro no momento em que ele vai para a tela. */
    const follow = (player: HTMLVideoElement) => {
      followed = player
      // Sem este recurso no navegador, vale a posição do vídeo, com erro de meio quadro.
      if (!('requestVideoFrameCallback' in player)) return
      const next = () =>
        player.requestVideoFrameCallback((_, { mediaTime }) => {
          if (followed !== player) return
          clock.presented(mediaTime)
          next()
        })
      next()
    }
    const draw = () => {
      frame = requestAnimationFrame(draw)
      const [player, { canvas: target }] = [video.current, pen]
      if (player && player !== followed) follow(player)
      // Antes de o vídeo andar, a imagem parada na tela é de outro momento.
      const ready = player?.dataset.state === 'playing' && player.videoWidth > 0 && player.buffered.length > 0
      const tracks = ready
        ? history.current.at(clock.shown(Date.now(), player.buffered.end(player.buffered.length - 1), player.currentTime))
        : []
      if (!tracks.length && blank) return
      const ratio = Math.min(2, window.devicePixelRatio || 1)
      const [width, height] = [target.clientWidth, target.clientHeight]
      if (target.width !== Math.round(width * ratio) || target.height !== Math.round(height * ratio)) {
        target.width = Math.round(width * ratio)
        target.height = Math.round(height * ratio)
      }
      pen.setTransform(ratio, 0, 0, ratio, 0, 0)
      pen.clearRect(0, 0, width, height)
      if (player) {
        const area = contentBox(width, height, player.videoWidth, player.videoHeight)
        const boxes = tracks.sort((a, b) => importance(b) - importance(a)).map((track) => ({ track, box: outline(pen, track, area) }))
        const taken: Area[] = []
        for (const { track, box } of boxes) label(pen, track, box, area, taken)
      }
      blank = !tracks.length
      // Para os testes de ponta a ponta: quantas caixas estão desenhadas agora.
      target.dataset.tracks = String(tracks.length)
    }
    draw()
    return () => {
      followed = null
      cancelAnimationFrame(frame)
    }
  }, [video])

  return <canvas ref={canvas} aria-hidden data-overlay className="pointer-events-none absolute inset-0 size-full" />
}
