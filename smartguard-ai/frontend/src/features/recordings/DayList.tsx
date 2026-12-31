import { useQueryClient } from '@tanstack/react-query'
import { Download, Lock, LockOpen, Play } from 'lucide-react'
import { Button, IconButton, Panel, useConfirm, useToast } from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import { length, timeWithSeconds } from '@/lib/format'
import { clipFile, TIMELINE_KEY } from '@/lib/recordings'
import { useCan } from '@/lib/session'
import type { ClipMark, RecordingLock, RecordingTimeline } from '@/lib/types'
import { clipKinds, ClipProgress } from './clip-look'

type Row = { at: number; clip: ClipMark; lock?: undefined } | { at: number; lock: RecordingLock; clip?: undefined }

/** O que aconteceu e o que foi guardado no dia. Tocar em um item leva o vídeo até ele. */
export function DayList({
  data,
  onSeek,
  className,
}: {
  data: RecordingTimeline | undefined
  onSeek: (at: number) => void
  className?: string
}) {
  const can = useCan()
  const client = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const rows: Row[] = [
    ...(data?.clips ?? []).map((clip) => ({ at: Date.parse(clip.occurred_at), clip })),
    ...(data?.locks ?? []).map((lock) => ({ at: Date.parse(lock.started_at), lock })),
  ].sort((a, b) => b.at - a.at)

  const release = async (lock: RecordingLock) => {
    const yes = await confirm({
      title: 'Liberar este trecho?',
      body: 'Ele volta a ser apagado no prazo normal das gravações. Se o prazo já passou, some em poucos minutos.',
      confirm: 'Liberar',
      danger: true,
    })
    if (!yes) return
    try {
      await api.delete(`/recordings/locks/${lock.id}`)
      toast('Trecho liberado')
    } catch (error) {
      toast(errorMessage(error), 'critical')
    }
    void client.invalidateQueries({ queryKey: TIMELINE_KEY })
  }

  return (
    <Panel title="Neste dia" className={className}>
      {rows.length === 0 && (
        <p className="text-[0.95rem] text-soft">Nada marcado. Os acontecimentos e os trechos guardados aparecem aqui.</p>
      )}
      <ul className="-my-1 max-h-[26rem] divide-y divide-line overflow-y-auto">
        {rows.map(({ clip, lock }) => {
          const item = clip ?? lock
          const start = Date.parse(item.started_at)
          const seconds = (Date.parse(item.ended_at) - start) / 1000
          const { label, icon: Icon } = clip ? clipKinds[clip.kind] : { label: 'Trecho protegido', icon: Lock }
          const time = timeWithSeconds(clip ? clip.occurred_at : lock.started_at)
          return (
            <li key={item.id} className="flex items-center gap-2 py-2">
              <Icon aria-hidden className={clip ? 'size-4 shrink-0 text-suspect' : 'size-4 shrink-0 text-attention'} />
              <div className="min-w-0 flex-1">
                <p className="truncate text-[0.95rem]">
                  <span className="font-semibold tabular-nums">{time}</span> {(clip ? clip.title : lock.note) || label}
                </p>
                <p className="text-sm text-soft">
                  {length(seconds)}
                  {lock?.created_by_name && `, protegido por ${lock.created_by_name}`}
                </p>
                {clip && <ClipProgress status={clip.status} />}
              </div>
              <IconButton label={`Ver a gravação das ${time}`} icon={Play} onClick={() => onSeek(start)} />
              {clip?.status === 'ready' && can('recordings.export') && (
                <a
                  href={clipFile(clip.id, 'video.mp4', true)}
                  aria-label={`Baixar o vídeo das ${time}`}
                  title="Baixar em MP4"
                  className="inline-grid size-11 shrink-0 place-items-center rounded-field text-soft hover:bg-raised hover:text-ink"
                >
                  <Download aria-hidden className="size-5" />
                </a>
              )}
              {lock && can('recordings.protect') && (
                <Button small icon={LockOpen} variant="ghost" onClick={() => void release(lock)}>
                  Liberar
                </Button>
              )}
            </li>
          )
        })}
      </ul>
    </Panel>
  )
}
