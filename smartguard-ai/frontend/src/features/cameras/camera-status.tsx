import { CircleDashed, CircleHelp, CirclePause, FlaskConical, Video, VideoOff, type LucideIcon } from 'lucide-react'
import { Status, type Tone } from '@/components/ui'
import type { CameraState, StreamInfo } from '@/lib/types'
import { bitrate, number } from '@/lib/format'

const looks: Record<CameraState, { tone: Tone; icon: LucideIcon; label: string }> = {
  online: { tone: 'ok', icon: Video, label: 'No ar' },
  offline: { tone: 'critical', icon: VideoOff, label: 'Fora do ar' },
  connecting: { tone: 'neutral', icon: CircleDashed, label: 'Conectando' },
  unknown: { tone: 'attention', icon: CircleHelp, label: 'Sem informação' },
  disabled: { tone: 'neutral', icon: CirclePause, label: 'Desativada' },
}

export function CameraStatusLabel({ state }: { state: CameraState }) {
  const { tone, icon, label } = looks[state]
  return (
    <Status tone={tone} icon={icon}>
      {label}
    </Status>
  )
}

/** Marca obrigatória em toda imagem que não vem de uma câmera de verdade. */
export function SimulationBadge({ className = '' }: { className?: string }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border border-attention bg-deep px-2 py-0.5 text-xs font-semibold text-attention ${className}`}
    >
      <FlaskConical aria-hidden className="size-3" />
      Simulação
    </span>
  )
}

const codecs: Record<string, string> = { h264: 'H.264', hevc: 'H.265', h265: 'H.265', mjpeg: 'MJPEG', av1: 'AV1' }
export const codecName = (codec: string) => codecs[codec] ?? codec.toUpperCase()

/** "1920 × 1080, 15 quadros por segundo, H.264, 2,1 Mbps" */
export function describeStream(info: Pick<StreamInfo, 'codec' | 'width' | 'height' | 'fps'> & { kbps?: number | null }): string {
  return [
    `${info.width} × ${info.height}`,
    info.fps ? `${number(info.fps)} quadros por segundo` : '',
    codecName(info.codec),
    info.kbps ? bitrate(info.kbps * 1000) : '',
  ]
    .filter(Boolean)
    .join(', ')
}
