import { Cctv } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Empty, Panel, Status } from '@/components/ui'
import { countByState, useCameras } from '@/lib/cameras'
import { ago } from '@/lib/format'
import { useCan } from '@/lib/session'
import { useNow } from '@/lib/use-now'
import { AddCameraLink } from '../cameras/AddCameraLink'

export function CamerasPanel() {
  const { data } = useCameras()
  const can = useCan()
  const now = useNow()
  if (!data) return null
  if (!data.length)
    return can('cameras.manage') ? (
      <Panel>
        <Empty icon={Cctv} title="Nenhuma câmera cadastrada" action={<AddCameraLink />}>
          Cadastre a primeira para começar a acompanhar o local.
        </Empty>
      </Panel>
    ) : null
  const { total, online, offline } = countByState(data)
  const down = data.filter((camera) => camera.status.status === 'offline')
  return (
    <Panel
      title="Câmeras"
      actions={
        <Link to="/cameras" className="font-medium text-lens underline underline-offset-4">
          Ver ao vivo
        </Link>
      }
    >
      <dl className="grid grid-cols-3 gap-4">
        {[
          ['Ativas', total],
          ['No ar', online],
          ['Fora do ar', offline],
        ].map(([label, value]) => (
          <div key={label}>
            <dt className="text-sm text-soft">{label}</dt>
            <dd className="text-2xl font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
      {down.length > 0 && (
        <ul className="mt-4 divide-y divide-line border-t border-line">
          {down.map((camera) => (
            <li key={camera.id} className="py-2.5">
              <Link to={`/cameras/${camera.id}`} className="flex flex-wrap items-center justify-between gap-x-3">
                <span className="font-medium">{camera.name}</span>
                <Status tone="critical">Fora do ar {camera.status.since && ago(camera.status.since, now)}</Status>
              </Link>
              {camera.status.reason && <p className="text-sm text-soft">{camera.status.reason}</p>}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}
