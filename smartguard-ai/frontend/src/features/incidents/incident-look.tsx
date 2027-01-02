import { Status } from '@/components/ui'
import { levels } from '@/lib/behavior'
import { cx } from '@/lib/cx'
import { length, shortDate, timeOfDay, timeWithSeconds } from '@/lib/format'
import { FLOORS, reviews } from '@/lib/incidents'
import type { Incident, Level, Review } from '@/lib/types'
import { dayOf } from '@/lib/zoned'

/** A nota em uma lista: o número e, embaixo, quanto ele ocupa de 100, na cor do nível. */
export function RiskBadge({ score, level, className }: { score: number; level: Level; className?: string }) {
  return (
    <span className={cx('grid w-11 shrink-0 content-start gap-1.5', className)} title={`Risco ${score} de 100: ${levels[level].label}`}>
      <span className="text-right text-xl leading-none font-semibold tabular-nums">
        <span className="sr-only">Risco </span>
        {score}
        <span className="sr-only"> de 100</span>
      </span>
      <span aria-hidden className="h-1 overflow-hidden rounded-full bg-raised">
        <span className={cx('block h-full rounded-full', levels[level].fill)} style={{ width: `${score}%` }} />
      </span>
    </span>
  )
}

const bands = Object.entries(FLOORS) as [Level, number][]

/** A nota na régua de 0 a 100, com o começo de cada nível marcado. */
export function RiskRuler({ score, level }: { score: number; level: Level }) {
  return (
    <div>
      <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-4xl leading-none font-bold tabular-nums">{score}</span>
        <span className="text-soft">de 100</span>
        <Status tone={levels[level].tone} className="ml-auto text-base">
          {levels[level].label}
        </Status>
      </p>
      {/* A nota e o nível já estão escritos em cima. */}
      <div aria-hidden className="mt-3 grid grid-cols-4 gap-0.5">
        {bands.map(([key, floor]) => {
          const filled = Math.max(0, Math.min(1, (score - floor) / 25))
          return (
            <div key={key}>
              <div className="h-2 overflow-hidden rounded-[2px] bg-raised">
                <div className={cx('h-full transition-[width] duration-700', levels[level].fill)} style={{ width: `${filled * 100}%` }} />
              </div>
              <p className={cx('mt-1 truncate text-xs', key === level ? 'font-semibold text-ink' : 'text-soft')}>{levels[key].label}</p>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export function ReviewLabel({ review, className }: { review: Review; className?: string }) {
  const { label, tone, icon } = reviews[review]
  return (
    <Status tone={tone} icon={icon} className={className}>
      {label}
    </Status>
  )
}

const sameDay = (a: string, b: string) => dayOf(Date.parse(a)) === dayOf(Date.parse(b))

/** "02:34", com a data na frente quando não foi hoje. */
export const incidentTime = ({ started_at }: Pick<Incident, 'started_at'>, now = Date.now()) =>
  sameDay(started_at, new Date(now).toISOString()) ? timeOfDay(started_at) : `${shortDate(started_at)} ${timeOfDay(started_at)}`

/** "31/12/2026, das 02:34:10 às 02:36:05 (1 min 55 s)". Aberto, só o começo: o fim ainda não se sabe. */
export function incidentPeriod({ started_at, ended_at, open }: Pick<Incident, 'started_at' | 'ended_at' | 'open'>, now = Date.now()): string {
  const day = sameDay(started_at, new Date(now).toISOString()) ? 'Hoje' : shortDate(started_at)
  const start = timeWithSeconds(started_at)
  const seconds = (Date.parse(ended_at) - Date.parse(started_at)) / 1000
  if (open || seconds < 1) return `${day}, às ${start}`
  const end = `${sameDay(started_at, ended_at) ? '' : `${shortDate(ended_at)} `}${timeWithSeconds(ended_at)}`
  return `${day}, das ${start} às ${end} (${length(seconds)})`
}
