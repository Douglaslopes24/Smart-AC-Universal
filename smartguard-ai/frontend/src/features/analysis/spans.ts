/** Os períodos da página de padrões, e como dividir cada um em colunas. */

import type { Column } from '@/components/charts'
import type { Range } from '@/lib/detection'
import { dayName } from '@/lib/format'
import { dayBounds, dayOf, shiftDay } from '@/lib/zoned'

export interface PatternSpan {
  value: '7' | '30' | '90'
  label: string
  /** "nos últimos 7 dias" */
  when: string
  days: number
  /** Semanas completas para a média de cada hora da semana. */
  weeks: number
  /** Dias em cada coluna do gráfico. */
  step: number
}
export const patternSpans: PatternSpan[] = [
  { value: '7', label: '7 dias', when: 'nos últimos 7 dias', days: 7, weeks: 1, step: 1 },
  { value: '30', label: '30 dias', when: 'nos últimos 30 dias', days: 30, weeks: 4, step: 1 },
  // Treze semanas inteiras, para cada coluna ter sete dias.
  { value: '90', label: '3 meses', when: 'nos últimos 3 meses', days: 91, weeks: 13, step: 7 },
]

export const spanRange = ({ days }: PatternSpan, today: string): Range => ({
  from: dayBounds(shiftDay(today, 1 - days))[0],
  to: dayBounds(today)[1],
})

/** Primeiro e último dia de uma coluna, que tem o primeiro como nome. */
export const columnDays = ({ step }: PatternSpan, first: string) => ({ first, last: shiftDay(first, step - 1) })
export const daysRange = (first: string, last: string): Range => ({ from: dayBounds(first)[0], to: dayBounds(last)[1] })

const short = (day: string) => day.split('-').slice(1).toReversed().join('/')
/** "28/12 a 03/01", ou só o dia quando é um só. */
export const daysText = (first: string, last: string) => (first === last ? dayName(first) : `${short(first)} a ${short(last)}`)

export function timeColumns(span: PatternSpan, today: string, times: { start: string; count: number }[]): Column[] {
  const counts = new Map<string, number>()
  for (const { start, count } of times) counts.set(dayOf(Date.parse(start)), count)
  return Array.from({ length: span.days / span.step }, (_, index) => {
    const { first, last } = columnDays(span, shiftDay(today, 1 - span.days + index * span.step))
    let value = 0
    for (let day = first; day <= last; day = shiftDay(day, 1)) value += counts.get(day) ?? 0
    return { key: first, label: span.value === '7' ? dayName(first, 'short').split(',')[0]! : short(first), name: daysText(first, last), value }
  })
}
