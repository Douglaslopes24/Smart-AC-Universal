import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo } from 'react'
import { api } from './api'
import { useLive } from './realtime'
import { every, patch } from './refresh'
import type { Camera, CameraStatus, Environment } from './types'

export const CAMERAS_KEY = ['cameras']
export const ENVIRONMENTS_KEY = ['environments']

/** Câmeras com a situação atualizada na hora pelos avisos do servidor. */
export function useCameras() {
  const client = useQueryClient()
  const query = useQuery({ queryKey: CAMERAS_KEY, queryFn: () => api.get<Camera[]>('/cameras'), refetchInterval: every(30_000) })
  useLive<{ id: string } & CameraStatus>('camera.status', ({ id, ...status }) => {
    patch<Camera[]>(client, CAMERAS_KEY, (list) =>
      list.map((camera) => (camera.id === id && camera.enabled ? { ...camera, status } : camera)),
    )
    void client.invalidateQueries({ queryKey: ['camera-events', id] })
  })
  const reload = () => {
    void client.invalidateQueries({ queryKey: CAMERAS_KEY })
    void client.invalidateQueries({ queryKey: ENVIRONMENTS_KEY })
  }
  useLive('camera.changed', reload)
  useLive('camera.measured', reload)
  return query
}

export function useEnvironments() {
  return useQuery({ queryKey: ENVIRONMENTS_KEY, queryFn: () => api.get<Environment[]>('/environments') })
}

export interface CameraGroup {
  environment: Environment | null
  cameras: Camera[]
}

/** Câmeras por ambiente, na ordem escolhida. As sem ambiente ficam no fim. */
export function groupCameras(cameras: Camera[], environments: Environment[]): CameraGroup[] {
  const groups: CameraGroup[] = environments.map((environment) => ({
    environment,
    cameras: cameras.filter((camera) => camera.environment_id === environment.id),
  }))
  const known = new Set(environments.map((environment) => environment.id))
  groups.push({
    environment: null,
    cameras: cameras.filter((camera) => !camera.environment_id || !known.has(camera.environment_id)),
  })
  return groups.filter((group) => group.cameras.length > 0)
}

export function useCameraNames(): Map<string, string> {
  const { data } = useCameras()
  return useMemo(() => new Map(data?.map((camera) => [camera.id, camera.name])), [data])
}

export const countByState = (cameras: Camera[]) => ({
  total: cameras.filter((camera) => camera.enabled).length,
  online: cameras.filter((camera) => camera.status.status === 'online').length,
  offline: cameras.filter((camera) => camera.status.status === 'offline').length,
})
