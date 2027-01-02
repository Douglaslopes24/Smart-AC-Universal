/** O que a IA reconhece, escrito em português, e a situação da análise. */

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bike, Car, Motorbike, PawPrint, ShoppingBag, UserRound, type LucideIcon } from 'lucide-react'
import { api } from './api'
import { number } from './format'
import { useLive } from './realtime'
import { every, patch } from './refresh'
import type {
  AnalysisEngine, AnalysisStatus, CameraAnalysis, CameraMovement, Counts, MovementBucket, ObjectGroup, PassageMark, PassagesToday,
} from './types'
import { dayBounds, dayOf } from './zoned'

interface Kind {
  group: ObjectGroup
  one: string
  many: string
  /** Palavra feminina: "parada" em vez de "parado". */
  she?: boolean
}

const kinds: Record<string, Kind> = {
  person: { group: 'person', one: 'pessoa', many: 'pessoas', she: true },
  car: { group: 'vehicle', one: 'carro', many: 'carros' },
  truck: { group: 'vehicle', one: 'caminhão', many: 'caminhões' },
  bus: { group: 'vehicle', one: 'ônibus', many: 'ônibus' },
  motorcycle: { group: 'motorcycle', one: 'moto', many: 'motos', she: true },
  bicycle: { group: 'bicycle', one: 'bicicleta', many: 'bicicletas', she: true },
  dog: { group: 'animal', one: 'cachorro', many: 'cachorros' },
  cat: { group: 'animal', one: 'gato', many: 'gatos' },
  bird: { group: 'animal', one: 'pássaro', many: 'pássaros' },
  horse: { group: 'animal', one: 'cavalo', many: 'cavalos' },
  cow: { group: 'animal', one: 'boi ou vaca', many: 'bois ou vacas' },
  sheep: { group: 'animal', one: 'ovelha', many: 'ovelhas', she: true },
  backpack: { group: 'object', one: 'mochila', many: 'mochilas', she: true },
  handbag: { group: 'object', one: 'bolsa', many: 'bolsas', she: true },
  suitcase: { group: 'object', one: 'mala', many: 'malas', she: true },
}
const other: Kind = { group: 'object', one: 'objeto', many: 'objetos' }

export const kindOf = (key: string): Kind => kinds[key] ?? other
export const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)
/** "Pessoa" */
export const kindName = (key: string) => capital(kindOf(key).one)

export const groups: { key: ObjectGroup; label: string; hint?: string; icon: LucideIcon }[] = [
  { key: 'person', label: 'Pessoas', icon: UserRound },
  { key: 'vehicle', label: 'Veículos', hint: 'Carros, caminhões e ônibus', icon: Car },
  { key: 'motorcycle', label: 'Motos', icon: Motorbike },
  { key: 'bicycle', label: 'Bicicletas', icon: Bike },
  { key: 'animal', label: 'Animais', hint: 'Cachorros, gatos, pássaros, cavalos, bois e ovelhas', icon: PawPrint },
  { key: 'object', label: 'Bolsas e malas', hint: 'Também mochilas. Costuma gerar mais enganos', icon: ShoppingBag },
]
export const groupOf = (key: ObjectGroup) => groups.find((group) => group.key === key)!

export const sumGroup = (counts: Counts, group: ObjectGroup) =>
  Object.entries(counts).reduce((total, [kind, count]) => (kindOf(kind).group === group ? total + count : total), 0)

/** "2 pessoas e 1 carro" */
export function describeCounts(counts: Counts): string {
  const parts = Object.entries(counts)
    .filter(([, count]) => count > 0)
    .sort(([a], [b]) => groups.findIndex((g) => g.key === kindOf(a).group) - groups.findIndex((g) => g.key === kindOf(b).group))
    .map(([kind, count]) => `${number(count)} ${count === 1 ? kindOf(kind).one : kindOf(kind).many}`)
  return parts.length > 1 ? `${parts.slice(0, -1).join(', ')} e ${parts.at(-1)}` : (parts[0] ?? '')
}

/** "4 km/h". A medida é aproximada, então não leva casas decimais. */
export const speedText = (metersPerSecond: number) => `${number(metersPerSecond * 3.6)} km/h`

const directions = ['para a direita', 'vindo para a câmera', 'para a esquerda', 'afastando-se da câmera']
/** Direção em palavras. 0 é a direita da imagem e 90 é em direção à câmera. */
export const directionText = (heading: number) => directions[Math.round((((heading % 360) + 360) % 360) / 90) % 4]!

const STATUS = ['detection-status']
export const TODAY_KEY = ['passages-today']

/** Situação da análise e quantos objetos há agora em cada câmera, atualizados na hora. */
export function useDetection(enabled = true) {
  const client = useQueryClient()
  const query = useQuery({
    queryKey: STATUS,
    queryFn: () => api.get<AnalysisStatus>('/detection/status'),
    refetchInterval: every(20_000),
    enabled,
  })
  const merge = ({ id, ...changes }: { id: string } & Partial<CameraAnalysis>) =>
    patch<AnalysisStatus>(client, STATUS, (old) => ({
      ...old,
      cameras: { ...old.cameras, [id]: { ...(old.cameras[id] ?? old.unknown), ...changes } },
    }))
  useLive('track.status', merge)
  useLive('track.count', merge)
  useLive<AnalysisEngine>('track.engine', (engine) => patch<AnalysisStatus>(client, STATUS, (old) => ({ ...old, engine })))
  const of = (id: string): CameraAnalysis | undefined => query.data && (query.data.cameras[id] ?? query.data.unknown)
  return { ...query, of }
}

export const usePassagesToday = () =>
  useQuery({ queryKey: TODAY_KEY, queryFn: () => api.get<PassagesToday>('/tracks/today'), refetchInterval: 20_000 })

/** Períodos do dia com alguém ou algo em cena, para a linha do tempo das gravações. */
export function useMarks(cameraId: string, day: string) {
  const [from, to] = dayBounds(day)
  return useQuery({
    queryKey: ['marks', cameraId, day],
    queryFn: () =>
      api.get<PassageMark[]>('/tracks/marks', {
        camera_id: cameraId,
        from: new Date(from).toISOString(),
        to: new Date(to).toISOString(),
      }),
    refetchInterval: () => (day === dayOf(Date.now()) ? 20_000 : false),
  })
}

export interface Range {
  from: number
  to: number
}
const period = ({ from, to }: Range) => ({ from: new Date(from).toISOString(), to: new Date(to).toISOString() })
const MINUTE = 60_000

/** Movimento por hora ou por dia. Um período que ainda não terminou é renovado, para andar junto com a lista abaixo. */
export const useMovement = (range: Range, by: 'hour' | 'day', cameraId: string) =>
  useQuery({
    queryKey: ['movement', by, range.from, range.to, cameraId],
    queryFn: () => api.get<MovementBucket[]>('/tracks/activity', { ...period(range), by, camera_id: cameraId }),
    refetchInterval: () => (range.to > Date.now() ? 20_000 : false),
  })

export const useCameraMovement = (range: Range, enabled: boolean) =>
  useQuery({
    queryKey: ['movement', 'cameras', range.from, range.to],
    queryFn: () => api.get<CameraMovement[]>('/tracks/cameras', period(range)),
    refetchInterval: () => (range.to > Date.now() ? 20_000 : false),
    enabled,
  })

export const useMovementDays = (cameraId: string) =>
  useQuery({
    queryKey: ['movement', 'days', cameraId],
    queryFn: () => api.get<string[]>('/tracks/days', { camera_id: cameraId }),
    refetchInterval: 5 * MINUTE,
  })
