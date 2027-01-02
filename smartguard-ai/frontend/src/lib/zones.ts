/** Zonas desenhadas sobre a imagem: o que cada tipo observa, as contas com as formas e a lista do servidor. */

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { DoorOpen, Eye, EyeOff, Hourglass, LogIn, LogOut, ShieldAlert, Spline, type LucideIcon } from 'lucide-react'
import { api } from './api'
import { useLive } from './realtime'
import type { ObjectGroup, Point, Schedule, Zone, ZoneDraft, ZoneKind, ZoneTotal } from './types'

interface Kind {
  label: string
  /** O que ela faz, para quem está escolhendo. */
  what: string
  example: string
  /** Sobre a imagem da câmera. Não muda com o tema, e nunca aparece sem o nome da zona. */
  color: string
  icon: LucideIcon
}

export const zoneKinds: Record<ZoneKind, Kind> = {
  protected: {
    label: 'Zona protegida',
    what: 'Ninguém deveria entrar. Avisa quando alguém entra, corre ou chega perto várias vezes.',
    example: 'Jardim',
    color: '#ff6f66',
    icon: ShieldAlert,
  },
  access: {
    label: 'Zona de acesso',
    what: 'O chão em frente a uma porta, portão ou janela. Avisa quando alguém fica ali ou volta várias vezes.',
    example: 'Portão da frente',
    color: '#ff9f4a',
    icon: DoorOpen,
  },
  line: {
    label: 'Linha virtual',
    what: 'Avisa quando alguém passa de um lado para o outro. Para muros, cercas e divisas.',
    example: 'Muro dos fundos',
    color: '#ffd84d',
    icon: Spline,
  },
  watch: {
    label: 'Zona de observação',
    what: 'Um lugar de passagem, como a calçada. Conta quem passa e nota quem passa várias vezes.',
    example: 'Calçada',
    color: '#6aa2ff',
    icon: Eye,
  },
  dwell: {
    label: 'Zona de permanência',
    what: 'Avisa quando alguém fica mais tempo do que o permitido.',
    example: 'Recepção',
    color: '#cf8cff',
    icon: Hourglass,
  },
  entry: {
    label: 'Zona de entrada',
    what: 'O caminho normal de quem chega. Quem vem por ela preocupa menos ao entrar em uma zona protegida.',
    example: 'Entrada de visitas',
    color: '#62d98b',
    icon: LogIn,
  },
  exit: {
    label: 'Zona de saída',
    what: 'Por onde só se deve sair. Avisa quando alguém entra por ela.',
    example: 'Saída da garagem',
    color: '#45d3d3',
    icon: LogOut,
  },
  ignore: {
    label: 'Zona ignorada',
    what: 'O que acontece ali não é acompanhado, contado nem guardado. Para a rua e o terreno do vizinho.',
    example: 'Rua',
    color: '#c3cad3',
    icon: EyeOff,
  },
}
export const ZONE_KINDS = Object.keys(zoneKinds) as ZoneKind[]

/** Uma linha tem começo e fim. As outras são áreas fechadas. */
export const isLine = (kind: ZoneKind) => kind === 'line'
export const fewestPoints = (kind: ZoneKind) => (isLine(kind) ? 2 : 3)
export const MOST_POINTS = 32
export const MOST_ZONES = 40

const everything: ObjectGroup[] = ['person', 'vehicle', 'motorcycle', 'bicycle', 'animal']
/** Ajustes de começo, pensados para cada tipo. Quem desenha só muda o que quiser. */
const starting: Record<ZoneKind, Partial<ZoneDraft>> = {
  protected: { level: 'suspect' },
  access: { max_seconds: 30 },
  line: { level: 'suspect' },
  watch: {},
  dwell: { max_seconds: 120 },
  entry: { level: 'info', notify: false },
  exit: {},
  ignore: { objects: everything, level: 'info', notify: false },
}
export const newZone = (kind: ZoneKind): ZoneDraft => ({
  name: '', kind, points: [], enabled: true, objects: ['person'], max_seconds: null, side: null, heading: null,
  schedules: [], sensitivity: 'normal', level: 'attention', notify: true, ...starting[kind],
})

/** Forma pronta, para quem prefere ajustar a desenhar. */
export const readyShape = (kind: ZoneKind): Point[] =>
  isLine(kind) ? [[0.25, 0.65], [0.75, 0.65]] : [[0.3, 0.5], [0.7, 0.5], [0.8, 0.85], [0.2, 0.85]]

// ---------------------------------------------------------------- formas

const EDGE = 0.02
const near = (value: number) => (value < EDGE ? 0 : value > 1 - EDGE ? 1 : Math.round(value * 10_000) / 10_000)
/** Um ponto perto da borda vai para a borda. Uma fresta ali deixaria alguém do lado de fora sem querer. */
export const snapped = ([x, y]: Point): Point => [near(x), near(y)]

const distance = ([ax, ay]: Point, [bx, by]: Point) => Math.hypot(bx - ax, by - ay)
const pairs = (points: Point[], closed: boolean): [Point, Point][] =>
  (closed ? points : points.slice(0, -1)).map((point, index) => [point, points[(index + 1) % points.length]!])

/** Positivo se ``point`` está à direita de quem vai de ``start`` para ``end``. */
const turn = (start: Point, end: Point, point: Point) =>
  (end[0] - start[0]) * (point[1] - start[1]) - (end[1] - start[1]) * (point[0] - start[0])

function tangled(points: Point[]): boolean {
  const sides = pairs(points, true)
  return sides.some(([a, b], index) =>
    sides.some(([c, d], other) => {
      const neighbours = other <= index + 1 || (index === 0 && other === sides.length - 1)
      return !neighbours && turn(a, b, c) > 0 !== turn(a, b, d) > 0 && turn(c, d, a) > 0 !== turn(c, d, b) > 0
    }),
  )
}

const signedArea = (points: Point[]) => pairs(points, true).reduce((sum, [[ax, ay], [bx, by]]) => sum + ax * by - bx * ay, 0) / 2
const lengthOf = (points: Point[]) => pairs(points, false).reduce((sum, [a, b]) => sum + distance(a, b), 0)

/** O que falta para a forma poder ser salva. As mesmas regras e frases do servidor. */
export function shapeProblem(kind: ZoneKind, points: Point[]): string | null {
  if (isLine(kind)) {
    if (points.length < 2) return 'Marque pelo menos dois pontos.'
    return lengthOf(points) < 0.03 ? 'A linha ficou curta demais.' : null
  }
  if (points.length < 3) return 'Marque pelo menos três pontos.'
  if (tangled(points)) return 'Os lados da área se cruzam. Mova um dos pontos.'
  return Math.abs(signedArea(points)) < 0.0004 ? 'A área ficou pequena demais.' : null
}

/** Ponto a uma parte do caminho da linha, e o lado em que ele fica. */
function along(points: Point[], part: number): { at: Point; from: Point; to: Point } {
  let left = lengthOf(points) * part
  for (const [from, to] of pairs(points, false)) {
    const size = distance(from, to)
    if (left <= size && size > 0) return { at: [from[0] + ((to[0] - from[0]) * left) / size, from[1] + ((to[1] - from[1]) * left) / size], from, to }
    left -= size
  }
  const last = points.at(-1)!
  return { at: last, from: points.at(-2) ?? last, to: last }
}

/** Onde escrever o nome: no meio da área, ou perto do começo da linha, longe das letras dos lados. */
export function namePlace(kind: ZoneKind, points: Point[]): Point {
  if (isLine(kind)) return points.length > 1 ? along(points, 0.22).at : points[0]!
  const size = signedArea(points)
  if (Math.abs(size) < 1e-6) return points[0]!
  const [x, y] = pairs(points, true).reduce(
    ([sumX, sumY], [[ax, ay], [bx, by]]) => {
      const part = ax * by - bx * ay
      return [sumX + (ax + bx) * part, sumY + (ay + by) * part]
    },
    [0, 0],
  )
  return [x / (6 * size), y / (6 * size)]
}

/**
 * Onde ficam os lados de uma linha: um ponto dela e a direção do lado A, em graus na tela.
 * A é a esquerda de quem percorre a linha. ``ratio`` é a largura da imagem dividida pela altura.
 */
export function lineSides(points: Point[], ratio: number): { at: Point; towardsA: number } {
  const { at, from, to } = along(points, 0.6)
  const [x, y] = [(to[0] - from[0]) * ratio, to[1] - from[1]]
  return { at, towardsA: (Math.atan2(-x, y) * 180) / Math.PI }
}

/** Da maior para a menor: uma zona dentro de outra fica por cima e pode ser tocada. */
export const bySize = <T extends { points: Point[] }>(zones: T[]): T[] =>
  zones.toSorted((a, b) => Math.abs(signedArea(b.points)) - Math.abs(signedArea(a.points)))

/** Um passo com o teclado. Perto da borda o ponto gruda nela, e o passo seguinte o solta. */
export function stepped(value: number, by: number): number {
  const next = value + by
  if (next < EDGE) return by < 0 ? 0 : EDGE
  if (next > 1 - EDGE) return by > 0 ? 1 : 1 - EDGE
  return near(next)
}

/** Move a forma inteira, sem deixar nenhum ponto sair da imagem. */
export function shifted(points: Point[], dx: number, dy: number): Point[] {
  const limit = (values: number[], by: number) => Math.max(-Math.min(...values), Math.min(by, 1 - Math.max(...values)))
  const [x, y] = [limit(points.map((point) => point[0]), dx), limit(points.map((point) => point[1]), dy)]
  return points.map(([a, b]) => [Math.round((a + x) * 10_000) / 10_000, Math.round((b + y) * 10_000) / 10_000])
}

/** Meio de cada lado, onde um ponto novo pode nascer. ``after`` é o ponto que vem antes dele. */
export const middles = (kind: ZoneKind, points: Point[]): { at: Point; after: number; size: number }[] =>
  pairs(points, !isLine(kind)).map(([a, b], index) => ({ at: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], after: index, size: distance(a, b) }))

// ---------------------------------------------------------------- horários

const DAYS = ['seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom']
/** Na ordem dos calendários daqui, que começam no domingo. O número é o do servidor, em que segunda é 0. */
export const weekDays = [6, 0, 1, 2, 3, 4, 5].map((value) => ({ value, label: DAYS[value]! }))

function daysText(days: number[]): string {
  const key = [...days].sort((a, b) => a - b).join('')
  if (key === '0123456') return 'todos os dias'
  if (key === '01234') return 'de segunda a sexta'
  if (key === '56') return 'no fim de semana'
  return weekDays.filter((day) => days.includes(day.value)).map((day) => day.label).join(', ')
}

/** "das 22:00 às 06:00, de segunda a sexta" */
export const scheduleText = (schedules: Schedule[]): string =>
  schedules.map(({ days, start, end }) => `das ${start} às ${end}, ${daysText(days)}`).join('; ')

// ---------------------------------------------------------------- servidor

export const ZONES_KEY = ['zones']

/** Zonas de uma câmera, ou de todas. Mudam na hora em todos os painéis abertos. */
export function useZones(cameraId?: string, enabled = true) {
  const client = useQueryClient()
  useLive('zone.changed', () => void client.invalidateQueries({ queryKey: ZONES_KEY }))
  return useQuery({
    queryKey: [...ZONES_KEY, cameraId ?? 'todas'],
    queryFn: () => api.get<Zone[]>('/zones', { camera_id: cameraId }),
    enabled,
  })
}

export const useZoneTotals = (range: { from: number; to: number }, cameraId: string) =>
  useQuery({
    queryKey: ['zone-totals', range.from, range.to, cameraId],
    queryFn: () =>
      api.get<ZoneTotal[]>('/behavior/zones', {
        from: new Date(range.from).toISOString(), to: new Date(range.to).toISOString(), camera_id: cameraId,
      }),
    refetchInterval: () => (range.to > Date.now() ? 30_000 : false),
  })
