import { useQueryClient } from '@tanstack/react-query'
import { Download, Lock, LockOpen, Play, type LucideIcon } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Button, IconButton, Panel, toneIcon, toneText, useConfirm, useToast } from '@/components/ui'
import { EventDialog } from '@/features/behavior/EventDialog'
import { api, errorMessage } from '@/lib/api'
import { levels } from '@/lib/behavior'
import { cx } from '@/lib/cx'
import { length, timeWithSeconds } from '@/lib/format'
import { clipFile, TIMELINE_KEY } from '@/lib/recordings'
import { useCan } from '@/lib/session'
import type { BehaviorMark, ClipMark, Period, RecordingLock, RecordingTimeline } from '@/lib/types'
import { clipKinds, ClipProgress } from './clip-look'

/** O vídeo começa antes do acontecimento, para dar tempo de ver como foi. */
const LEAD_MS = 5000

type Row =
  | { kind: 'event'; at: number; id: string; event: BehaviorMark; clip?: ClipMark }
  | { kind: 'clip'; at: number; id: string; clip: ClipMark }
  | { kind: 'lock'; at: number; id: string; lock: RecordingLock }

/** O que aconteceu e o que foi guardado, do mais novo para o mais antigo. */
export function dayRows({ clips = [], locks = [] }: Partial<Pick<RecordingTimeline, 'clips' | 'locks'>>, events: BehaviorMark[]): Row[] {
  const told = new Set(events.map((event) => event.clip_id))
  return [
    ...events.map((event): Row => ({
      kind: 'event', at: Date.parse(event.occurred_at), id: event.id, event, clip: clips.find((clip) => clip.id === event.clip_id),
    })),
    // O vídeo de um acontecimento da lista aparece junto com ele.
    ...clips.filter((clip) => !told.has(clip.id)).map((clip): Row => ({ kind: 'clip', at: Date.parse(clip.occurred_at), id: clip.id, clip })),
    ...locks.map((lock): Row => ({ kind: 'lock', at: Date.parse(lock.started_at), id: lock.id, lock })),
  ].sort((a, b) => b.at - a.at)
}

const secondsOf = ({ started_at, ended_at }: Period) => (Date.parse(ended_at) - Date.parse(started_at)) / 1000

function Item({ icon: Icon, color, time, title, detail, onOpen, children }: {
  icon: LucideIcon
  color: string
  time: string
  title: string
  detail: string
  /** Com detalhes para mostrar, o título vira um botão. */
  onOpen?: () => void
  children: ReactNode
}) {
  const look = 'line-clamp-2 text-left text-[0.95rem] leading-snug'
  return (
    <li className="flex items-center gap-2 py-2">
      <Icon aria-hidden className={cx('mt-1 size-4 shrink-0 self-start', color)} />
      <div className="min-w-0 flex-1">
        <p className="text-sm text-soft">
          <span className="text-[0.95rem] font-semibold text-ink tabular-nums">{time}</span> {detail}
        </p>
        {onOpen ? (
          <button type="button" onClick={onOpen} title={title} className={cx(look, 'hover:underline')}>
            {title}
          </button>
        ) : (
          <p className={look} title={title}>
            {title}
          </p>
        )}
      </div>
      {children}
    </li>
  )
}

/** O que aconteceu e o que foi guardado no dia. Tocar em um item leva o vídeo até ele. */
export function DayList({ data, events = [], onSeek, className }: {
  data: RecordingTimeline | undefined
  events?: BehaviorMark[]
  onSeek: (at: number) => void
  className?: string
}) {
  const can = useCan()
  const client = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const [open, setOpen] = useState<string | null>(null)
  const rows = dayRows(data ?? {}, events)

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
  const play = (time: string, at: number) => <IconButton label={`Ver a gravação das ${time}`} icon={Play} onClick={() => onSeek(at)} />
  const video = (time: string, clip: ClipMark | undefined) =>
    clip?.status === 'ready' &&
    can('recordings.export') && (
      <a
        href={clipFile(clip.id, 'video.mp4', true)}
        aria-label={`Baixar o vídeo das ${time}`}
        title="Baixar em MP4"
        className="inline-grid size-11 shrink-0 place-items-center rounded-field text-soft hover:bg-raised hover:text-ink"
      >
        <Download aria-hidden className="size-5" />
      </a>
    )

  return (
    <Panel title="Neste dia" className={className}>
      {rows.length === 0 && (
        <p className="text-[0.95rem] text-soft">Nada marcado. Os acontecimentos e os trechos guardados aparecem aqui.</p>
      )}
      <ul data-day-list className="-my-1 max-h-[26rem] divide-y divide-line overflow-y-auto">
        {rows.map((row) => {
          if (row.kind === 'event') {
            const { event, clip } = row
            const { label, tone } = levels[event.level]
            const time = timeWithSeconds(event.occurred_at)
            const seconds = secondsOf({ started_at: event.occurred_at, ended_at: event.ended_at })
            return (
              <Item
                key={row.id}
                icon={toneIcon[tone]}
                color={toneText[tone]}
                time={time}
                title={event.title}
                detail={seconds >= 1 ? `${label}, ${length(seconds)}` : label}
                onOpen={() => setOpen(event.id)}
              >
                {play(time, row.at - LEAD_MS)}
                {video(time, clip)}
              </Item>
            )
          }
          if (row.kind === 'clip') {
            const { clip } = row
            const { label, icon } = clipKinds[clip.kind]
            const time = timeWithSeconds(clip.occurred_at)
            return (
              <Item key={row.id} icon={icon} color="text-soft" time={time} title={clip.title || label} detail={length(secondsOf(clip))}>
                <ClipProgress status={clip.status} />
                {play(time, Date.parse(clip.started_at))}
                {video(time, clip)}
              </Item>
            )
          }
          const { lock } = row
          const time = timeWithSeconds(lock.started_at)
          return (
            <Item
              key={row.id}
              icon={Lock}
              color="text-ok"
              time={time}
              title={lock.note || 'Trecho protegido'}
              detail={`${length(secondsOf(lock))}${lock.created_by_name ? `, protegido por ${lock.created_by_name}` : ''}`}
            >
              {play(time, row.at)}
              {can('recordings.protect') && (
                <Button small icon={LockOpen} variant="ghost" onClick={() => void release(lock)}>
                  Liberar
                </Button>
              )}
            </Item>
          )
        })}
      </ul>
      <EventDialog
        id={open}
        onClose={() => setOpen(null)}
        onReplay={(at) => {
          setOpen(null)
          onSeek(at)
        }}
      />
    </Panel>
  )
}
