/** Incidentes: o que aconteceu no mesmo lugar e na mesma hora, com a nota de risco e o que alguém concluiu. */

import { useMutation, useQuery, useQueryClient, type InfiniteData } from '@tanstack/react-query'
import { CircleCheckBig, Droplets, Flame, ShieldAlert, ShieldQuestionMark, ThumbsUp, UsersRound, type LucideIcon } from 'lucide-react'
import type { Tone } from '@/components/ui'
import { api } from './api'
import { EVENT } from './behavior'
import { useLive } from './realtime'
import { every, overtake, patch } from './refresh'
import type { BehaviorNews, Incident, IncidentDetail, IncidentNews, Level, Page, Review, RiskNow, Theme } from './types'
import { usePages } from './use-pages'

export const INCIDENT = 'incident.updated'
const LIST = ['incidents']
const NOW = ['risk-now']
const one = (id: string) => ['incident', id]

export const incidentLink = (id: string) => `/incidentes/${id}`

/** A nota mínima de cada nível, de 0 a 100. */
export const FLOORS: Record<Level, number> = { info: 0, attention: 25, suspect: 50, critical: 75 }

export const themes: Record<Theme, { label: string; icon: LucideIcon }> = {
  people: { label: 'Pessoas e veículos', icon: UsersRound },
  fire: { label: 'Fogo, fumaça e gás', icon: Flame },
  water: { label: 'Água', icon: Droplets },
}
export const THEMES = Object.keys(themes) as Theme[]

interface ReviewLook {
  label: string
  /** O botão que marca assim. */
  action: string
  hint: string
  tone: Tone
  icon: LucideIcon
}

export const reviews: Record<Review, ReviewLook> = {
  pending: { label: 'Para conferir', action: 'Conferir depois', hint: 'Ninguém olhou ainda.', tone: 'neutral', icon: ShieldQuestionMark },
  confirmed: {
    label: 'Confirmado', action: 'Aconteceu de verdade', hint: 'Merecia atenção. Os vídeos ficam guardados por mais tempo.',
    tone: 'critical', icon: ShieldAlert,
  },
  harmless: {
    label: 'Sem risco', action: 'Era algo normal', hint: 'Aconteceu, mas era alguém conhecido ou nada de mais.', tone: 'ok', icon: ThumbsUp,
  },
  mistaken: { label: 'Alarme falso', action: 'O sistema se enganou', hint: 'Nada disso aconteceu.', tone: 'info', icon: CircleCheckBig },
}
export const isDismissed = ({ review }: Pick<Incident, 'review'>) => review === 'harmless' || review === 'mistaken'

/** "Portão e Quintal" ou "Portão, Quintal e mais 2". */
export function sourcesText({ sources }: Pick<Incident, 'sources'>): string {
  const names = sources.map((source) => source.name)
  if (names.length < 3) return names.join(' e ')
  return names.length === 3 ? `${names[0]}, ${names[1]} e ${names[2]}` : `${names[0]}, ${names[1]} e mais ${names.length - 2}`
}

export interface IncidentFilters {
  camera_id?: string
  theme?: string
  rule?: string
  /** O menor nível que interessa. */
  level?: string
  review?: string
  open?: boolean
  since?: string
  limit?: number
}

/** Do mais novo para o mais antigo. Os que estão na tela mudam junto com o que acontece. */
export function useIncidents(filters: IncidentFilters = {}, enabled = true) {
  const client = useQueryClient()
  useLive<IncidentNews>(INCIDENT, ({ news, incident }) => {
    client.setQueriesData<InfiniteData<Page<Incident>>>({ queryKey: LIST }, (old) =>
      old && { ...old, pages: old.pages.map((page) => ({ ...page, items: page.items.map((item) => (item.id === incident.id ? incident : item)) })) },
    )
    // Um novo, outra nota ou outra conclusão podem fazer o incidente entrar em uma lista com filtros, ou sair dela.
    if (news === 'update' || news === 'end') void overtake(client, LIST)
    else void client.invalidateQueries({ queryKey: LIST })
  })
  return usePages<Incident>(LIST, '/incidents', { limit: 20, ...filters }, 30_000, enabled)
}

/** Um incidente com a linha do tempo e o histórico da nota. */
export function useIncident(id: string) {
  const client = useQueryClient()
  const key = one(id)
  useLive<IncidentNews>(INCIDENT, ({ incident }) => {
    if (incident.id !== id) return
    patch<IncidentDetail>(client, key, (old) => ({ ...old, ...incident }))
    // A linha do tempo e o histórico só vêm na busca.
    void client.invalidateQueries({ queryKey: key })
  })
  useLive<BehaviorNews>(EVENT, ({ event }) => {
    if (event.incident_id !== id) return
    patch<IncidentDetail>(client, key, (old) => ({ ...old, timeline: old.timeline.map((item) => (item.id === event.id ? event : item)) }))
    void overtake(client, key)
  })
  // Fora desta página os avisos não são ouvidos: ao abrir de novo, o que ficou guardado pode ser antigo.
  return useQuery({ queryKey: key, queryFn: () => api.get<IncidentDetail>(`/incidents/${id}`), staleTime: 0, refetchInterval: every(60_000) })
}

export function useRiskNow(enabled = true) {
  const client = useQueryClient()
  useLive<IncidentNews>(INCIDENT, ({ news }) => {
    if (news !== 'update') void client.invalidateQueries({ queryKey: NOW })
  })
  return useQuery({ queryKey: NOW, queryFn: () => api.get<RiskNow>('/incidents/now'), refetchInterval: every(30_000), enabled })
}

/** Guarda o que alguém concluiu sobre um incidente. */
export function useReview(id: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: { review: Review; note: string | null }) => api.put<Incident>(`/incidents/${id}/review`, body),
    onSuccess: (incident) => {
      patch<IncidentDetail>(client, one(id), (old) => ({ ...old, ...incident }))
      for (const queryKey of [one(id), LIST, NOW]) void client.invalidateQueries({ queryKey })
    },
  })
}
