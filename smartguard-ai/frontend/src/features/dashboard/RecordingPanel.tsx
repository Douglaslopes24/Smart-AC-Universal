import { Link } from 'react-router-dom'
import { Notice, Panel } from '@/components/ui'
import { useCameras } from '@/lib/cameras'
import { bytes, dayCount } from '@/lib/format'
import { countRecording, useRecordingStatus, useStorage } from '@/lib/recordings'
import { useCan } from '@/lib/session'
import { RecordingLabel } from '../recordings/RecordingLabel'
import { storageMessages } from '../settings/storage-messages'

/** Resumo da gravação: quem está gravando e quanto tempo de imagem cabe no disco. */
export function RecordingPanel() {
  const cameras = useCameras()
  const statuses = useRecordingStatus()
  const storage = useStorage()
  const can = useCan()
  if (!cameras.data?.length || !statuses.data) return null
  const { wanted, recording, stopped } = countRecording(cameras.data, statuses.data)
  const disk = storage.data
  const pending = disk ? 'medindo' : 'sem dado'
  const cells = [
    ['Gravando', `${recording} de ${wanted}`],
    ['Ocupado pelas gravações', disk?.recordings != null ? bytes(disk.recordings + (disk.clips ?? 0)) : pending],
    ['Espaço para', disk?.fits_days != null ? dayCount(disk.fits_days) : pending],
  ]
  return (
    <Panel
      title="Gravação"
      actions={
        can('recordings.view') && (
          <Link to="/gravacoes" className="font-medium text-lens underline underline-offset-4">
            Ver gravações
          </Link>
        )
      }
    >
      {disk?.code && (
        <div className="mb-4">
          <Notice tone={disk.level === 'critical' ? 'critical' : 'attention'} title={storageMessages[disk.code].title}>
            {storageMessages[disk.code].text}
          </Notice>
        </div>
      )}
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
        {cells.map(([label, value]) => (
          <div key={label}>
            <dt className="text-sm text-soft">{label}</dt>
            <dd className="text-2xl font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
      {stopped.length > 0 && (
        <ul className="mt-4 divide-y divide-line border-t border-line">
          {stopped.map((camera) => (
            <li key={camera.id} className="flex flex-wrap items-center justify-between gap-x-3 py-2.5">
              <span className="font-medium">{camera.name}</span>
              <RecordingLabel status={statuses.of(camera.id)!} reason />
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}
