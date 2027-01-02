import { CalendarClock } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Empty, LoadError, Loading, Panel } from '@/components/ui'
import { hourName, WeekMap, type Cell } from '@/components/week-map'
import { groupOf } from '@/lib/detection'
import { number } from '@/lib/format'
import { averages, peakOf, useRhythm, weekdays } from '@/lib/patterns'
import type { ObjectGroup, Rhythm } from '@/lib/types'
import { instantAt, shiftDay } from '@/lib/zoned'

const average = (value: number) => `${number(value, value < 10 ? 1 : 0)} ${value > 0 && value <= 1 ? 'passagem' : 'passagens'}`
/** O dia mais recente da conta que cai nesse dia da semana. */
function latest({ last }: Rhythm, weekday: number): string {
  const monday0 = (new Date(`${last}T00:00:00Z`).getUTCDay() + 6) % 7
  return shiftDay(last, -((monday0 - weekday + 7) % 7))
}
const shown = (day: string) => day.split('-').toReversed().join('/')

/** A semana típica do local: em que dia e a que horas há mais movimento. */
export function RhythmPanel({ weeks, cameraId, group }: { weeks: number; cameraId: string; group: ObjectGroup }) {
  const rhythm = useRhythm(weeks, cameraId)
  const [cell, setCell] = useState<Cell>()
  const title = 'Horários de maior movimento'
  if (rhythm.error && !rhythm.data)
    return (
      <Panel title={title}>
        <LoadError error={rhythm.error} retry={() => void rhythm.refetch()} />
      </Panel>
    )
  if (!rhythm.data)
    return (
      <Panel title={title}>
        <Loading />
      </Panel>
    )
  const { days, first, last } = rhythm.data
  const observed = days.reduce((total, count) => total + count, 0)
  const table = averages(rhythm.data, group)
  const peak = peakOf(table)
  const plural = groupOf(group).label.toLowerCase()
  return (
    <Panel
      title={title}
      description={
        peak ? (
          <>
            O pico é {weekdays[peak.weekday]!.many}, das {hourName(peak.hour)}: {average(peak.value)} de {plural}, em média.{' '}
            {observed === 1 ? 'Só um dia foi observado' : `São ${number(observed)} dias observados`}, entre {shown(first)} e {shown(last)}.
          </>
        ) : undefined
      }
    >
      {peak ? (
        <WeekMap
          days={weekdays}
          values={table}
          format={average}
          label={`Média de passagens de ${plural} por dia da semana e hora`}
          selected={cell}
          onSelect={(next) => setCell((old) => (old?.day === next.day && old.hour === next.hour ? undefined : next))}
        >
          {cell && Boolean(days[cell.day]) && (
            <Link
              to={`/analise?${new URLSearchParams({
                dia: latest(rhythm.data, cell.day),
                hora: String(instantAt(latest(rhythm.data, cell.day), cell.hour * 3600)),
                ...(cameraId && { camera: cameraId }),
                ...(group !== 'person' && { tipo: group }),
              })}`}
              className="font-medium text-lens underline underline-offset-4"
            >
              Ver em {shown(latest(rhythm.data, cell.day))}
            </Link>
          )}
        </WeekMap>
      ) : (
        <Empty icon={CalendarClock} title={`Nenhuma passagem de ${plural} até ontem`}>
          O dia de hoje entra na conta quando terminar. Até lá, ele aparece em Movimento.
        </Empty>
      )}
    </Panel>
  )
}
