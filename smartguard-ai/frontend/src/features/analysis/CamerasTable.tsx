import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { LoadError, Loading, Panel, SelectField } from '@/components/ui'
import { levels, LEVELS } from '@/lib/behavior'
import { groupOf, useCameraMovement, type Range } from '@/lib/detection'
import { duration, number } from '@/lib/format'
import { useCameraSummary } from '@/lib/patterns'
import { useCan } from '@/lib/session'
import type { Camera, CameraSummary, ObjectGroup } from '@/lib/types'
import { sum } from './movement'

interface Row {
  camera: Camera
  passages: number
  /** Maior quantidade ao mesmo tempo. */
  peak: number
  events: number
  summary: CameraSummary
}

const orders = [
  { value: 'passages', label: 'Mais passagens', by: (row: Row) => row.passages },
  { value: 'events', label: 'Mais acontecimentos', by: (row: Row) => row.events },
  { value: 'incidents', label: 'Mais incidentes', by: (row: Row) => row.summary.incidents },
  { value: 'offline', label: 'Mais tempo sem imagem', by: (row: Row) => row.summary.offline },
]

/** "2 críticos e 5 suspeitos": só os níveis que pedem atenção. */
function worst(counts: CameraSummary['levels']): string {
  return LEVELS.slice(2)
    .toReversed()
    .flatMap((level) => {
      const count = counts[level]
      return count ? [`${number(count)} ${levels[level].label.toLowerCase()}${count > 1 ? 's' : ''}`] : []
    })
    .join(' e ')
}

function Cell({ label, children, detail }: { label: string; children: ReactNode; detail?: string }) {
  return (
    // No celular cada câmera vira um cartão, e o nome da coluna vai junto do valor.
    <td role="cell" className="align-baseline md:px-3 md:py-2.5 md:text-right md:last:pr-0">
      <span aria-hidden className="block text-sm text-soft md:hidden">
        {label}
      </span>
      <span className="tabular-nums">{children}</span>
      {detail && <span className="block text-sm text-soft">{detail}</span>}
    </td>
  )
}

/** Uma câmera por linha: movimento, acontecimentos, incidentes e quanto tempo ela ficou fora do ar. */
export function CamerasTable({ range, cameras, group }: { range: Range; cameras: Camera[]; group: ObjectGroup }) {
  const can = useCan()
  const movement = useCameraMovement(range, true)
  const summary = useCameraSummary(range)
  const [order, setOrder] = useState(orders[0]!.value)
  const error = movement.error ?? summary.error
  const plural = groupOf(group).label.toLowerCase()
  const title = 'Por câmera'
  if (!movement.data || !summary.data)
    return (
      <Panel title={title}>
        {error ? <LoadError error={error} retry={() => void Promise.all([movement.refetch(), summary.refetch()])} /> : <Loading />}
      </Panel>
    )
  const { by } = orders.find(({ value }) => value === order)!
  const rows = cameras
    .flatMap((camera): Row[] => {
      const found = summary.data.find(({ camera_id }) => camera_id === camera.id)
      if (!found) return []
      const { passages, peak } = sum(movement.data.filter(({ camera_id }) => camera_id === camera.id), group)
      return [{ camera, passages, peak, summary: found, events: Object.values(found.levels).reduce((total, count) => total + count, 0) }]
    })
    .sort((a, b) => by(b) - by(a) || a.camera.name.localeCompare(b.camera.name, 'pt-BR'))
  const heads = [`Passagens de ${plural}`, 'Acontecimentos', 'Incidentes', 'Sem imagem']
  return (
    <Panel
      title={title}
      actions={
        rows.length > 1 && (
          <SelectField label="Ordenar por" value={order} onChange={(event) => setOrder(event.target.value)} className="w-full sm:w-60">
            {orders.map(({ value, label }) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </SelectField>
        )
      }
    >
      {/* Os papéis vão escritos: o navegador esquece que é uma tabela quando as linhas mudam de forma no celular. */}
      <table role="table" data-cameras-table className="w-full text-left max-md:block">
        <thead role="rowgroup" className="text-sm text-soft max-md:sr-only">
          <tr role="row" className="border-b border-line">
            <th role="columnheader" scope="col" className="py-2 pr-3 font-medium">
              Câmera
            </th>
            {heads.map((head) => (
              <th key={head} role="columnheader" scope="col" className="px-3 py-2 text-right font-medium last:pr-0">
                {head}
              </th>
            ))}
          </tr>
        </thead>
        <tbody role="rowgroup" className="divide-y divide-line max-md:block">
          {rows.map(({ camera, passages, peak, events, summary: { camera_id, incidents, offline, drops, levels: counts } }) => (
            <tr key={camera_id} role="row" data-camera-row={camera.name} className="max-md:grid max-md:grid-cols-2 max-md:gap-x-4 max-md:gap-y-2 max-md:py-3">
              <th role="rowheader" scope="row" className="min-w-0 pr-3 align-baseline font-semibold max-md:col-span-2 md:max-w-64 md:py-2.5">
                <Link to={`/cameras/${camera_id}`} className="block truncate hover:underline">
                  {camera.name}
                </Link>
              </th>
              <Cell label={heads[0]!} detail={peak > 1 ? `até ${number(peak)} ao mesmo tempo` : undefined}>
                {number(passages)}
              </Cell>
              <Cell label={heads[1]!} detail={worst(counts)}>
                {number(events)}
              </Cell>
              <Cell label={heads[2]!}>
                {incidents && can('incidents.view') ? (
                  <Link to={`/incidentes?camera=${camera_id}`} className="underline decoration-line underline-offset-4 hover:decoration-current">
                    {number(incidents)}
                  </Link>
                ) : (
                  number(incidents)
                )}
              </Cell>
              <Cell label={heads[3]!} detail={offline ? (drops ? `${number(drops)} ${drops === 1 ? 'queda' : 'quedas'}` : 'já estava fora do ar') : undefined}>
                {offline ? duration(offline) : 'nunca'}
              </Cell>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  )
}
