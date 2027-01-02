import { Fragment, useRef, useState, type ReactNode } from 'react'
import { cx } from '@/lib/cx'

const HOURS = Array.from({ length: 24 }, (_, hour) => hour)
/** Uma cor só, do quase nada ao máximo. */
const STEPS = [20, 38, 58, 79, 100]
const shade = (step: number) => `color-mix(in oklab, var(--series-1) ${STEPS[step]}%, var(--panel))`
const stepOf = (value: number, top: number) => Math.min(STEPS.length - 1, Math.floor((value / top) * STEPS.length))

export const hourName = (hour: number) => `${hour}h às ${(hour + 1) % 24}h`

export interface Cell {
  day: number
  hour: number
}

/**
 * Dias da semana por horas do dia. No computador as horas correm para o lado. No celular, para baixo, como em uma
 * agenda: assim cada quadrado continua grande o bastante para o dedo.
 */
export function WeekMap({
  days,
  values,
  format,
  label,
  selected,
  onSelect,
  children,
}: {
  days: { short: string; name: string }[]
  /** Uma lista por dia, com 24 valores. ``null`` é o que não foi observado. */
  values: (number | null)[][]
  format: (value: number) => string
  label: string
  selected?: Cell
  onSelect: (cell: Cell) => void
  /** O que fazer com a hora escolhida. Aparece ao lado do valor dela. */
  children?: ReactNode
}) {
  const grid = useRef<HTMLDivElement>(null)
  const [active, setActive] = useState<Cell | null>(null)
  const top = Math.max(0, ...values.flat().map((value) => value ?? 0))
  const entry = selected ?? { day: 0, hour: 0 }
  const shown = active ?? selected
  const value = shown && (values[shown.day]?.[shown.hour] ?? null)

  const move = (day: number, hour: number, key: string) => {
    // No celular a agenda está deitada: as setas seguem o que se vê.
    const upright = getComputedStyle(grid.current!).gridAutoFlow.startsWith('column')
    const beside = ['ArrowRight', 'ArrowLeft']
    const below = ['ArrowDown', 'ArrowUp']
    const step = (keys: string[]) => (key === keys[0] ? 1 : key === keys[1] ? -1 : 0)
    const within = (place: number, last: number) => Math.max(0, Math.min(last, place))
    const next = { day: within(day + step(upright ? beside : below), 6), hour: within(hour + step(upright ? below : beside), 23) }
    if (next.day === day && next.hour === hour) return false
    grid.current!.querySelector<HTMLButtonElement>(`[data-cell="${next.day}-${next.hour}"]`)?.focus()
    return true
  }

  return (
    <div>
      <div
        ref={grid}
        role="group"
        aria-label={label}
        onPointerLeave={() => setActive(null)}
        className="grid grid-flow-col grid-cols-[2.25rem_repeat(7,minmax(0,1fr))] grid-rows-[auto_repeat(24,1.25rem)] gap-0.5 sm:grid-flow-row sm:grid-cols-[2.5rem_repeat(24,minmax(0,1fr))] sm:grid-rows-none sm:auto-rows-[1.75rem]"
      >
        <span aria-hidden />
        {HOURS.map((hour) => (
          <span key={hour} aria-hidden className="self-center text-xs whitespace-nowrap text-soft tabular-nums sm:self-end">
            {hour % 3 === 0 && `${hour}h`}
          </span>
        ))}
        {days.map(({ short, name }, day) => (
          <Fragment key={short}>
            <span aria-hidden className="self-center text-center text-sm text-soft sm:text-left">
              {short}
            </span>
            {HOURS.map((hour) => {
              const value = values[day]?.[hour] ?? null
              const chosen = selected?.day === day && selected.hour === hour
              return (
                <button
                  key={hour}
                  type="button"
                  data-cell={`${day}-${hour}`}
                  data-value={value ?? undefined}
                  tabIndex={day === entry.day && hour === entry.hour ? 0 : -1}
                  aria-pressed={chosen}
                  aria-label={`${name}, ${hourName(hour)}: ${value === null ? 'sem registro' : format(value)}`}
                  onClick={() => onSelect({ day, hour })}
                  onPointerEnter={() => setActive({ day, hour })}
                  onFocus={() => setActive({ day, hour })}
                  onBlur={() => setActive(null)}
                  onKeyDown={(event) => {
                    if (event.key.startsWith('Arrow') && move(day, hour, event.key)) event.preventDefault()
                  }}
                  className={cx(
                    'min-w-0 rounded-[3px] hover:outline-2 hover:outline-ink focus-visible:outline-offset-0',
                    chosen && 'outline-2 outline-ink',
                    !value && 'border border-line',
                    value === null && 'border-dashed',
                  )}
                  style={value ? { background: shade(stepOf(value, top)) } : undefined}
                />
              )
            })}
          </Fragment>
        ))}
      </div>
      <div className="mt-3 flex min-h-11 flex-wrap items-center justify-between gap-x-6 gap-y-2 text-sm">
        {/* O valor aparece sempre no mesmo lugar: uma dica ao lado do dedo cobriria os quadrados vizinhos. */}
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <p aria-hidden className="text-soft">
            {shown ? (
              <>
                <span className="inline-block text-ink first-letter:uppercase">{days[shown.day]!.name}</span>, {hourName(shown.hour)}:{' '}
                <span className="font-semibold text-ink">{value === null ? 'sem registro' : format(value!)}</span>
              </>
            ) : (
              'Toque em uma hora para ver o valor dela.'
            )}
          </p>
          {selected && (!active || (active.day === selected.day && active.hour === selected.hour)) && children}
        </div>
        {top > 0 && (
          <p className="flex items-center gap-2 text-soft">
            <span>nada</span>
            <span aria-hidden className="flex gap-0.5">
              <span className="size-3.5 rounded-[3px] border border-line" />
              {STEPS.map((_, step) => (
                <span key={step} className="size-3.5 rounded-[3px]" style={{ background: shade(step) }} />
              ))}
            </span>
            <span>{format(top)}</span>
          </p>
        )}
      </div>
    </div>
  )
}
