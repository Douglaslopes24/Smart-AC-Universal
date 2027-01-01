import { Link } from 'react-router-dom'
import { Panel, Status } from '@/components/ui'
import { sensorKinds, sensorStatus, useSensors } from '@/lib/environment'
import { ago } from '@/lib/format'
import { useCan } from '@/lib/session'
import type { SensorState } from '@/lib/types'
import { useNow } from '@/lib/use-now'

/** Os sensores físicos da casa. Aparece quando há algum cadastrado, com os que precisam de atenção à vista. */
export function SensorsPanel() {
  const can = useCan()
  const now = useNow()
  const sensors = useSensors().data?.filter((sensor) => sensor.enabled) ?? []
  if (!sensors.length) return null
  const count = (...states: SensorState[]) => sensors.filter((sensor) => states.includes(sensor.live.state)).length
  const first = (state: SensorState) => (state === 'on' ? 0 : 1)
  const troubled = sensors.filter((sensor) => sensor.live.state !== 'off').toSorted((a, b) => first(a.live.state) - first(b.live.state))
  const cells: [string, number][] = [
    ['Normais', count('off')],
    ['Acionados', count('on')],
    ['Sem resposta', count('silent', 'missing', 'unknown')],
  ]
  return (
    <Panel
      title="Sensores"
      actions={
        can('settings.manage') && (
          <Link to="/configuracoes/ambiente" className="font-medium text-lens underline underline-offset-4">
            Ver todos
          </Link>
        )
      }
    >
      <dl className="grid grid-cols-3 gap-4">
        {cells.map(([label, value]) => (
          <div key={label}>
            <dt className="text-sm text-soft">{label}</dt>
            <dd className="text-2xl font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
      {troubled.length > 0 && (
        <ul className="mt-4 divide-y divide-line border-t border-line">
          {troubled.slice(0, 6).map((sensor) => {
            const { tone, text } = sensorStatus(sensor)
            const { icon: Icon } = sensorKinds[sensor.kind]
            return (
              <li key={sensor.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 py-2.5 last:pb-0">
                <span className="flex min-w-0 items-center gap-2 font-medium">
                  <Icon aria-hidden className="size-4 shrink-0 text-soft" />
                  <span className="min-w-0 break-words">{sensor.name}</span>
                </span>
                <span className="flex flex-wrap items-center gap-x-2 text-sm">
                  <Status tone={tone}>{text}</Status>
                  {sensor.live.changed_at && <span className="text-soft">{ago(sensor.live.changed_at, now)}</span>}
                </span>
              </li>
            )
          })}
          {troubled.length > 6 && <li className="pt-2.5 text-sm text-soft">E mais {troubled.length - 6}.</li>}
        </ul>
      )}
    </Panel>
  )
}
