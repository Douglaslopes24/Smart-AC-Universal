/** Contas da página de análise, separadas da tela para poderem ser testadas. */

import type { Column } from '@/components/charts'
import { kindOf } from '@/lib/detection'
import { dayName, number } from '@/lib/format'
import type { MovementBucket, ObjectGroup } from '@/lib/types'
import { dayBounds, dayOf, secondsOfDay, shiftDay } from '@/lib/zoned'

const HOUR = 3_600_000
export type Span = 'dia' | '7' | '30'

/** Começo e fim do que está na tela. Os períodos maiores terminam no dia escolhido. */
export function rangeOf(span: Span, day: string): { from: number; to: number } {
  const [begin, end] = dayBounds(day)
  return span === 'dia' ? { from: begin, to: end } : { from: dayBounds(shiftDay(day, 1 - Number(span)))[0], to: end }
}

export interface Total {
  passages: number
  /** Maior quantidade ao mesmo tempo em uma câmera. */
  peak: number
  seconds: number
}

export function sum(rows: { kind: string; passages: number; peak: number; seconds: number }[], group: ObjectGroup): Total {
  const total = { passages: 0, peak: 0, seconds: 0 }
  for (const row of rows) {
    if (kindOf(row.kind).group !== group) continue
    total.passages += row.passages
    total.peak = Math.max(total.peak, row.peak)
    total.seconds += row.seconds
  }
  return total
}

const together = (peak: number) => (peak > 1 ? `até ${number(peak)} ao mesmo tempo` : undefined)

/** Uma coluna por hora do dia. Em dia de mudança de horário há 23 ou 25 delas. */
export function hourColumns(day: string, rows: MovementBucket[], group: ObjectGroup, now: number): Column[] {
  const [begin, end] = dayBounds(day)
  const columns: Column[] = []
  for (let start = begin; start < end; start += HOUR) {
    const { passages, peak } = sum(rows.filter((row) => { const at = Date.parse(row.start); return at >= start && at < start + HOUR }), group)
    const clock = Math.floor(secondsOfDay(start) / 3600)
    columns.push({
      key: String(start),
      label: `${clock}h`,
      name: `${clock}h às ${(clock + 1) % 24}h`,
      value: start > now ? null : passages,
      detail: together(peak),
    })
  }
  return columns
}

export function dayColumns(span: Span, day: string, rows: MovementBucket[], group: ObjectGroup): Column[] {
  const size = Number(span)
  return Array.from({ length: size }, (_, index) => {
    const date = shiftDay(day, index + 1 - size)
    const { passages, peak } = sum(rows.filter((row) => dayOf(Date.parse(row.start)) === date), group)
    const [, month, number_] = date.split('-')
    return {
      key: date,
      label: size === 7 ? dayName(date, 'short').split(',')[0]! : `${number_}/${month}`,
      name: dayName(date),
      value: passages,
      detail: together(peak),
    }
  })
}

/** Coluna com mais movimento, se houve algum. */
export const busiest = (columns: Column[]): Column | undefined =>
  columns.reduce<Column | undefined>((best, item) => ((item.value ?? 0) > (best?.value ?? 0) ? item : best), undefined)
