import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './api'
import { useLive } from './realtime'
import { every, patch } from './refresh'
import type { Camera, Clip, RecordingStatus, RecordingStatuses, RecordingTimeline, StorageStatus } from './types'
import { usePages } from './use-pages'
import { dayBounds, dayOf } from './zoned'

export const STATUS_KEY = ['recording-status']
export const STORAGE_KEY = ['recording-storage']
export const TIMELINE_KEY = ['timeline']
export const CLIPS_KEY = ['clips']
const DAYS_KEY = ['recording-days']

/** Situação da gravação de cada câmera, atualizada na hora pelos avisos do servidor. */
export function useRecordingStatus(enabled = true) {
  const client = useQueryClient()
  const query = useQuery({
    queryKey: STATUS_KEY,
    queryFn: () => api.get<RecordingStatuses>('/recordings/status'),
    refetchInterval: every(20_000),
    enabled,
  })
  useLive<{ id: string } & RecordingStatus>('recording.status', ({ id, ...status }) => {
    patch<RecordingStatuses>(client, STATUS_KEY, (old) => ({ ...old, cameras: { ...old.cameras, [id]: status } }))
  })
  const of = (id: string): RecordingStatus | undefined => query.data && (query.data.cameras[id] ?? query.data.unknown)
  return { ...query, of }
}

export function useStorage(enabled = true) {
  const client = useQueryClient()
  useLive('system.storage', () => void client.invalidateQueries({ queryKey: STORAGE_KEY }))
  return useQuery({
    queryKey: STORAGE_KEY,
    queryFn: () => api.get<StorageStatus | null>('/recordings/storage'),
    refetchInterval: ({ state }) => (state.data?.lost?.removing ? 2_000 : 30_000),
    enabled,
  })
}

export function useRemoveLost() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: () => api.delete('/recordings/lost'),
    onSuccess: () => client.invalidateQueries({ queryKey: STORAGE_KEY }),
  })
}

export const useRecordedDays = (cameraId: string | undefined) =>
  useQuery({
    queryKey: [...DAYS_KEY, cameraId],
    queryFn: () => api.get<string[]>('/recordings/days', { camera_id: cameraId }),
    enabled: Boolean(cameraId),
    refetchInterval: 300_000,
  })

export function useTimeline(cameraId: string | undefined, day: string) {
  const [from, to] = dayBounds(day)
  const query = useQuery({
    queryKey: [...TIMELINE_KEY, cameraId, day],
    queryFn: () =>
      api.get<RecordingTimeline>('/recordings/timeline', {
        camera_id: cameraId,
        from: new Date(from).toISOString(),
        to: new Date(to).toISOString(),
      }),
    enabled: Boolean(cameraId),
    // O dia de hoje continua crescendo enquanto se assiste.
    refetchInterval: () => (day === dayOf(Date.now()) ? 15_000 : false),
  })
  const client = useQueryClient()
  useLive<{ camera_id: string | null }>('recording.clip', (clip) => {
    if (clip.camera_id === cameraId) void client.invalidateQueries({ queryKey: [...TIMELINE_KEY, cameraId] })
  })
  return query
}

export function useClips(filters: { camera_id?: string; kind?: string; protected?: string; since?: string; until?: string }) {
  const client = useQueryClient()
  useLive('recording.clip', () => void client.invalidateQueries({ queryKey: CLIPS_KEY }))
  return usePages<Clip>(CLIPS_KEY, '/clips', { limit: 24, ...filters })
}

export const clipFile = (id: string, file: 'video.mp4' | 'photo.jpg' | 'thumb.jpg', download = false) =>
  `/api/v1/clips/${id}/${file}${download ? '?download=true' : ''}`

/** Segundos do vídeo até um instante. */
export function clipPosition({ started_at, details }: Pick<Clip, 'started_at' | 'details'>, at: string) {
  const [start, end] = [Date.parse(started_at), Date.parse(at)]
  const missing = (details.gaps ?? []).reduce(
    (sum, gap) => sum + Math.max(0, Math.min(end, Date.parse(gap.to)) - Math.max(start, Date.parse(gap.from))),
    0,
  )
  return Math.max(0, end - start - missing) / 1000
}

/** Endereço da página de gravações, aberta na câmera e no instante pedidos. */
export const replayLink = (cameraId: string, at?: string | number) =>
  `/gravacoes?camera=${cameraId}${at === undefined ? '' : `&em=${encodeURIComponent(new Date(at).toISOString())}`}`

/** Câmeras que deveriam estar gravando agora e quantas de fato estão. */
export function countRecording(cameras: Camera[], statuses: RecordingStatuses | undefined) {
  const wanted = cameras.filter((camera) => camera.enabled && statuses?.cameras[camera.id]?.mode !== 'off')
  const state = (camera: Camera) => statuses?.cameras[camera.id]?.state
  return {
    wanted: wanted.length,
    recording: wanted.filter((camera) => state(camera) === 'recording').length,
    stopped: wanted.filter((camera) => state(camera) !== 'recording'),
  }
}
