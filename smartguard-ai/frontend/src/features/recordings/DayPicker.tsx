import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react'
import { useState } from 'react'
import { Button, Dialog, IconButton } from '@/components/ui'
import { cx } from '@/lib/cx'
import { dayName, monthName } from '@/lib/format'
import { dayOf, monthGrid, shiftMonth } from '@/lib/zoned'

const WEEK = ['D', 'S', 'T', 'Q', 'Q', 'S', 'S']

/** Escolhe o dia. Só os dias que têm algo para mostrar podem ser abertos. */
export function DayPicker({
  day,
  days,
  onChange,
  note = 'Os dias destacados têm gravação.',
}: {
  day: string
  days: string[]
  onChange: (day: string) => void
  note?: string
}) {
  const [open, setOpen] = useState(false)
  const [month, setMonth] = useState(day.slice(0, 7))
  const today = dayOf(Date.now())
  const available = new Set(days)
  const before = days.filter((item) => item < day).at(-1)
  const after = days.find((item) => item > day)
  const name = day === today ? 'Hoje' : dayName(day, 'short')
  const [first, last] = [days[0] ?? today, days.at(-1) ?? today]
  return (
    <div className="flex items-center">
      <IconButton label="Dia anterior" icon={ChevronLeft} disabled={!before} onClick={() => before && onChange(before)} />
      <Button
        icon={CalendarDays}
        aria-label={`${name}: ${dayName(day)}. Escolher outro dia`}
        onClick={() => {
          setMonth(day.slice(0, 7))
          setOpen(true)
        }}
        className="min-w-36"
      >
        {name}
      </Button>
      <IconButton label="Próximo dia" icon={ChevronRight} disabled={!after} onClick={() => after && onChange(after)} />
      <Dialog open={open} onClose={() => setOpen(false)} title="Escolha o dia" description={note}>
        <div className="mb-2 flex items-center justify-between">
          <IconButton label="Mês anterior" icon={ChevronLeft} disabled={month <= first.slice(0, 7)} onClick={() => setMonth(shiftMonth(month, -1))} />
          <p aria-live="polite" className="font-semibold first-letter:uppercase">
            {monthName(month)}
          </p>
          <IconButton label="Próximo mês" icon={ChevronRight} disabled={month >= last.slice(0, 7)} onClick={() => setMonth(shiftMonth(month, 1))} />
        </div>
        <div className="mx-auto grid max-w-sm grid-cols-7 gap-1 text-center">
          {WEEK.map((letter, index) => (
            <span key={index} aria-hidden className="py-1 text-xs text-soft">
              {letter}
            </span>
          ))}
          {monthGrid(month)
            .flat()
            .map((cell, index) =>
              cell ? (
                <button
                  key={cell.day}
                  type="button"
                  disabled={!available.has(cell.day)}
                  aria-label={dayName(cell.day)}
                  aria-current={cell.day === day ? 'date' : undefined}
                  onClick={() => {
                    onChange(cell.day)
                    setOpen(false)
                  }}
                  className={cx(
                    'min-h-11 rounded-field text-[0.95rem] tabular-nums disabled:text-faint/60',
                    cell.day === day
                      ? 'bg-lens font-bold text-lens-ink'
                      : available.has(cell.day) && 'bg-raised font-semibold text-ink hover:brightness-125',
                    cell.day === today && cell.day !== day && 'outline outline-1 outline-lens',
                  )}
                >
                  {cell.number}
                </button>
              ) : (
                <span key={`vazio-${index}`} />
              ),
            )}
        </div>
      </Dialog>
    </div>
  )
}
