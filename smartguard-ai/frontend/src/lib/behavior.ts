/** O que o motor de comportamento percebeu: nomes, listas e avisos na hora. */

import { useQuery, useQueryClient, type InfiniteData } from '@tanstack/react-query'
import type { Tone } from '@/components/ui'
import { api } from './api'
import { useLive } from './realtime'
import { every, overtake } from './refresh'
import type { BehaviorEvent, BehaviorMark, BehaviorNews, BehaviorRule, BehaviorToday, Level, Page, Stage } from './types'
import { usePages } from './use-pages'
import { dayBounds, dayOf } from './zoned'

export const levels: Record<Level, { label: string; tone: Tone; hint: string; fill: string }> = {
  info: { label: 'Informativo', tone: 'info', hint: 'Só para saber.', fill: 'bg-info' },
  attention: { label: 'Atenção', tone: 'attention', hint: 'Merece uma olhada.', fill: 'bg-attention' },
  suspect: { label: 'Suspeito', tone: 'suspect', hint: 'Precisa ser conferido logo.', fill: 'bg-suspect' },
  critical: { label: 'Crítico', tone: 'critical', hint: 'Exige ação imediata.', fill: 'bg-critical' },
}
export const LEVELS = Object.keys(levels) as Level[]

export const stages: Record<Stage, { label: string; hint: string }> = {
  detection: { label: 'Detecção', hint: 'Foi visto, mas por pouco tempo para ter certeza.' },
  suspicion: { label: 'Suspeita', hint: 'Um comportamento foi medido. Não quer dizer que alguém fez algo errado.' },
  confirmed: { label: 'Confirmado', hint: 'O fato se manteve por tempo suficiente para não ser um engano da câmera.' },
}
/** No ambiente, quem confirma é um sensor físico. */
export const environmentStages: Record<Stage, { label: string; hint: string }> = {
  detection: stages.detection,
  suspicion: { label: 'Não confirmado', hint: 'Só a câmera viu. Nenhum sensor do mesmo lugar acionou.' },
  confirmed: { label: 'Confirmado', hint: 'Um sensor físico acionou.' },
}

const EVENTS_KEY = ['behavior-events']
export const TODAY_KEY = ['behavior-today']
const MARKS_KEY = ['behavior-marks']
export const EVENT = 'behavior.event'

export interface EventFilters {
  camera_id?: string
  zone_id?: string
  rule?: string
  /** O menor nível que interessa. */
  level?: string
  since?: string
  until?: string
  limit?: number
}

/** Acontecimentos, do mais novo para o mais antigo. Os que estão na tela mudam junto com o que acontece. */
export function useEvents(filters: EventFilters = {}, enabled = true) {
  const client = useQueryClient()
  useLive<BehaviorNews>(EVENT, ({ news, event }) => {
    if (news === 'new') {
      void client.invalidateQueries({ queryKey: EVENTS_KEY })
      return
    }
    client.setQueriesData<InfiniteData<Page<BehaviorEvent>>>({ queryKey: EVENTS_KEY }, (old) =>
      old && { ...old, pages: old.pages.map((page) => ({ ...page, items: page.items.map((item) => (item.id === event.id ? event : item)) })) },
    )
    void overtake(client, EVENTS_KEY)
  })
  return usePages<BehaviorEvent>(EVENTS_KEY, '/behavior/events', { limit: 24, ...filters }, 30_000, enabled)
}

export function useBehaviorToday() {
  const client = useQueryClient()
  useLive<BehaviorNews>(EVENT, ({ news }) => {
    if (news === 'new') void client.invalidateQueries({ queryKey: TODAY_KEY })
  })
  return useQuery({ queryKey: TODAY_KEY, queryFn: () => api.get<BehaviorToday>('/behavior/today'), refetchInterval: every(30_000) })
}

/** Acontecimentos do dia em uma câmera, para a linha do tempo das gravações. */
export function useEventMarks(cameraId: string, day: string, enabled: boolean) {
  const [from, to] = dayBounds(day)
  const client = useQueryClient()
  useLive<BehaviorNews>(EVENT, ({ event }) => {
    if (event.camera_id === cameraId) void client.invalidateQueries({ queryKey: [...MARKS_KEY, cameraId] })
  })
  return useQuery({
    queryKey: [...MARKS_KEY, cameraId, day],
    queryFn: () =>
      api.get<BehaviorMark[]>('/behavior/events/marks', {
        camera_id: cameraId, from: new Date(from).toISOString(), to: new Date(to).toISOString(),
      }),
    refetchInterval: () => (day === dayOf(Date.now()) ? 20_000 : false),
    enabled,
  })
}

/** Os comportamentos que o sistema procura. A lista é do servidor e só muda em uma atualização. */
export const useBehaviorRules = () =>
  useQuery({ queryKey: ['behavior-rules'], queryFn: () => api.get<BehaviorRule[]>('/behavior/rules'), staleTime: Infinity })

/** ``pass`` escolhe uma das passagens anteriores de quem passou várias vezes. */
export const eventPhoto = (id: string, pass?: number) =>
  `/api/v1/behavior/events/${id}/photo.jpg${pass === undefined ? '' : `?pass=${pass}`}`
