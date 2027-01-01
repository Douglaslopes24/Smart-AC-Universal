import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { useLive } from '@/lib/realtime'
import { every, patch } from '@/lib/refresh'
import type { Metrics, MetricsPoint, Overview, Service } from '@/lib/types'

const OVERVIEW = ['system', 'overview']
const HISTORY = ['system', 'history']

/** Situação do servidor: lida uma vez e mantida atual pelos avisos em tempo real. */
export function useOverview() {
  const client = useQueryClient()
  const query = useQuery({ queryKey: OVERVIEW, queryFn: () => api.get<Overview>('/system/overview'), refetchInterval: every(60_000) })
  useLive<Metrics>('system.metrics', (metrics) => patch<Overview>(client, OVERVIEW, (old) => ({ ...old, metrics })))
  useLive<{ items: Service[] }>('system.services', ({ items }) => patch<Overview>(client, OVERVIEW, (old) => ({ ...old, services: items })))
  return query
}

export function useMetricsHistory(minutes = 60) {
  return useQuery({
    queryKey: [...HISTORY, minutes],
    queryFn: () => api.get<MetricsPoint[]>('/system/metrics/history', { minutes }),
    refetchInterval: 15_000,
  })
}
