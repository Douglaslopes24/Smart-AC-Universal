import { CircleDashed, CircleHelp, CircleOff, Gauge, OctagonAlert, ScanSearch, type LucideIcon } from 'lucide-react'
import { Status, type Tone } from '@/components/ui'
import type { CameraAnalysis, DetectionState } from '@/lib/types'

const looks: Record<DetectionState, { tone: Tone; icon: LucideIcon; label: string }> = {
  active: { tone: 'ok', icon: ScanSearch, label: 'Analisando' },
  late: { tone: 'attention', icon: Gauge, label: 'Analisando menos imagens' },
  starting: { tone: 'neutral', icon: CircleDashed, label: 'Começando a analisar' },
  waiting: { tone: 'attention', icon: CircleDashed, label: 'Esperando a imagem' },
  off: { tone: 'neutral', icon: CircleOff, label: 'Análise desligada' },
  error: { tone: 'critical', icon: OctagonAlert, label: 'Sem analisar' },
  unknown: { tone: 'attention', icon: CircleHelp, label: 'Análise sem informação' },
}

/** `reason` acrescenta o motivo quando a análise não está normal. */
export function AnalysisLabel({ status, reason = false }: { status: CameraAnalysis; reason?: boolean }) {
  const { tone, icon, label } = looks[status.state]
  return (
    <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-0.5">
      <Status tone={tone} icon={icon}>
        {label}
      </Status>
      {reason && status.detail && <span className="text-sm text-soft">{status.detail}</span>}
    </span>
  )
}
