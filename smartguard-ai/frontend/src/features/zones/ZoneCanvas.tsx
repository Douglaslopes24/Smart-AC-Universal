import { ImageOff, LoaderCircle } from 'lucide-react'
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type RefObject, type SVGProps } from 'react'
import { useWidth } from '@/components/charts'
import { cx } from '@/lib/cx'
import type { Camera, Point, Zone, ZoneDraft } from '@/lib/types'
import { bySize, fewestPoints, isLine, middles, MOST_POINTS, shifted, snapped, stepped, zoneKinds } from '@/lib/zones'
import { ZoneLayer } from './ZoneLayer'

/** Até que distância um toque conta como "em cima" de um ponto, em pixels. Um dedo é menos preciso do que o mouse. */
const reach = (type: string) => (type === 'mouse' ? 12 : 26)
const LOUPE = 120
const ZOOM = 3
const DRAFT = 'rascunho'
const highlighted = new Set([DRAFT])

/** Parte invisível de uma zona que recebe o toque. A de uma linha é mais larga do que ela. */
function Touchable({ zone, ...rest }: { zone: Pick<ZoneDraft, 'kind' | 'points'> } & SVGProps<SVGPolygonElement & SVGPolylineElement>) {
  const points = zone.points.join(' ')
  return isLine(zone.kind) ? (
    <polyline points={points} fill="none" stroke="transparent" strokeWidth={28} vectorEffect="non-scaling-stroke" pointerEvents="stroke" {...rest} />
  ) : (
    <polygon points={points} fill="transparent" pointerEvents="all" {...rest} />
  )
}

/** Ampliação do lugar tocado. No celular o dedo cobre justamente o que se está marcando. */
function Loupe({ image, at, height }: { image: RefObject<HTMLImageElement | null>; at: Point; height: number }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const pen = canvas.current?.getContext('2d')
    const photo = image.current
    if (!pen || !photo?.naturalWidth) return
    const size = pen.canvas.width
    const source = (LOUPE / ZOOM) * (photo.naturalWidth / photo.clientWidth)
    pen.fillStyle = '#000'
    pen.fillRect(0, 0, size, size)
    pen.drawImage(photo, at[0] * photo.naturalWidth - source / 2, at[1] * photo.naturalHeight - source / 2, source, source, 0, 0, size, size)
    for (const [color, width] of [['rgb(0 0 0 / 0.75)', 7], ['#fff', 3]] as const) {
      pen.strokeStyle = color
      pen.lineWidth = width
      pen.beginPath()
      pen.moveTo(size / 2, size / 2 - 22)
      pen.lineTo(size / 2, size / 2 + 22)
      pen.moveTo(size / 2 - 22, size / 2)
      pen.lineTo(size / 2 + 22, size / 2)
      pen.stroke()
    }
  })
  // Acima do dedo. Sem espaço em cima, vai para o lado em que sobra mais imagem.
  const above = at[1] * height > LOUPE + 20
  const move = above ? 'translate(-50%, calc(-100% - 36px))' : at[0] < 0.5 ? 'translate(44px, -50%)' : 'translate(calc(-100% - 44px), -50%)'
  return (
    <canvas
      ref={canvas}
      width={LOUPE * 2}
      height={LOUPE * 2}
      aria-hidden
      className="pointer-events-none absolute z-20 rounded-full border-2 border-white shadow-xl"
      style={{ width: LOUPE, height: LOUPE, left: `${at[0] * 100}%`, top: `${at[1] * 100}%`, transform: move }}
    />
  )
}

interface CanvasProps {
  camera: Camera
  /** Muda para pedir outra foto da câmera. */
  photo: number
  /** Zonas salvas que não estão sendo mudadas. */
  others: Zone[]
  shape: ZoneDraft | null
  drawing: boolean
  chosen: number | null
  onChosen: (index: number | null) => void
  /** ``begins`` é falso enquanto o mesmo arrasto continua. */
  onPoints: (points: Point[], begins: boolean) => void
  onFinish: () => void
  onOpen: (id: string) => void
}

/** Foto da câmera com as zonas por cima. É aqui que elas são desenhadas e ajustadas. */
export function ZoneCanvas({ camera, photo, others, shape, drawing, chosen, onChosen, onPoints, onFinish, onOpen }: CanvasProps) {
  const main = camera.streams.main
  const [ratio, setRatio] = useState(main ? main.width / main.height : 16 / 9)
  const [missing, setMissing] = useState(false)
  // Uma câmera só entrega uma imagem completa de tempos em tempos: a foto pode levar alguns segundos.
  const [loaded, setLoaded] = useState<number | null>(null)
  const [area, width] = useWidth<HTMLDivElement>()
  const image = useRef<HTMLImageElement>(null)
  /** Onde o ponteiro está enquanto se desenha. */
  const [aim, setAim] = useState<{ at: Point; type: string; pressed: boolean } | null>(null)
  /** Lugar ampliado enquanto um ponto é arrastado com o dedo. */
  const [focus, setFocus] = useState<Point | null>(null)
  const drag = useRef<{ from: Point; points: Point[]; index: number | null; began: boolean } | null>(null)
  const height = width / ratio
  useEffect(() => setMissing(false), [photo])
  useEffect(() => setAim(null), [drawing])

  const place = (event: PointerEvent): Point => {
    const box = area.current!.getBoundingClientRect()
    const limit = (value: number) => Math.max(0, Math.min(1, value))
    return [limit((event.clientX - box.left) / box.width), limit((event.clientY - box.top) / box.height)]
  }
  const close = (a: Point, b: Point, pixels: number) => Math.hypot((a[0] - b[0]) * width, (a[1] - b[1]) * height) <= pixels

  // ------------------------------------------------ desenhando

  const points = shape?.points ?? []
  const enough = shape !== null && points.length >= fewestPoints(shape.kind)
  const closes = (at: Point, type: string) => enough && !isLine(shape.kind) && close(at, points[0]!, reach(type))
  const add = (at: Point, type: string) => {
    const last = points.at(-1)
    // Tocar no primeiro ponto fecha a área. Tocar duas vezes no mesmo lugar termina em qualquer caso.
    if (closes(at, type) || (enough && last && close(at, last, reach(type) / 2))) onFinish()
    else if (points.length < MOST_POINTS && !(last && close(at, last, 4))) onPoints([...points, snapped(at)], true)
  }
  const draw = {
    onPointerDown: (event: PointerEvent) => {
      if (event.button !== 0) return
      event.currentTarget.setPointerCapture(event.pointerId)
      setAim({ at: place(event), type: event.pointerType, pressed: true })
    },
    onPointerMove: (event: PointerEvent) => {
      if (aim?.pressed || event.pointerType === 'mouse') setAim({ at: place(event), type: event.pointerType, pressed: Boolean(aim?.pressed) })
    },
    onPointerUp: (event: PointerEvent) => {
      if (!aim?.pressed) return
      add(place(event), event.pointerType)
      setAim(event.pointerType === 'mouse' ? { ...aim, at: place(event), pressed: false } : null)
    },
    onPointerCancel: () => setAim(null),
    onPointerLeave: () => !aim?.pressed && setAim(null),
  }

  // ------------------------------------------------ ajustando

  /** ``index`` é o ponto arrastado. ``null`` arrasta a forma toda. Quem acompanha o ponteiro é a imagem inteira. */
  const grab = (event: PointerEvent, index: number | null, start = points, began = false) => {
    if (event.button !== 0) return
    area.current!.setPointerCapture(event.pointerId)
    drag.current = { from: place(event), points: start, index, began }
    if (index !== null) onChosen(index)
  }
  const pull = (event: PointerEvent) => {
    const held = drag.current
    if (!held) return
    const now = place(event)
    // Um toque sem movimento só escolhe o ponto.
    if (!held.began && close(now, held.from, 3)) return
    const [dx, dy] = [now[0] - held.from[0], now[1] - held.from[1]]
    if (held.index === null) onPoints(shifted(held.points, dx, dy), !held.began)
    else {
      const [x, y] = held.points[held.index]!
      const moved = snapped([Math.max(0, Math.min(1, x + dx)), Math.max(0, Math.min(1, y + dy))])
      onPoints(held.points.map((point, other) => (other === held.index ? moved : point)), !held.began)
      if (event.pointerType !== 'mouse') setFocus(moved)
    }
    held.began = true
  }
  const release = () => {
    drag.current = null
    setFocus(null)
  }
  const insert = (after: number, at: Point): Point[] => [...points.slice(0, after + 1), snapped(at), ...points.slice(after + 1)]
  const create = (after: number, at: Point) => {
    const next = insert(after, at)
    onPoints(next, true)
    onChosen(after + 1)
    return next
  }
  const onKey = (event: KeyboardEvent, index: number) => {
    const steps: Record<string, Point> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }
    const step = steps[event.key]
    if (step) {
      const size = event.shiftKey ? 0.03 : 0.005
      event.preventDefault()
      onPoints(points.map(([x, y], other) => (other === index ? [step[0] ? stepped(x, step[0] * size) : x, step[1] ? stepped(y, step[1] * size) : y] : [x, y])), true)
    } else if ((event.key === 'Delete' || event.key === 'Backspace') && points.length > fewestPoints(shape!.kind)) {
      event.preventDefault()
      onPoints(points.filter((_, other) => other !== index), true)
      onChosen(null)
    }
  }

  const color = shape ? zoneKinds[shape.kind].color : '#fff'
  const preview = drawing && aim ? [...points, closes(aim.at, aim.type) ? points[0]! : aim.at] : points

  return (
    <div
      ref={area}
      data-canvas
      onPointerMove={pull}
      onPointerUp={release}
      onPointerCancel={release}
      // Com o formulário embaixo da imagem, e não ao lado, sobra espaço na tela para os dois.
      className={cx('relative mx-auto touch-manipulation bg-black select-none [--tall:72dvh]', shape && !drawing && 'max-xl:[--tall:44dvh]')}
      style={{ aspectRatio: ratio, width: `min(100%, calc(var(--tall) * ${ratio.toFixed(4)}))` }}
    >
      <img
        ref={image}
        src={`/api/v1/cameras/${camera.id}/snapshot.jpg?stream=main&t=${photo}`}
        alt={`Imagem atual de ${camera.name}`}
        draggable={false}
        onLoad={({ currentTarget: { naturalWidth, naturalHeight } }) => {
          setLoaded(photo)
          if (naturalWidth) setRatio(naturalWidth / naturalHeight)
        }}
        onError={() => setMissing(true)}
        className={cx('absolute inset-0 size-full', missing && 'invisible')}
      />
      {!missing && loaded !== photo && (
        <p role="status" className={cx('absolute flex items-center gap-2 text-white', loaded === null ? 'inset-0 justify-center' : 'top-2 right-2 rounded-full bg-black/70 px-2.5 py-1 text-sm')}>
          <LoaderCircle aria-hidden className="size-5 animate-spin" />
          Abrindo a imagem
        </p>
      )}
      {missing && (
        <div className="absolute inset-0 grid place-content-center justify-items-center gap-1.5 p-4 text-center text-white">
          <ImageOff aria-hidden className="size-7" />
          <p className="font-semibold">Sem imagem desta câmera agora</p>
          <p className="max-w-sm text-sm text-white/80">As zonas continuam guardadas. Espere a câmera voltar para desenhar no lugar certo.</p>
        </div>
      )}

      {/* Sem a imagem, os nomes ficariam em cima da explicação. Eles também estão na lista ao lado. */}
      <ZoneLayer zones={shape ? others.map((zone) => ({ ...zone, enabled: false })) : others} ratio={ratio} names={!drawing && !missing && loaded !== null} />
      {!shape && (
        <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden className="absolute inset-0 size-full">
          {bySize(others).map((zone) => (
            <Touchable key={zone.id} zone={zone} className="cursor-pointer" onClick={() => onOpen(zone.id)} />
          ))}
        </svg>
      )}

      {shape && !drawing && (
        <>
          <ZoneLayer zones={[{ ...shape, id: DRAFT, enabled: true }]} ratio={ratio} strong={highlighted} names={false} />
          <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden className="absolute inset-0 size-full">
            <Touchable zone={shape} className="cursor-move touch-none" onPointerDown={(event) => grab(event, null)} />
          </svg>
          {points.length < MOST_POINTS &&
            middles(shape.kind, points)
              // Em um lado curto ele ficaria em cima dos pontos vizinhos.
              .filter(({ at, after }) => !close(at, points[after]!, 30))
              .map(({ at, after }) => (
                <button
                  key={`meio-${after}`}
                  type="button"
                  aria-label={`Criar um ponto depois do ponto ${after + 1}`}
                  className="absolute grid size-8 -translate-1/2 cursor-copy touch-none place-items-center rounded-full"
                  style={{ left: `${at[0] * 100}%`, top: `${at[1] * 100}%` }}
                  onPointerDown={(event) => event.button === 0 && grab(event, after + 1, create(after, at), true)}
                  // Um clique do teclado. O do ponteiro já foi atendido acima.
                  onClick={(event) => event.detail === 0 && create(after, at)}
                >
                  <span className="grid size-4 place-items-center rounded-full border border-black/50 bg-white/80 text-sm leading-none font-bold text-black">+</span>
                </button>
              ))}
          {points.map((point, index) => (
            <button
              key={index}
              type="button"
              data-point={index}
              aria-label={`Ponto ${index + 1} de ${points.length}. Use as setas para mover`}
              aria-pressed={chosen === index}
              onFocus={() => onChosen(index)}
              onKeyDown={(event) => onKey(event, index)}
              onPointerDown={(event) => grab(event, index)}
              className={cx('absolute grid size-11 -translate-1/2 cursor-grab touch-none place-items-center rounded-full active:cursor-grabbing', chosen === index && 'z-10')}
              style={{ left: `${point[0] * 100}%`, top: `${point[1] * 100}%` }}
            >
              <span
                className={cx('rounded-full shadow-[0_0_0_1.5px_rgb(0_0_0/0.6)]', chosen === index ? 'size-5 border-[3px] border-white' : 'size-4 border-2 border-white')}
                style={{ background: color }}
              />
            </button>
          ))}
        </>
      )}

      {shape && drawing && (
        <div {...draw} data-draw className="absolute inset-0 cursor-crosshair touch-none">
          <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden className="absolute inset-0 size-full">
            {!isLine(shape.kind) && preview.length > 2 && <polygon points={preview.join(' ')} fill={color} fillOpacity={0.18} />}
            {(['rgb(0 0 0 / 0.55)', color] as const).map((stroke, index) => (
              <polyline key={stroke} points={preview.join(' ')} fill="none" stroke={stroke} strokeWidth={index ? 2.5 : 5} vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
            ))}
          </svg>
          {points.map(([x, y], index) => (
            <span
              key={index}
              className={cx(
                'absolute -translate-1/2 rounded-full border-2 border-white shadow-[0_0_0_1.5px_rgb(0_0_0/0.6)]',
                index === 0 && enough && !isLine(shape.kind) ? 'size-6' : 'size-3.5',
              )}
              style={{ left: `${x * 100}%`, top: `${y * 100}%`, background: color }}
            />
          ))}
        </div>
      )}
      {(focus ?? (aim?.pressed && aim.type !== 'mouse')) && <Loupe image={image} at={focus ?? aim!.at} height={height} />}
    </div>
  )
}
