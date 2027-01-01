import { ChevronLeft, ChevronRight, Lock, SkipBack, SkipForward } from 'lucide-react'
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { useWidth } from '@/components/charts'
import { IconButton } from '@/components/ui'
import { levels, LEVELS } from '@/lib/behavior'
import { cx } from '@/lib/cx'
import { timeOfDay, timeWithSeconds } from '@/lib/format'
import type { BehaviorMark, Level, PassageMark, Period, RecordingTimeline } from '@/lib/types'
import { dayBounds } from '@/lib/zoned'

const MINUTE = 60_000
const HOUR = 60 * MINUTE
export const ZOOMS = [
  { value: 0, label: '24 h' },
  { value: 6 * HOUR, label: '6 h' },
  { value: HOUR, label: '1 h' },
  { value: 10 * MINUTE, label: '10 min' },
]
const STEPS = [10_000, 30_000, MINUTE, 2 * MINUTE, 5 * MINUTE, 10 * MINUTE, 30 * MINUTE, HOUR, 2 * HOUR, 3 * HOUR, 6 * HOUR]

/** Marcas de horário em números redondos, no máximo ``limit`` delas. */
export function ticks(from: number, to: number, origin: number, limit: number): { step: number; times: number[] } {
  const step = STEPS.find((value) => (to - from) / value <= limit) ?? 6 * HOUR
  const times: number[] = []
  for (let time = origin + Math.ceil((from - origin) / step) * step; time <= to; time += step) times.push(time)
  return { step, times }
}

/** Mantém a janela dentro do dia. */
export const windowAt = (from: number, length: number, [begin, end]: [number, number]): number =>
  Math.max(begin, Math.min(from, end - length))

export interface Selection {
  from: number
  to: number
}

type Interval = [number, number]
const epoch = (period: Period): Interval => [Date.parse(period.started_at), Date.parse(period.ended_at)]

/** Junta marcas separadas por menos de ``gap``: em um dia inteiro elas ficariam menores do que um ponto da tela. */
export function joinMarks(marks: Interval[], gap: number): Interval[] {
  const joined: Interval[] = []
  for (const [start, end] of marks) {
    const last = joined.at(-1)
    if (last && start - last[1] < gap) last[1] = Math.max(last[1], end)
    else joined.push([start, end])
  }
  return joined
}

/** Acontecimentos que ficariam um em cima do outro viram uma marca só, no mais grave deles. Recebe em ordem de horário. */
export function joinEvents(events: Pick<BehaviorMark, 'occurred_at' | 'level'>[], gap: number): { at: number; level: Level }[] {
  const joined: { at: number; level: Level }[] = []
  let first = -Infinity
  for (const { occurred_at, level } of events) {
    const at = Date.parse(occurred_at)
    const last = joined.at(-1)
    if (!last || at - first >= gap) {
      joined.push({ at, level })
      first = at
    } else if (LEVELS.indexOf(level) > LEVELS.indexOf(last.level)) Object.assign(last, { at, level })
  }
  return joined
}

/** O vídeo volta um pouco, para a pessoa aparecer entrando em cena. */
const LEAD = 2000
/** De onde tocar para ver cada pessoa. Quem passou enquanto nada era gravado fica de fora. */
export const startsOf = (people: Interval[], recorded: Interval[]): number[] =>
  people.flatMap(([start, end]) => {
    const span = recorded.find(([from, to]) => to > start - LEAD && from < end)
    return span ? [Math.max(span[0], start - LEAD)] : []
  })

/** Onde está a pessoa seguinte (1) ou a anterior (-1). Sem posição atual, a primeira ou a última do dia. */
export function jumpTarget(starts: number[], at: number | null, direction: 1 | -1): number | undefined {
  if (at === null) return direction > 0 ? starts[0] : starts.at(-1)
  // Voltar logo depois de um salto leva à pessoa de antes, e não à mesma.
  return direction > 0 ? starts.find((start) => start > at + 500) : starts.findLast((start) => start < at - 3000)
}

/** Dia inteiro da câmera em uma faixa: onde há gravação, o que está protegido e o que aconteceu. */
export function Timeline({
  day,
  data,
  marks,
  events = [],
  at,
  jumps,
  now,
  selection,
  onSeek,
}: {
  day: string
  data: RecordingTimeline | undefined
  /** Quando a IA viu alguém ou algo. */
  marks?: PassageMark[]
  /** O que o sistema percebeu no comportamento de alguém. */
  events?: BehaviorMark[]
  at: number | null
  jumps: number
  now: number
  selection: Selection | null
  onSeek: (at: number) => void
}) {
  const bounds = dayBounds(day)
  const [begin, end] = bounds
  const [track, width] = useWidth<HTMLDivElement>()
  // Quem chega por um horário exato quer ver o que há em volta dele, e não o dia inteiro.
  const [zoom, setZoom] = useState(() => (at !== null && at >= begin && at <= end ? HOUR : 0))
  const [start, setStart] = useState(() => (at === null ? begin : windowAt(at - HOUR / 2, HOUR, bounds)))
  const [drag, setDrag] = useState<number | null>(null)
  const [hover, setHover] = useState<number | null>(null)
  const following = useRef(true)

  const length = zoom || end - begin
  const from = zoom ? windowAt(start, length, bounds) : begin
  const to = from + length
  const inDay = at !== null && at >= begin && at <= end
  const last = Math.min(end, now)

  const center = (time: number, size = length) => setStart(windowAt(time - size / 2, size, bounds))
  // Um salto traz a janela junto. Tocando, ela acompanha o cursor só se ele estava à vista.
  useEffect(() => {
    if (inDay && (at < from || at > to)) center(at)
    following.current = true
    // Só quando há um salto ou o dia muda.
  }, [jumps, day])
  useEffect(() => {
    if (!zoom || !inDay) return
    const visible = at >= from && at <= to
    if (!visible && following.current) setStart(windowAt(at - length * 0.1, length, bounds))
    // Acompanha o cursor.
  }, [at])

  const timeAt = (clientX: number) => {
    const box = track.current!.getBoundingClientRect()
    const time = from + ((clientX - box.left) / Math.max(1, box.width)) * length
    return Math.max(begin, Math.min(time, last))
  }
  const place = (a: number, b: number) => {
    const left = Math.max(a, from)
    const right = Math.min(b, to)
    return right <= left ? null : { left: `${((left - from) / length) * 100}%`, width: `${((right - left) / length) * 100}%` }
  }
  const pan = (direction: number) => {
    const next = windowAt(from + direction * length * 0.8, length, bounds)
    following.current = at !== null && at >= next && at <= next + length
    setStart(next)
  }
  const spans = data?.spans.map(epoch) ?? []

  const onKeyDown = (event: KeyboardEvent) => {
    const steps: Record<string, number> = {
      ArrowRight: 10_000, ArrowUp: 10_000, ArrowLeft: -10_000, ArrowDown: -10_000, PageUp: 10 * MINUTE, PageDown: -10 * MINUTE,
    }
    const step = steps[event.key]
    const base = at !== null && inDay ? at : (spans.at(-1)?.[1] ?? last)
    const target = step ? base + step : event.key === 'Home' ? spans[0]?.[0] : event.key === 'End' ? (spans.at(-1)?.[1] ?? last) - 10_000 : undefined
    if (target === undefined) return
    event.preventDefault()
    onSeek(Math.max(begin, Math.min(target, last)))
  }
  const pointer = {
    onPointerDown: (event: PointerEvent) => {
      if (event.button !== 0) return
      event.currentTarget.setPointerCapture(event.pointerId)
      setDrag(timeAt(event.clientX))
    },
    onPointerMove: (event: PointerEvent) => {
      const time = timeAt(event.clientX)
      if (drag !== null) setDrag(time)
      else if (event.pointerType === 'mouse') setHover(time)
    },
    onPointerUp: (event: PointerEvent) => {
      if (drag === null) return
      setDrag(null)
      setHover(null)
      onSeek(timeAt(event.clientX))
    },
    onPointerCancel: () => setDrag(null),
    onPointerLeave: () => setHover(null),
  }

  const { step, times } = ticks(from, to, begin, Math.max(2, Math.floor(width / 64)))
  const clock = step < MINUTE ? timeWithSeconds : timeOfDay
  const cursor = drag ?? (inDay ? at : null)
  const bubble = drag ?? hover
  const percent = (time: number) => `${((time - from) / length) * 100}%`
  const chosen = selection && place(selection.from, selection.to)
  const past = place(begin, last)

  const people = marks?.filter((mark) => mark.group === 'person').map(epoch) ?? []
  const others = marks?.filter((mark) => mark.group !== 'person').map(epoch) ?? []
  const lanes = people.length + others.length > 0
  const gap = (2 * length) / Math.max(1, width)
  const stops = startsOf(people, spans)
  const [before, after] = [jumpTarget(stops, inDay ? at : null, -1), jumpTarget(stops, inDay ? at : null, 1)]
  const shown = new Set(events.map((event) => event.level))
  const moments = data?.clips.filter((clip) => clip.kind === 'moment') ?? []

  return (
    <div>
      <div
        ref={track}
        role="slider"
        tabIndex={0}
        aria-label="Linha do tempo"
        aria-valuemin={0}
        aria-valuemax={Math.round((end - begin) / 1000)}
        aria-valuenow={inDay ? Math.round((at - begin) / 1000) : 0}
        aria-valuetext={inDay ? timeWithSeconds(new Date(at).toISOString()) : 'Nenhum horário escolhido'}
        onKeyDown={onKeyDown}
        {...pointer}
        className={cx('relative cursor-pointer touch-pan-y overflow-hidden rounded-field select-none', lanes ? 'h-[5.75rem]' : 'h-[4.75rem]')}
      >
        {past && <div className="absolute top-3 h-9 rounded-[3px] bg-deep" style={past} />}
        {spans.map(([a, b]) => {
          const box = place(a, b)
          return box && <div key={a} data-span className="absolute top-3 h-9 min-w-px bg-[var(--series-1)] opacity-70" style={box} />
        })}
        {data?.locks.map((lock) => {
          const box = place(...epoch(lock))
          return (
            box && (
              <div key={lock.id} className="absolute top-3 h-9 min-w-0.5 overflow-hidden border-t-[5px] border-ok" style={box}>
                <Lock aria-hidden className="mt-0.5 ml-0.5 size-3.5 text-white" />
              </div>
            )
          )
        })}
        {moments.map((clip) => {
          const time = Date.parse(clip.occurred_at)
          return time < from || time > to ? null : (
            <div key={clip.id} data-moment className="absolute top-0 h-12 w-0.5 -translate-x-1/2 bg-ink" style={{ left: percent(time) }}>
              <span className="absolute top-0 left-1/2 size-2 -translate-x-1/2 bg-ink" />
            </div>
          )
        })}
        {joinEvents(events, 4 * gap).map(({ at: time, level }) =>
          time < from || time > to ? null : (
            <div key={time} data-event={level} className={cx('absolute top-0 h-12 w-0.5 -translate-x-1/2', levels[level].fill)} style={{ left: percent(time) }}>
              <span className={cx('absolute top-0 left-1/2 size-2.5 -translate-x-1/2 rounded-full', levels[level].fill)} />
            </div>
          ),
        )}
        {lanes &&
          [
            { key: 'person', list: people, look: 'top-[3.2rem] bg-ink' },
            { key: 'other', list: others, look: 'top-[3.7rem] bg-faint' },
          ].map(({ key, list, look }) =>
            joinMarks(list, gap).map(([a, b]) => {
              const box = place(a, b)
              return box && <div key={`${key}-${a}`} data-mark={key} className={cx('absolute h-1.5 min-w-0.5 rounded-[1px]', look)} style={box} />
            }),
          )}
        {chosen && <div className="absolute top-2 h-11 border-x-2 border-ink bg-ink/20" style={chosen} />}
        {times.map((time) => (
          <div key={time} className={cx('absolute h-1.5 w-px bg-faint', lanes ? 'top-16' : 'top-12')} style={{ left: percent(time) }}>
            <span
              className={cx(
                'absolute top-2 text-xs text-soft tabular-nums',
                time - from < length * 0.02 ? 'left-0' : to - time < length * 0.03 ? 'right-1' : 'left-0 -translate-x-1/2',
              )}
            >
              {clock(new Date(time).toISOString())}
            </span>
          </div>
        ))}
        {cursor !== null && cursor >= from && cursor <= to && (
          <div className="absolute top-0 h-14 w-[3px] -translate-x-1/2 rounded-full bg-ink shadow-[0_0_0_1px_var(--bg)]" style={{ left: percent(cursor) }} />
        )}
        {bubble !== null && (
          <span
            className={cx(
              'pointer-events-none absolute top-4 rounded-[5px] bg-ink px-1.5 py-0.5 text-xs font-semibold text-bg tabular-nums',
              bubble - from > length / 2 ? '-translate-x-[calc(100%+0.5rem)]' : 'translate-x-2',
            )}
            style={{ left: percent(bubble) }}
          >
            {timeWithSeconds(new Date(bubble).toISOString())}
          </span>
        )}
      </div>
      <div className="mt-1 flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-soft">
          <li className="flex items-center gap-1.5">
            <span aria-hidden className="h-3 w-4 rounded-[2px] bg-[var(--series-1)] opacity-70" /> Gravado
          </li>
          <li className="flex items-center gap-1.5">
            <span aria-hidden className="h-3 w-4 rounded-[2px] border-t-4 border-ok bg-[var(--series-1)]/70" /> Protegido
          </li>
          {moments.length > 0 && (
            <li className="flex items-center gap-1.5">
              <span aria-hidden className="size-2 bg-ink" /> Momento salvo
            </li>
          )}
          {LEVELS.filter((level) => shown.has(level)).map((level) => (
            <li key={level} className="flex items-center gap-1.5">
              <span aria-hidden className={cx('size-2.5 rounded-full', levels[level].fill)} /> {levels[level].label}
            </li>
          ))}
          {people.length > 0 && (
            <li className="flex items-center gap-1.5">
              <span aria-hidden className="h-1.5 w-4 rounded-[1px] bg-ink" /> Pessoas
            </li>
          )}
          {others.length > 0 && (
            <li className="flex items-center gap-1.5">
              <span aria-hidden className="h-1.5 w-4 rounded-[1px] bg-faint" /> Veículos e animais
            </li>
          )}
        </ul>
        <div className="flex flex-wrap items-center gap-x-2">
          {people.length > 0 && (
            <div role="group" aria-label="Ir de pessoa em pessoa" className="flex items-center gap-1">
              <IconButton label="Pessoa anterior" icon={SkipBack} disabled={before === undefined} onClick={() => before !== undefined && onSeek(before)} />
              <span aria-hidden className="text-sm text-soft">
                Pessoa
              </span>
              <IconButton label="Próxima pessoa" icon={SkipForward} disabled={after === undefined} onClick={() => after !== undefined && onSeek(after)} />
            </div>
          )}
          <div className="flex items-center">
            {zoom > 0 && <IconButton label="Ver antes" icon={ChevronLeft} disabled={from <= begin} onClick={() => pan(-1)} />}
            <div role="group" aria-label="Tamanho da janela" className="flex rounded-field border border-line p-0.5">
              {ZOOMS.map(({ value, label }) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={zoom === value}
                  onClick={() => {
                    setZoom(value)
                    following.current = true
                    center(inDay ? at : zoom ? from + length / 2 : (spans.at(-1)?.[1] ?? last), value || end - begin)
                  }}
                  className={cx(
                    'min-h-9 rounded-[6px] px-2.5 text-sm font-medium',
                    zoom === value ? 'bg-lens-wash text-ink' : 'text-soft hover:text-ink',
                  )}
                >
                  {label}
                </button>
              ))}
            </div>
            {zoom > 0 && <IconButton label="Ver depois" icon={ChevronRight} disabled={to >= end} onClick={() => pan(1)} />}
          </div>
        </div>
      </div>
    </div>
  )
}
