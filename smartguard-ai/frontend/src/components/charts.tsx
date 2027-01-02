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

export interface Column {
  key: string
  /** Texto do eixo. */
  label: string
  /** Nome completo, na dica e para leitores de tela: "14h às 15h". */
  name: string
  /** ``null`` para o que ainda não aconteceu. */
  value: number | null
  detail?: string
}

/** Topo do eixo em um número redondo e par, para que a metade dele também seja inteira. */
export function niceTop(value: number): number {
  if (value <= 4) return 4
  const unit = 10 ** Math.floor(Math.log10(value))
  return [1, 2, 4, 6, 8, 10].map((step) => step * unit).find((top) => top >= value && top % 2 === 0) ?? value
}

/** Colunas de uma única medida. Cada uma é um botão: mostra o valor ao passar e escolhe o período ao tocar. */
export function ColumnChart({
  columns,
  format,
  axis = format,
  label,
  selected,
  onSelect,
  every,
  height = 190,
}: {
  columns: Column[]
  format: (value: number) => string
  /** Como escrever os valores dentro do gráfico, quando com a unidade eles não caberiam. */
  axis?: (value: number) => string
  label: string
  selected?: string | null
  onSelect: (key: string) => void
  /** De quantas em quantas colunas o eixo leva texto. */
  every: number
  height?: number
}) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [active, setActive] = useState<number | null>(null)
  const buttons = useRef<(HTMLButtonElement | null)[]>([])
  const values = columns.map((column) => column.value ?? 0)
  const highest = Math.max(0, ...values)
  const top = niceTop(highest)
  const peak = highest > 0 ? values.indexOf(highest) : -1
  const slot = Math.max(0, width - PAD.left) / Math.max(1, columns.length)
  const chosen = columns.findIndex((column) => column.key === selected)
  const open = columns.findLastIndex((column) => column.value !== null)
  const entry = chosen >= 0 ? chosen : open
  const column = active === null ? undefined : columns[active]

  const move = (from: number, step: number) => {
    const next = Math.max(0, Math.min(open, from + step))
    buttons.current[next]?.focus()
  }
  return (
    <div ref={ref} className="relative" style={{ height }} onPointerLeave={() => setActive(null)}>
      {[0, 0.5, 1].map((part) => (
        <div key={part} className="absolute right-0 left-0 flex items-center" style={{ bottom: PAD.bottom + part * (height - PAD.top - PAD.bottom) - 8, height: 16 }}>
          <span className="w-[34px] text-right text-xs text-soft tabular-nums">{axis(top * part)}</span>
          <span className="ml-2 h-px flex-1 bg-line" />
        </div>
      ))}
      <div
        role="group"
        aria-label={label}
        className="absolute right-0 flex items-stretch"
        style={{ left: PAD.left, top: 0, bottom: PAD.bottom }}
      >
        {columns.map(({ key, name, value, detail }, index) => (
          <button
            key={key}
            ref={(node) => {
              buttons.current[index] = node
            }}
            type="button"
            disabled={value === null}
            tabIndex={index === entry ? 0 : -1}
            aria-pressed={selected === undefined ? undefined : key === selected}
            aria-label={`${name}: ${format(value ?? 0)}${detail ? `, ${detail}` : ''}`}
            data-value={value ?? undefined}
            onClick={() => onSelect(key)}
            onPointerEnter={() => setActive(index)}
            onFocus={() => setActive(index)}
            onBlur={() => setActive(null)}
            onKeyDown={(event) => {
              const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
              if (!step) return
              event.preventDefault()
              move(index, step)
            }}
            className={cx('relative flex min-w-0 flex-1 items-end justify-center rounded-t-[4px]', active === index && 'bg-raised/70')}
          >
            {value !== null && value > 0 && (
              <span
                className={cx('block rounded-t-[4px] bg-[var(--series-1)] transition-[height]', chosen >= 0 && index !== chosen && 'opacity-40')}
                style={{
                  width: Math.min(24, Math.max(2, slot - 2)),
                  height: `max(2px, ${(value / top) * (1 - PAD.top / (height - PAD.bottom)) * 100}%)`,
                }}
              />
            )}
            {index === peak && active === null && slot * 2 > 24 && (
              <span
                aria-hidden
                className="absolute text-xs font-semibold tabular-nums"
                style={{ bottom: `calc(${(highest / top) * (1 - PAD.top / (height - PAD.bottom)) * 100}% + 2px)` }}
              >
                {axis(highest)}
              </span>
            )}
          </button>
        ))}
      </div>
      <div aria-hidden className="absolute right-0 bottom-0 flex" style={{ left: PAD.left, height: PAD.bottom }}>
        {columns.map(({ key, label: text }, index) => (
          <span key={key} className="relative flex-1">
            {index % every === 0 && <span className="absolute top-1.5 left-1/2 -translate-x-1/2 text-xs whitespace-nowrap text-soft tabular-nums">{text}</span>}
          </span>
        ))}
      </div>
      {column && column.value !== null && (
        <div
          className="pointer-events-none absolute top-0 z-10 rounded-field border border-line bg-raised px-3 py-2 text-sm whitespace-nowrap shadow-lg"
          style={active! > columns.length / 2 ? { right: (columns.length - active!) * slot + 6 } : { left: PAD.left + (active! + 1) * slot + 6 }}
        >
          <p className="text-soft">{column.name}</p>
          <p className="font-semibold">{format(column.value)}</p>
          {column.detail && <p className="text-soft">{column.detail}</p>}
        </div>
      )}
    </div>
  )
}
