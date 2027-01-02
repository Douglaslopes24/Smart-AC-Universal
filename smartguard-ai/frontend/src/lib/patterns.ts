/** Padrões do local: horários, permanência, idas e vindas e um resumo por câmera. */

import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import { kindOf, type Range } from './detection'
import type { CameraSummary, ObjectGroup, Repeats, Rhythm, Stays } from './types'

const MINUTE = 60_000
const period = ({ from, to }: Range) => ({ from: new Date(from).toISOString(), to: new Date(to).toISOString() })

/** De segunda a domingo, como a API conta. */
export const weekdays = [
  { short: 'seg', name: 'segunda-feira', many: 'às segundas' },
  { short: 'ter', name: 'terça-feira', many: 'às terças' },
  { short: 'qua', name: 'quarta-feira', many: 'às quartas' },
  { short: 'qui', name: 'quinta-feira', many: 'às quintas' },
  { short: 'sex', name: 'sexta-feira', many: 'às sextas' },
  { short: 'sáb', name: 'sábado', many: 'aos sábados' },
  { short: 'dom', name: 'domingo', many: 'aos domingos' },
]

/** Média de cada hora, por dia da semana. Vazio quando aquele dia da semana ainda não foi observado. */
export function averages(rhythm: Rhythm, group: ObjectGroup): (number | null)[][] {
  const table = rhythm.days.map((days) => Array.from({ length: 24 }, () => (days ? 0 : null)) as (number | null)[])
  for (const { weekday, hour, kind, passages } of rhythm.slots) {
    const days = rhythm.days[weekday]
    if (days && kindOf(kind).group === group) table[weekday]![hour] = (table[weekday]![hour] ?? 0) + passages / days
  }
  return table
}

export interface Peak {
  weekday: number
  hour: number
  value: number
}
/** A hora da semana com mais movimento, se houve algum. */
export function peakOf(table: (number | null)[][]): Peak | undefined {
  let best: Peak | undefined
  table.forEach((hours, weekday) =>
    hours.forEach((value, hour) => {
      if (value && value > (best?.value ?? 0)) best = { weekday, hour, value }
    }),
  )
  return best
}

const limit = (seconds: number) => (seconds < 60 ? `${seconds} s` : `${seconds / 60} min`)
/** "até 10 s", "de 10 a 30 s", "mais de 30 min" */
export function stayLabel(steps: number[], index: number): string {
  const from = steps[index - 1]
  const to = steps[index]
  if (from === undefined) return `até ${limit(to!)}`
  if (to === undefined) return `mais de ${limit(from)}`
  const same = from < 60 === to < 60
  return `de ${same ? (from < 60 ? from : from / 60) : limit(from)} a ${limit(to)}`
}

export const useRhythm = (weeks: number, cameraId: string) =>
  useQuery({
    queryKey: ['patterns', 'rhythm', weeks, cameraId],
    queryFn: () => api.get<Rhythm>('/analysis/rhythm', { weeks, camera_id: cameraId }),
    staleTime: 5 * MINUTE,
  })
export const useStays = (range: Range, group: ObjectGroup, cameraId: string) =>
  useQuery({
    queryKey: ['patterns', 'stays', range.from, range.to, group, cameraId],
    queryFn: () => api.get<Stays>('/analysis/stays', { ...period(range), group, camera_id: cameraId }),
    staleTime: MINUTE,
  })
export const useRepeats = (range: Range, cameraId: string, enabled: boolean) =>
  useQuery({
    queryKey: ['patterns', 'repeats', range.from, range.to, cameraId],
    queryFn: () => api.get<Repeats>('/analysis/repeats', { ...period(range), by: 'day', camera_id: cameraId }),
    staleTime: MINUTE,
    enabled,
  })
export const useCameraSummary = (range: Range) =>
  useQuery({
    queryKey: ['patterns', 'cameras', range.from, range.to],
    queryFn: () => api.get<CameraSummary[]>('/analysis/cameras', period(range)),
    staleTime: MINUTE,
  })
