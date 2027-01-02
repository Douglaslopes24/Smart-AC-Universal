/**
 * Contas com o dia e a hora do local monitorado.
 *
 * Os instantes são números (milissegundos desde 1970) e os dias são textos "2026-05-10". O fuso é o do local, e
 * não o do aparelho de quem está olhando.
 */

import { siteTimezone } from './format'

const HOUR = 3_600_000

const parts = new Map<string, Intl.DateTimeFormat>()
function reader(zone: string | undefined): Intl.DateTimeFormat {
  const key = zone ?? ''
  let found = parts.get(key)
  if (!found) {
    found = new Intl.DateTimeFormat('en-CA', {
      timeZone: zone, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', second: '2-digit',
    })
    parts.set(key, found)
  }
  return found
}

/** Relógio de parede do local, escrito como se fosse UTC. Serve só para contas. */
function wall(at: number): number {
  const values = Object.fromEntries(reader(siteTimezone()).formatToParts(at).map(({ type, value }) => [type, Number(value)]))
  return Date.UTC(values.year!, values.month! - 1, values.day, values.hour, values.minute, values.second)
}

const parseDay = (day: string) => Date.parse(`${day}T00:00:00Z`)
const writeDay = (utc: number) => new Date(utc).toISOString().slice(0, 10)

export const dayOf = (at: number): string => writeDay(wall(at))
export const shiftDay = (day: string, days: number): string => writeDay(parseDay(day) + days * 24 * HOUR)

/** Instante em que o relógio do local marca ``seconds`` depois da meia-noite de ``day``. */
export function instantAt(day: string, seconds: number): number {
  const target = parseDay(day) + seconds * 1000
  let at = target - (wall(target) - target)
  // Perto da mudança de horário a primeira conta pode usar a diferença errada.
  at -= wall(at) - target
  return at
}

/** Segundos desde a meia-noite, pelo relógio do local. */
export const secondsOfDay = (at: number): number => {
  const local = wall(at)
  return Math.floor((local - parseDay(writeDay(local))) / 1000)
}

/** Começo e fim do dia. Em um dia de mudança de horário há 23 ou 25 horas entre eles. */
export const dayBounds = (day: string): [number, number] => [instantAt(day, 0), instantAt(shiftDay(day, 1), 0)]

/** "14:03:20" para um campo de hora. */
export const clockField = (at: number): string => {
  const seconds = secondsOfDay(at)
  return [seconds / 3600, (seconds % 3600) / 60, seconds % 60].map((part) => String(Math.floor(part)).padStart(2, '0')).join(':')
}

/** Lê "14:03" ou "14:03:20". Devolve ``null`` se não for uma hora. */
export function parseClock(text: string): number | null {
  const match = /^([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?$/.exec(text.trim())
  return match ? Number(match[1]) * 3600 + Number(match[2]) * 60 + Number(match[3] ?? 0) : null
}

export interface MonthCell {
  day: string
  number: number
}

/** Dias de um mês em semanas que começam no domingo, com espaços vazios nas pontas. */
export function monthGrid(month: string): (MonthCell | null)[][] {
  const first = Date.parse(`${month}-01T00:00:00Z`)
  const date = new Date(first)
  const total = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 0)).getUTCDate()
  const cells: (MonthCell | null)[] = Array.from({ length: date.getUTCDay() }, () => null)
  for (let number = 1; number <= total; number++) cells.push({ day: `${month}-${String(number).padStart(2, '0')}`, number })
  while (cells.length % 7) cells.push(null)
  return Array.from({ length: cells.length / 7 }, (_, week) => cells.slice(week * 7, week * 7 + 7))
}

export function shiftMonth(month: string, step: number): string {
  const [year, number] = month.split('-').map(Number)
  return writeDay(Date.UTC(year!, number! - 1 + step, 1)).slice(0, 7)
}
