import { ArrowRight } from 'lucide-react'
import { useEffect, useState, type ReactNode, type RefObject } from 'react'
import { cx } from '@/lib/cx'
import { isLine, lineSides, namePlace, zoneKinds } from '@/lib/zones'
import type { Point, ZoneDraft } from '@/lib/types'

export type Shape = Pick<ZoneDraft, 'name' | 'kind' | 'points' | 'side' | 'heading' | 'enabled'> & { id?: string }

const corners = (points: Point[]) => points.map((point) => point.join(',')).join(' ')

/** Fica inteiro dentro da imagem: quanto mais perto de uma borda, mais o nome cresce para o outro lado. */
const placed = ([x, y]: Point) => ({ left: `${x * 100}%`, top: `${y * 100}%`, transform: `translate(${-x * 100}%, ${-y * 100}%)` })

const middle = (points: Point[]) => {
  const [x, y] = namePlace('watch', points)
  return { left: `${x * 100}%`, top: `${y * 100}%` }
}

/** Letras dos dois lados de uma linha. Com um sentido permitido, a seta mostra qual é. */
function Sides({ shape, ratio }: { shape: Shape; ratio: number }) {
  const { at, towardsA } = lineSides(shape.points, ratio)
  const badge = 'absolute grid size-5 -translate-1/2 place-items-center rounded-full text-xs font-bold shadow-[0_0_0_1.5px_rgb(0_0_0/0.6)]'
  const beside = (degrees: number, pixels: number) => {
    const angle = (degrees * Math.PI) / 180
    return {
      left: `calc(${at[0] * 100}% + ${(Math.cos(angle) * pixels).toFixed(1)}px)`,
      top: `calc(${at[1] * 100}% + ${(Math.sin(angle) * pixels).toFixed(1)}px)`,
    }
  }
  const color = zoneKinds.line.color
  return (
    <>
      <span className={badge} style={{ ...beside(towardsA, 26), background: color, color: '#16191d' }}>
        A
      </span>
      <span className={badge} style={{ ...beside(towardsA + 180, 26), background: color, color: '#16191d' }}>
        B
      </span>
      {shape.side && (
        <span className={cx(badge, 'bg-[#12141a]')} style={{ ...beside(0, 0), color }}>
          <ArrowRight className="size-3.5" strokeWidth={3} style={{ transform: `rotate(${towardsA + (shape.side === 'ab' ? 180 : 0)}deg)` }} />
        </span>
      )}
    </>
  )
}

/** Uma forma. O contorno escuro por baixo mantém a cor legível sobre qualquer imagem. */
function Outline({ shape, strong }: { shape: Shape; strong: boolean }) {
  const { color } = zoneKinds[shape.kind]
  const line = isLine(shape.kind)
  const ignored = shape.kind === 'ignore'
  const common = { points: corners(shape.points), vectorEffect: 'non-scaling-stroke', strokeLinejoin: 'round', strokeLinecap: 'round' } as const
  const Form = line ? 'polyline' : 'polygon'
  return (
    <g opacity={shape.enabled ? 1 : 0.55}>
      <Form {...common} fill={line ? 'none' : ignored ? 'rgb(0 0 0 / 0.45)' : color} fillOpacity={ignored ? 1 : strong ? 0.24 : 0.14} stroke="rgb(0 0 0 / 0.55)" strokeWidth={strong ? 6 : 4.5} />
      <Form {...common} fill="none" stroke={color} strokeWidth={strong ? 3.5 : 2.25} strokeDasharray={shape.enabled && !ignored ? undefined : '7 6'} />
    </g>
  )
}

/**
 * Zonas desenhadas sobre uma imagem. O elemento em volta precisa ter exatamente o tamanho da imagem.
 * ``strong`` destaca as zonas em que algo acontece agora.
 */
export function ZoneLayer({ zones, ratio, strong, names = true }: { zones: Shape[]; ratio: number; strong?: Set<string>; names?: boolean }) {
  const shapes = zones.filter((zone) => zone.points.length > 1)
  return (
    <div aria-hidden data-zones={shapes.length} className="pointer-events-none absolute inset-0">
      <svg viewBox="0 0 1 1" preserveAspectRatio="none" className="absolute inset-0 size-full">
        {shapes.map((zone, index) => (
          <Outline key={zone.id ?? index} shape={zone} strong={Boolean(zone.id && strong?.has(zone.id))} />
        ))}
      </svg>
      {shapes.map((zone, index) => {
        const { color, icon: Icon } = zoneKinds[zone.kind]
        return (
          <div key={zone.id ?? index} className={cx('absolute inset-0', !zone.enabled && 'opacity-60')}>
            {isLine(zone.kind) && <Sides shape={zone} ratio={ratio} />}
            {!names && zone.heading !== null && (
              <span className="absolute grid size-7 -translate-1/2 place-items-center rounded-full bg-[#0c0e12]/80" style={middle(zone.points)}>
                <ArrowRight className="size-5" style={{ color, transform: `rotate(${zone.heading}deg)` }} strokeWidth={3} />
              </span>
            )}
            {names && zone.name && (
              <span
                className="absolute flex max-w-[45%] items-center gap-1 rounded-[5px] bg-[#0c0e12]/80 py-0.5 pr-1.5 pl-1 text-[11px] font-semibold text-white sm:text-[13px] @max-[26rem]:px-1"
                style={placed(namePlace(zone.kind, zone.points))}
              >
                <Icon className="size-3.5 shrink-0" style={{ color }} />
                {/* Em um vídeo do tamanho de um celular, os nomes esconderiam as pessoas. */}
                <span className="truncate @max-[26rem]:hidden">{zone.name}</span>
                {zone.heading !== null && <ArrowRight className="size-3.5 shrink-0" style={{ color, transform: `rotate(${zone.heading}deg)` }} strokeWidth={3} />}
              </span>
            )}
          </div>
        )
      })}
    </div>
  )
}

/** Ocupa a mesma área da imagem dentro de um quadro maior, sem as faixas pretas. O tamanho dele decide se os nomes cabem. */
export function ImageArea({ ratio, children }: { ratio: number; children: ReactNode }) {
  return (
    <div className="pointer-events-none absolute inset-0 [container-type:size]">
      <div className="absolute inset-0 m-auto" style={{ aspectRatio: ratio, width: `min(100cqw, ${(ratio * 100).toFixed(3)}cqh)` }}>
        {children}
      </div>
    </div>
  )
}

/** Largura dividida pela altura do vídeo que está tocando. Antes dele, vale a medida da câmera. */
export function useVideoRatio(video: RefObject<HTMLVideoElement | null>, known: { width: number; height: number } | undefined): number {
  const [ratio, setRatio] = useState<number | null>(null)
  useEffect(() => {
    const player = video.current
    if (!player) return
    const measure = () => player.videoWidth && setRatio(player.videoWidth / player.videoHeight)
    measure()
    player.addEventListener('resize', measure)
    return () => player.removeEventListener('resize', measure)
  }, [video])
  return ratio ?? (known ? known.width / known.height : 16 / 9)
}
