/** Fogo, fumaça, água e os sensores físicos: nomes, desenhos e dados que mudam na hora. */

import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlarmSmoke, CloudAlert, CloudFog, Droplets, Flame, Thermometer, ThermometerSun, Waves, Wind, type LucideIcon,
} from 'lucide-react'
import type { Tone } from '@/components/ui'
import { api } from './api'
import { number } from './format'
import { useLive } from './realtime'
import { every, overtake, patch, settle } from './refresh'
import type { BehaviorEvent, FoundSensor, Hazard, HomeAssistant, IntegrationStatus, Sensor, SensorKind, SensorLive, Watchfulness } from './types'

interface HazardLook {
  label: string
  icon: LucideIcon
  /** Sobre a imagem da câmera. Nunca aparece sem o nome. */
  color: string
  hint: string
}

export const hazards: Record<Hazard, HazardLook> = {
  fire: { label: 'Fogo', icon: Flame, color: '#ff8a3d', hint: 'Chamas que se mexem e continuam no mesmo lugar.' },
  smoke: { label: 'Fumaça', icon: CloudFog, color: '#d5dbe3', hint: 'Neblina e vapor se parecem com ela. Em lugares assim, prefira a sensibilidade baixa.' },
  water: {
    label: 'Água no chão', icon: Waves, color: '#5bb8ff',
    hint: 'Para garagens, porões e lavanderias. Ao ar livre, cada chuva vira um aviso.',
  },
}
export const HAZARDS = Object.keys(hazards) as Hazard[]
export const isHazard = (key: string): key is Hazard => key in hazards

export const watchfulness: Record<Watchfulness, string> = {
  off: 'Não procurar', low: 'Sensibilidade baixa', normal: 'Sensibilidade normal', high: 'Sensibilidade alta',
}

interface SensorLook {
  label: string
  icon: LucideIcon
  /** Nível sugerido. Quem cadastra pode mudar. */
  level: Sensor['level']
  numeric?: boolean
}

export const sensorKinds: Record<SensorKind, SensorLook> = {
  smoke: { label: 'Fumaça', icon: AlarmSmoke, level: 'critical' },
  heat: { label: 'Calor', icon: ThermometerSun, level: 'critical' },
  gas: { label: 'Gás', icon: Wind, level: 'critical' },
  co: { label: 'Monóxido de carbono', icon: CloudAlert, level: 'critical' },
  temperature: { label: 'Temperatura', icon: Thermometer, level: 'suspect', numeric: true },
  leak: { label: 'Vazamento de água', icon: Droplets, level: 'suspect' },
  flood: { label: 'Inundação', icon: Waves, level: 'critical' },
}
export const SENSOR_KINDS = Object.keys(sensorKinds) as SensorKind[]

/** Desenho de cada acontecimento do ambiente. */
export const environmentIcons: Record<string, LucideIcon> = {
  ...Object.fromEntries(HAZARDS.map((key) => [key, hazards[key].icon])),
  ...Object.fromEntries(SENSOR_KINDS.map((key) => [`${key}_sensor`, sensorKinds[key].icon])),
}
/** Veio do ambiente, e não do que alguém fez. */
export const isEnvironmental = ({ rule }: Pick<BehaviorEvent, 'rule'>) => rule in environmentIcons
/** Motivos para sair do local antes de qualquer outra coisa. */
export const isBurning = ({ rule }: Pick<BehaviorEvent, 'rule'>) =>
  ['fire', 'smoke', 'smoke_sensor', 'heat_sensor', 'gas_sensor', 'co_sensor'].includes(rule)

/** "31,5 °C" */
export const reading = (value: number, unit: string | null) => `${number(value, Number.isInteger(value) ? 0 : 1)} ${unit ?? '°C'}`

/** O que um sensor diz agora, em palavras. */
export function sensorStatus({ enabled, live, limit, unit, level }: Pick<Sensor, 'enabled' | 'live' | 'limit' | 'unit' | 'level'>): { tone: Tone; text: string } {
  if (!enabled) return { tone: 'neutral', text: 'Desativado' }
  const value = live.value === null ? null : reading(live.value, unit)
  switch (live.state) {
    case 'on':
      return { tone: level === 'info' ? 'info' : level, text: value && limit !== null ? `${value}, acima de ${reading(limit, unit)}` : 'Acionado' }
    case 'off':
      return { tone: 'ok', text: value ?? 'Normal' }
    case 'silent':
      return { tone: 'attention', text: 'Não responde' }
    case 'missing':
      return { tone: 'attention', text: 'Não existe mais no Home Assistant' }
    case 'unknown':
      return { tone: 'attention', text: 'Sem informação' }
  }
}

// ---------------------------------------------------------------- servidor

export const SENSORS = ['sensors']
const HOME = ['home-assistant']
export const FOUND = [...HOME, 'sensors']
export const HOME_URL = '/integrations/home-assistant'

/** Sensores cadastrados, com o que cada um diz agora. */
export function useSensors(enabled = true) {
  const client = useQueryClient()
  useLive<SensorLive & { id: string }>('sensor.state', ({ id, ...live }) =>
    patch<Sensor[]>(client, SENSORS, (old) => old.map((sensor) => (sensor.id === id ? { ...sensor, live } : sensor))),
  )
  useLive('sensor.changed', () => {
    void client.invalidateQueries({ queryKey: SENSORS })
    // Fora da tela, a lista do que dá para cadastrar não se atualiza sozinha. É melhor não ter do que mostrar a antiga.
    client.removeQueries({ queryKey: FOUND, type: 'inactive' })
  })
  return useQuery({ queryKey: SENSORS, queryFn: () => api.get<Sensor[]>('/sensors'), refetchInterval: every(30_000), enabled })
}

/** A ligação com o Home Assistant e como ela vai. */
export function useHomeAssistant(enabled = true) {
  const client = useQueryClient()
  useLive<IntegrationStatus & { key: string }>('integration.status', ({ key, ...status }) => {
    if (key !== 'home_assistant') return
    patch<HomeAssistant>(client, HOME, (old) => ({ ...old, status }))
    void overtake(client, HOME)
    void client.invalidateQueries({ queryKey: FOUND })
  })
  const query = useQuery({
    queryKey: HOME,
    queryFn: () => api.get<HomeAssistant>(HOME_URL),
    refetchInterval: every(15_000),
    // Os avisos só são ouvidos com esta parte da tela aberta. Ao abrir, a situação guardada pode ser antiga.
    staleTime: 0,
    enabled,
  })
  return { ...query, set: (value: HomeAssistant) => settle(client, HOME, value), refresh: () => client.invalidateQueries({ queryKey: HOME }) }
}

/** O que existe no Home Assistant e pode ser cadastrado. */
export const useFoundSensors = (enabled: boolean) =>
  useQuery({ queryKey: FOUND, queryFn: () => api.get<FoundSensor[]>(`${HOME_URL}/sensors`), refetchInterval: 5000, enabled })
