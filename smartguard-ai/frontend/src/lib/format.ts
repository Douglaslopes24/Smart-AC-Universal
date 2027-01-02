/** Números, datas e tamanhos em português. */

let zone: string | undefined
/** O fuso é o do local monitorado, e não o do aparelho de quem está olhando. */
export const setTimezone = (value: string) => {
  zone = value
}
export const siteTimezone = () => zone

const cache = new Map<string, Intl.DateTimeFormat>()
function formatter(options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const key = JSON.stringify([zone, options])
  let found = cache.get(key)
  if (!found) cache.set(key, (found = new Intl.DateTimeFormat('pt-BR', { ...options, timeZone: zone })))
  return found
}

export const dateTime = (iso: string) =>
  formatter({ day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date(iso))
export const timeOfDay = (iso: string) => formatter({ hour: '2-digit', minute: '2-digit' }).format(new Date(iso))
export const timeWithSeconds = (iso: string) =>
  formatter({ hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(new Date(iso))

/** "31/12/2026" */
export const shortDate = (iso: string) => formatter({ day: '2-digit', month: '2-digit', year: 'numeric' }).format(new Date(iso))

/** "quinta-feira, 31 de dezembro" para um dia escrito como "2026-12-31". */
export function dayName(day: string, style: 'long' | 'short' = 'long'): string {
  const options: Intl.DateTimeFormatOptions = { weekday: style, day: 'numeric', month: style, timeZone: 'UTC' }
  return new Intl.DateTimeFormat('pt-BR', options).format(new Date(`${day}T00:00:00Z`)).replaceAll('.', '')
}
export const monthName = (month: string) =>
  new Intl.DateTimeFormat('pt-BR', { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${month}-01T00:00:00Z`))

export const number = (value: number, digits = 0) =>
  value.toLocaleString('pt-BR', { minimumFractionDigits: 0, maximumFractionDigits: digits })

export const percent = (value: number | null | undefined) => (value == null ? 'sem dado' : `${number(value)}%`)

/** Discos são vendidos em base 1000 e memória em base 1024. Cada um usa a sua para bater com a etiqueta. */
export function bytes(value: number, base: 1000 | 1024 = 1000): string {
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']
  let index = 0
  while (value >= base && index < units.length - 1) {
    value /= base
    index++
  }
  return `${number(value, value < 10 && index > 2 ? 1 : 0)} ${units[index]}`
}

export function bitrate(bitsPerSecond: number): string {
  if (bitsPerSecond >= 1e6) return `${number(bitsPerSecond / 1e6, 1)} Mbps`
  return `${number(bitsPerSecond / 1e3)} kbps`
}

export function duration(seconds: number): string {
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor((seconds % 86400) / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  if (days) return `${days} ${days === 1 ? 'dia' : 'dias'}${hours ? ` e ${hours} h` : ''}`
  if (hours) return `${hours} h${minutes ? ` ${minutes} min` : ''}`
  if (minutes) return `${minutes} min`
  return `${Math.max(0, Math.floor(seconds))} s`
}

/** "3 dias", "1 dia" ou "menos de 1 dia". */
export const dayCount = (value: number) =>
  value < 1 ? 'menos de 1 dia' : `${number(value)} ${Math.round(value) === 1 ? 'dia' : 'dias'}`

/** "2 min 5 s", para trechos de vídeo. */
export function length(seconds: number): string {
  const total = Math.max(0, Math.round(seconds))
  const [hours, minutes, rest] = [Math.floor(total / 3600), Math.floor((total % 3600) / 60), total % 60]
  return [hours && `${hours} h`, minutes && `${minutes} min`, (rest || !total) && `${rest} s`].filter(Boolean).join(' ')
}

export function ago(iso: string, now = Date.now()): string {
  const seconds = (now - new Date(iso).getTime()) / 1000
  return seconds < 45 ? 'agora' : `há ${duration(seconds)}`
}

/** "18:14" quando foi há menos de um dia, e com a data quando foi antes. */
export const sinceText = (iso: string, now = Date.now()) =>
  now - new Date(iso).getTime() < 20 * 3600_000 ? timeOfDay(iso) : dateTime(iso)
