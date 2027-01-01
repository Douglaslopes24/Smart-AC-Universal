import { Plus, X } from 'lucide-react'
import { useId, useRef, useState, type ReactNode } from 'react'
import { cx } from '@/lib/cx'
import type { Schedule } from '@/lib/types'
import { weekDays } from '@/lib/zones'
import { Button, control, FieldShell } from './ui'

const units = [
  { value: 1, label: 'segundos' },
  { value: 60, label: 'minutos' },
  { value: 3600, label: 'horas' },
]
/** A maior unidade em que o tempo é um número inteiro. */
const unitOf = (seconds: number | null) => units.findLast((unit) => seconds && seconds % unit.value === 0)?.value ?? 60

/** Um tempo, com a unidade ao lado. Em branco quer dizer ``null``. */
export function DurationField({
  label,
  hint,
  error,
  value,
  onChange,
  min,
  max,
  required,
  placeholder,
  className,
}: {
  label: string
  hint?: string
  error?: string
  value: number | null
  onChange: (seconds: number | null) => void
  min: number
  max: number
  required?: boolean
  placeholder?: string
  className?: string
}) {
  const [unit, setUnit] = useState(() => unitOf(value))
  const [text, setText] = useState(() => (value === null ? '' : String(value / unitOf(value))))
  const send = (next: string, size: number) => onChange(next.trim() === '' ? null : Math.round(Number(next) * size))
  return (
    <FieldShell {...{ label, hint, error, className }}>
      {({ id, describedBy, invalid }) => (
        <div className="grid grid-cols-[minmax(5rem,1fr)_minmax(7.5rem,1fr)] gap-2">
          <input
            id={id}
            type="number"
            inputMode="numeric"
            required={required}
            min={Math.ceil(min / unit)}
            max={Math.floor(max / unit)}
            value={text}
            placeholder={placeholder}
            aria-describedby={describedBy}
            aria-invalid={invalid || undefined}
            onChange={(event) => {
              setText(event.target.value)
              send(event.target.value, unit)
            }}
            className={cx(control, invalid ? 'border-critical' : 'border-line')}
          />
          <select
            aria-label={`${label}: unidade`}
            value={unit}
            onChange={(event) => {
              setUnit(Number(event.target.value))
              send(text, Number(event.target.value))
            }}
            className={cx(control, 'border-line')}
          >
            {units.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </div>
      )}
    </FieldShell>
  )
}

const MOST = 14
export const night: Schedule = { days: [0, 1, 2, 3, 4, 5, 6], start: '22:00', end: '06:00' }
const choice = 'flex min-h-11 items-center gap-2.5 text-[0.95rem]'

/** Dias e horas de uma faixa. ``head`` é o que mais ela tiver, em cima. */
export function ScheduleRow<T extends Schedule>({
  value,
  number,
  head,
  onChange,
  onRemove,
}: {
  value: T
  number: number
  head?: ReactNode
  onChange: (value: T) => void
  onRemove?: () => void
}) {
  const toggle = (day: number) => {
    const days = value.days.includes(day) ? value.days.filter((item) => item !== day) : [...value.days, day].sort((a, b) => a - b)
    // Uma faixa sem nenhum dia não valeria nunca.
    if (days.length) onChange({ ...value, days })
  }
  const overnight = value.start >= value.end
  const clock = (key: 'start' | 'end', label: string) => (
    <input
      type="time"
      required
      aria-label={`${label} do horário ${number}`}
      value={value[key]}
      onChange={(event) => onChange({ ...value, [key]: event.target.value.slice(0, 5) })}
      className={cx(control, 'w-auto min-w-0 flex-1 border-line')}
    />
  )
  return (
    <li className="grid content-start gap-2 rounded-field border border-line p-3">
      {head}
      <div role="group" aria-label={`Dias do horário ${number}`} className="grid grid-cols-7 gap-1">
        {weekDays.map((day) => (
          <button
            key={day.value}
            type="button"
            aria-pressed={value.days.includes(day.value)}
            onClick={() => toggle(day.value)}
            className={cx(
              'min-h-10 rounded-[6px] border text-sm font-medium',
              value.days.includes(day.value) ? 'border-lens bg-lens-wash text-ink' : 'border-line text-soft hover:border-faint',
            )}
          >
            {day.label}
          </button>
        ))}
      </div>
      <div className="flex items-center gap-2">
        {clock('start', 'Começo')}
        <span className="text-sm text-soft">até</span>
        {clock('end', 'Fim')}
      </div>
      {(overnight || onRemove) && (
        <div className="flex items-center gap-2">
          {overnight && <p className="text-sm text-soft">Termina no dia seguinte.</p>}
          {onRemove && (
            <Button small variant="ghost" icon={X} aria-label={`Tirar o horário ${number}`} onClick={onRemove} className="-my-1 -mr-2 ml-auto">
              Tirar
            </Button>
          )}
        </div>
      )}
    </li>
  )
}

/** O tempo todo, ou só em alguns dias e horários. Uma lista vazia quer dizer o tempo todo. */
export function ScheduleField({ legend, hint, error, value, onChange }: { legend: string; hint?: string; error?: string; value: Schedule[]; onChange: (value: Schedule[]) => void }) {
  // Quem volta para "o tempo todo" e muda de ideia não precisa marcar tudo de novo.
  const kept = useRef(value.length ? value : [night])
  const name = useId()
  const change = (next: Schedule[]) => {
    if (next.length) kept.current = next
    onChange(next)
  }
  return (
    <fieldset className="grid min-w-0 content-start gap-1">
      <legend className="text-sm font-medium">{legend}</legend>
      <div className="flex flex-wrap gap-x-5">
        <label className={choice}>
          <input type="radio" name={name} checked={!value.length} onChange={() => change([])} className="size-5 accent-lens" />
          O tempo todo
        </label>
        <label className={choice}>
          <input type="radio" name={name} checked={value.length > 0} onChange={() => change(kept.current)} className="size-5 accent-lens" />
          Em horários marcados
        </label>
      </div>
      {value.length > 0 && (
        <>
          <ul className="grid gap-2">
            {value.map((item, index) => (
              <ScheduleRow
                key={index}
                number={index + 1}
                value={item}
                onChange={(next) => change(value.map((old, other) => (other === index ? next : old)))}
                // Tirar o único horário é o mesmo que escolher "o tempo todo".
                onRemove={value.length > 1 ? () => change(value.filter((_, other) => other !== index)) : undefined}
              />
            ))}
          </ul>
          {value.length < MOST && (
            <div>
              <Button small icon={Plus} variant="ghost" onClick={() => change([...value, night])}>
                Outro horário
              </Button>
            </div>
          )}
        </>
      )}
      {(error ?? hint) && <p className={cx('text-sm', error ? 'text-critical' : 'text-soft')}>{error ?? hint}</p>}
    </fieldset>
  )
}
