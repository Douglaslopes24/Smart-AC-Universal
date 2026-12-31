import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { cx } from '@/lib/cx'
import { timeOfDay, timeWithSeconds } from '@/lib/format'

/** Largura real do elemento, para desenhar o gráfico em pixels e manter as linhas finas. */
export function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const node = ref.current
    if (!node) return
    const observer = new ResizeObserver(([entry]) => entry && setWidth(Math.round(entry.contentRect.width)))
    observer.observe(node)
    return () => observer.disconnect()
  }, [])
  return [ref, width] as const
}

export interface TimeSeries {
  key: string
  label: string
  /** Variável de cor, por exemplo "var(--series-1)". */
  color: string
  values: (number | null)[]
}

const PAD = { top: 10, right: 10, bottom: 24, left: 42 }

/** Linhas no tempo com um único eixo. O cursor mostra todas as séries do mesmo instante. */
export function TimeChart({
  times,
  series,
  max,
  format,
  height = 190,
  label,
  gapMs,
  formatTime,
}: {
  times: number[]
  series: TimeSeries[]
  max: number
  format: (value: number) => string
  height?: number
  label: string
  /** Intervalo sem medições que interrompe a linha, para não desenhar dado que não existe. */
  gapMs?: number
  formatTime?: (iso: string) => string
}) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [active, setActive] = useState<number | null>(null)
  const clip = useId()

  const first = times[0] ?? 0
  const last = times.at(-1) ?? 1
  const plotWidth = Math.max(10, width - PAD.left - PAD.right)
  const plotHeight = height - PAD.top - PAD.bottom
  const x = (time: number) => PAD.left + ((time - first) / Math.max(1, last - first)) * plotWidth
  const y = (value: number) => PAD.top + (1 - Math.min(value, max) / max) * plotHeight

  const runs = (values: (number | null)[]) => {
    const result: [number, number][][] = []
    let run: [number, number][] = []
    values.forEach((value, index) => {
      const time = times[index]!
      const broken = gapMs !== undefined && index > 0 && time - times[index - 1]! > gapMs
      if ((value === null || broken) && run.length) {
        result.push(run)
        run = []
      }
      if (value !== null) run.push([x(time), y(value)])
    })
    if (run.length) result.push(run)
    return result
  }
  const line = (run: [number, number][]) => run.map(([px, py], i) => `${i ? 'L' : 'M'}${px.toFixed(1)} ${py.toFixed(1)}`).join('')

  const nearest = (clientX: number) => {
    const box = ref.current!.getBoundingClientRect()
    const time = first + ((clientX - box.left - PAD.left) / plotWidth) * (last - first)
    let best = 0
    times.forEach((candidate, index) => {
      if (Math.abs(candidate - time) < Math.abs(times[best]! - time)) best = index
    })
    setActive(best)
  }

  // Com poucos minutos de histórico, só a hora e o minuto se repetiriam no eixo.
  const clock = formatTime ?? (last - first < 10 * 60_000 ? timeWithSeconds : timeOfDay)
  const labels = Math.max(2, Math.min(6, Math.floor(plotWidth / 90)))
  const at = active === null ? null : times[active]!

  return (
    <div ref={ref} className="relative" style={{ height }}>
      {width > 0 && (
        <svg
          width={width}
          height={height}
          role="img"
          aria-label={label}
          tabIndex={0}
          className="block touch-pan-y rounded-field"
          onPointerMove={(event) => nearest(event.clientX)}
          onPointerDown={(event) => nearest(event.clientX)}
          onPointerLeave={() => setActive(null)}
          onBlur={() => setActive(null)}
          onKeyDown={(event) => {
            const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
            if (!step) return
            event.preventDefault()
            setActive((current) => Math.max(0, Math.min(times.length - 1, (current ?? times.length - 1) + step)))
          }}
        >
          <clipPath id={clip}>
            <rect x={PAD.left} y={PAD.top - 4} width={plotWidth} height={plotHeight + 8} />
          </clipPath>
          {[0, 0.5, 1].map((part) => (
            <g key={part}>
              <line x1={PAD.left} x2={width - PAD.right} y1={y(max * part)} y2={y(max * part)} stroke="var(--line)" />
              <text x={PAD.left - 8} y={y(max * part) + 4} textAnchor="end" className="fill-soft text-xs tabular-nums">
                {format(max * part)}
              </text>
            </g>
          ))}
          {Array.from({ length: labels }, (_, index) => {
            const time = first + ((last - first) * index) / (labels - 1)
            return (
              <text
                key={index}
                x={x(time)}
                y={height - 6}
                textAnchor={index === 0 ? 'start' : index === labels - 1 ? 'end' : 'middle'}
                className="fill-soft text-xs tabular-nums"
              >
                {clock(new Date(time).toISOString())}
              </text>
            )
          })}
          <g clipPath={`url(#${clip})`}>
            {series.map(({ key, color, values }) =>
              runs(values).map((run, index) => (
                <g key={`${key}-${index}`}>
                  {series.length === 1 && run.length > 1 && (
                    <path d={`${line(run)}L${run.at(-1)![0]} ${y(0)}L${run[0]![0]} ${y(0)}Z`} fill={color} opacity={0.1} />
                  )}
                  {run.length > 1 ? (
                    <path d={line(run)} fill="none" stroke={color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
                  ) : (
                    <circle cx={run[0]![0]} cy={run[0]![1]} r={2.5} fill={color} />
                  )}
                </g>
              )),
            )}
          </g>
          {at !== null && (
            <g>
              <line x1={x(at)} x2={x(at)} y1={PAD.top} y2={PAD.top + plotHeight} stroke="var(--faint)" />
              {series.map(({ key, color, values }) => {
                const value = values[active!]
                return value == null ? null : (
                  <circle key={key} cx={x(at)} cy={y(value)} r={4.5} fill={color} stroke="var(--panel)" strokeWidth={2} />
                )
              })}
            </g>
          )}
        </svg>
      )}
      {at !== null && (
        <div
          className="pointer-events-none absolute top-1 z-10 rounded-field border border-line bg-raised px-3 py-2 text-sm shadow-lg"
          style={x(at) > width / 2 ? { right: width - x(at) + 12 } : { left: x(at) + 12 }}
        >
          <p className="mb-1 text-soft tabular-nums">{clock(new Date(at).toISOString())}</p>
          {series.map(({ key, label: name, color, values }) => (
            <p key={key} className="flex items-center gap-2 whitespace-nowrap">
              <span aria-hidden className="h-0.5 w-3.5 rounded" style={{ background: color }} />
              <span className="font-semibold tabular-nums">{values[active!] == null ? 'sem dado' : format(values[active!]!)}</span>
              <span className="text-soft">{name}</span>
            </p>
          ))}
        </div>
      )}
    </div>
  )
}

export function Legend({ items }: { items: { label: string; color: string; value?: ReactNode }[] }) {
  return (
    <ul className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
      {items.map(({ label, color, value }) => (
        <li key={label} className="flex items-center gap-2">
          <span aria-hidden className="h-0.5 w-4 rounded" style={{ background: color }} />
          <span className="text-soft">{label}</span>
          {value !== undefined && <span className="font-semibold">{value}</span>}
        </li>
      ))}
    </ul>
  )
}

/** Medidor de 0 a 100. A cor só muda quando o valor exige atenção. */
export function Meter({ value, label, warn = 80, danger = 95 }: { value: number; label: string; warn?: number; danger?: number }) {
  const color = value >= danger ? 'var(--critical)' : value >= warn ? 'var(--attention)' : 'var(--series-1)'
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(value)}
      className="h-2 overflow-hidden rounded-full"
      style={{ background: `color-mix(in oklab, ${color} 22%, var(--panel))` }}
    >
      <div
        className={cx('h-full rounded-full transition-[width] duration-700')}
        style={{ width: `${Math.max(0, Math.min(100, value))}%`, background: color }}
      />
    </div>
  )
}
