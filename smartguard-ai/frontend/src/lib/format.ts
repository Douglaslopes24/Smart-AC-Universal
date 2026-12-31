/** Números, datas e tamanhos em português. */

let zone: string | undefined
/** O fuso é o do local monitorado, e não o do aparelho de quem está olhando. */
export const setTimezone = (value: string) => {
  zone = value
}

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

export function ago(iso: string, now = Date.now()): string {
  const seconds = (now - new Date(iso).getTime()) / 1000
  return seconds < 45 ? 'agora' : `há ${duration(seconds)}`
}

/** "18:14" quando foi há menos de um dia, e com a data quando foi antes. */
export const sinceText = (iso: string, now = Date.now()) =>
  now - new Date(iso).getTime() < 20 * 3600_000 ? timeOfDay(iso) : dateTime(iso)
