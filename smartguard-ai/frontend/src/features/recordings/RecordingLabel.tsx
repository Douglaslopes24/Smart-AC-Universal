import { CircleDashed, CircleDot, CircleHelp, CircleOff, HardDrive, Hourglass, type LucideIcon } from 'lucide-react'
import { Status, type Tone } from '@/components/ui'
import type { RecordingState, RecordingStatus } from '@/lib/types'

const looks: Record<RecordingState, { tone: Tone; icon: LucideIcon; label: string }> = {
  recording: { tone: 'ok', icon: CircleDot, label: 'Gravando' },
  starting: { tone: 'neutral', icon: CircleDashed, label: 'Começando a gravar' },
  waiting: { tone: 'critical', icon: Hourglass, label: 'Sem gravar' },
  off: { tone: 'neutral', icon: CircleOff, label: 'Gravação desligada' },
  full: { tone: 'critical', icon: HardDrive, label: 'Sem gravar: disco cheio' },
  unknown: { tone: 'attention', icon: CircleHelp, label: 'Gravação sem informação' },
}

/** `reason` acrescenta por que a câmera está sem gravar. */
export function RecordingLabel({ status, reason = false }: { status: RecordingStatus; reason?: boolean }) {
  const { tone, icon, label } = looks[status.state]
  const why = reason && status.state === 'waiting' && status.detail
  return (
    <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-0.5">
      <Status tone={tone} icon={icon}>
        {status.state === 'recording' && status.mode === 'events' ? 'Gravando só eventos' : label}
      </Status>
      {why && <span className="text-sm text-soft">{why}</span>}
    </span>
  )
}
