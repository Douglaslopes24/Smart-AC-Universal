import { Link } from 'react-router-dom'
import { LoadError, Panel } from '@/components/ui'
import { KindIcon } from '@/features/zones/KindIcon'
import { length, number } from '@/lib/format'
import { useCan } from '@/lib/session'
import type { ZoneTotal } from '@/lib/types'
import { isLine, useZones, useZoneTotals, zoneKinds } from '@/lib/zones'

/** Em uma linha interessa o sentido. Nas outras, quanto tempo cada um ficou. */
function inWords(total: ZoneTotal | undefined, line: boolean): { count: string; detail?: string } {
  if (!total?.visits) return { count: line ? 'Nenhum cruzamento' : 'Nenhuma entrada' }
  const many = total.visits > 1
  if (line)
    return {
      count: `${number(total.visits)} ${many ? 'cruzamentos' : 'cruzamento'}`,
      detail: `A para B: ${number(total.ab)}. B para A: ${number(total.ba)}`,
    }
  return { count: `${number(total.visits)} ${many ? 'entradas' : 'entrada'}`, detail: `Média ${length(total.average)}, a maior ${length(total.longest)}` }
}

/** Movimento de cada zona no período, da mais visitada para a menos. */
export function ZoneTotals({ range, cameraId, names, period }: {
  range: { from: number; to: number }
  cameraId: string
  names: Map<string, string>
  /** Período da página de acontecimentos que inclui o desta. */
  period: string
}) {
  const can = useCan()
  const zones = useZones(cameraId || undefined)
  const totals = useZoneTotals(range, cameraId)
  const error = zones.error ?? totals.error
  if (error && !(zones.data && totals.data))
    return (
      <LoadError
        error={error}
        retry={() => {
          void zones.refetch()
          void totals.refetch()
        }}
      />
    )
  if (!zones.data || !totals.data) return null
  // Uma zona ignorada não conta ninguém. Uma zona sem movimento também informa, e só some se estiver desativada.
  const rows = zones.data
    .filter((zone) => zone.kind !== 'ignore')
    .map((zone) => ({ zone, total: totals.data.find(({ zone_id }) => zone_id === zone.id) }))
    .filter(({ zone, total }) => zone.enabled || total)
    .sort((a, b) => (b.total?.visits ?? 0) - (a.total?.visits ?? 0))
  if (!rows.length) return null
  return (
    <Panel title="Por zona" description="Conta cada entrada, de todos os tipos de objeto que a zona vigia.">
      <ul data-zone-totals className="-my-1 divide-y divide-line">
        {rows.map(({ zone, total }) => {
          const { count, detail } = inWords(total, isLine(zone.kind))
          const place = [zoneKinds[zone.kind].label, !cameraId && names.get(zone.camera_id)].filter(Boolean).join(', ')
          return (
            <li key={zone.id} className="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-3 gap-y-1 py-2.5 sm:grid-cols-[auto_minmax(0,1fr)_minmax(0,18rem)]">
              <KindIcon kind={zone.kind} />
              <div className="min-w-0">
                <p className="truncate font-semibold">
                  {can('incidents.view') ? (
                    <Link
                      to={`/analise/comportamento?camera=${zone.camera_id}&zona=${zone.id}${period && `&periodo=${period}`}`}
                      title="Ver os acontecimentos desta zona"
                      className="hover:underline"
                    >
                      {zone.name}
                    </Link>
                  ) : (
                    zone.name
                  )}
                </p>
                <p className="truncate text-sm text-soft">{place}</p>
              </div>
              <p className="col-start-2 sm:col-start-auto sm:text-right">
                <span className={detail ? 'font-semibold tabular-nums' : 'text-soft'}>{count}</span>
                {detail && <span className="block text-sm text-soft">{detail}</span>}
              </p>
            </li>
          )
        })}
      </ul>
    </Panel>
  )
}
