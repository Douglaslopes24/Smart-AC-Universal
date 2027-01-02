import { ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Status, toneIcon, toneText } from '@/components/ui'
import { useChannels, useRecipients } from '@/lib/alerts'
import { countByState, useCameras } from '@/lib/cameras'
import { cx } from '@/lib/cx'
import { useDetection } from '@/lib/detection'
import { useHomeAssistant, useSensors } from '@/lib/environment'
import { findTroubles, type Trouble } from '@/lib/health'
import { useRiskNow } from '@/lib/incidents'
import { countRecording, useRecordingStatus, useStorage } from '@/lib/recordings'
import { useCan } from '@/lib/session'
import { useOverview } from './use-overview'

function Row({ trouble: { tone, title, detail, to } }: { trouble: Trouble }) {
  const Icon = toneIcon[tone]
  const inside = (
    <>
      <Icon role="img" aria-label={tone === 'critical' ? 'Urgente' : 'Atenção'} className={cx('mt-0.5 size-5 shrink-0', toneText[tone])} />
      <span className="min-w-0 flex-1">
        <span className="block leading-snug font-semibold">{title}</span>
        {detail && <span className="mt-0.5 block text-sm text-soft">{detail}</span>}
      </span>
      {to && <ChevronRight aria-hidden className="mt-0.5 size-5 shrink-0 text-faint" />}
    </>
  )
  const look = 'flex gap-3 px-4 py-3 sm:px-5'
  return to ? (
    <Link to={to} className={cx(look, 'hover:bg-raised')}>
      {inside}
    </Link>
  ) : (
    <div className={look}>{inside}</div>
  )
}

/** A primeira coisa do painel: se está tudo bem, uma linha. Se não, o que fazer e onde. */
export function HealthPanel() {
  const can = useCan()
  const owner = can('alerts.manage')
  const reads = {
    overview: useOverview(),
    cameras: useCameras(),
    recording: useRecordingStatus(),
    storage: useStorage(),
    analysis: useDetection(),
    risk: useRiskNow(can('incidents.review')),
    channels: useChannels(owner),
    recipients: useRecipients(owner),
    home: useHomeAssistant(can('settings.manage')),
    sensors: useSensors(),
  }
  const list = Object.values(reads)
  // Dizer que está tudo bem antes de ler tudo seria um palpite.
  if (list.some(({ isLoading }) => isLoading)) return null
  const cameras = reads.cameras.data ?? []
  const unread = list.some(({ isError, data }) => isError && data === undefined)
  const troubles = findTroubles(
    {
      overview: reads.overview.data, cameras, recording: reads.recording.data, storage: reads.storage.data, analysis: reads.analysis.data,
      pending: reads.risk.data?.pending, channels: reads.channels.data, recipients: reads.recipients.data, home: reads.home.data, sensors: reads.sensors.data,
    },
    can,
  )
  if (unread)
    troubles.push({ key: 'unread', tone: 'attention', title: 'Parte da situação não pôde ser lida', detail: 'O painel tenta de novo sozinho em alguns segundos.' })
  if (!troubles.length) {
    if (!cameras.length) return null
    const { online } = countByState(cameras)
    const { recording } = countRecording(cameras, reads.recording.data)
    return (
      <section aria-label="Situação do sistema" data-health="ok" className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-card border border-line bg-panel px-4 py-3 sm:px-5 xl:mb-5">
        <Status tone="ok" className="font-semibold">
          Tudo funcionando
        </Status>
        <span className="text-sm text-soft">
          {online === 1 ? '1 câmera no ar' : `${online} câmeras no ar`}, {recording === 1 ? '1 gravando' : `${recording} gravando`}.
        </span>
      </section>
    )
  }
  return (
    <section aria-label="Precisa de você" data-health="troubles" className="mb-4 overflow-hidden rounded-card border border-line bg-panel xl:mb-5">
      <h2 className="border-b border-line px-4 py-2.5 text-lg font-semibold sm:px-5">Precisa de você</h2>
      <ul className="divide-y divide-line">
        {troubles.map((trouble) => (
          <li key={trouble.key} data-trouble={trouble.key}>
            <Row trouble={trouble} />
          </li>
        ))}
      </ul>
    </section>
  )
}
