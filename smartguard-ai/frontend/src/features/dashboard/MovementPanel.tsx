import { Link } from 'react-router-dom'
import { Notice, Panel } from '@/components/ui'
import { useCameras } from '@/lib/cameras'
import { describeCounts, groups, sumGroup, useDetection, usePassagesToday } from '@/lib/detection'
import { number } from '@/lib/format'
import { useCan } from '@/lib/session'

/** Quem está à vista agora e quanto movimento houve hoje. */
export function MovementPanel() {
  const can = useCan()
  const cameras = useCameras()
  const detection = useDetection()
  const today = usePassagesToday()
  const enabled = cameras.data?.filter((camera) => camera.enabled) ?? []
  if (!enabled.length || !detection.data) return null
  const { engine } = detection.data
  const now = enabled.map((camera) => ({ camera, counts: detection.of(camera.id)?.counts ?? {} }))
  const busy = now.filter(({ counts }) => sumGroup(counts, 'person') > 0).sort((a, b) => sumGroup(b.counts, 'person') - sumGroup(a.counts, 'person'))
  const total = today.data?.total
  const passed = (key: (typeof groups)[number]['key']) => (total ? number(sumGroup(total, key)) : 'sem dado')
  const failing = enabled.filter((camera) => ['error', 'late'].includes(detection.of(camera.id)?.state ?? ''))
  const cells = [
    ['Pessoas à vista agora', engine?.enabled ? number(now.reduce((sum, { counts }) => sum + sumGroup(counts, 'person'), 0)) : 'sem dado'],
    ['Passagens de pessoas hoje', passed('person')],
    ['Passagens de veículos hoje', passed('vehicle')],
  ]
  return (
    <Panel
      title="Movimento"
      actions={
        can('analytics.view') && (
          <Link to="/analise" className="font-medium text-lens underline underline-offset-4">
            Ver análise
          </Link>
        )
      }
    >
      <div className="grid gap-4">
        {engine === null && (
          <Notice tone="critical" title="O serviço de análise está parado">
            Pessoas e veículos não estão sendo reconhecidos. A gravação continua.
          </Notice>
        )}
        {engine?.problem && <Notice tone="critical" title={engine.problem} />}
        {engine && !engine.enabled && <Notice tone="attention" title="A análise de imagens está desligada" />}
        {engine?.enabled && !engine.problem && failing.length > 0 && (
          <Notice tone="attention" title={failing.length === 1 ? `A análise de ${failing[0]!.name} não está normal` : `A análise de ${failing.length} câmeras não está normal`}>
            {detection.of(failing[0]!.id)?.detail}
          </Notice>
        )}
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
          {cells.map(([label, value]) => (
            <div key={label}>
              <dt className="text-sm text-soft">{label}</dt>
              <dd className="text-2xl font-semibold">{value}</dd>
            </div>
          ))}
        </dl>
        {busy.length > 0 && (
          <ul className="divide-y divide-line border-t border-line">
            {busy.slice(0, 5).map(({ camera, counts }) => (
              <li key={camera.id} className="pt-2.5 pb-2.5 last:pb-0">
                <Link to={`/cameras/${camera.id}`} className="flex flex-wrap items-center justify-between gap-x-3">
                  <span className="font-medium">{camera.name}</span>
                  <span className="text-sm text-soft">{describeCounts(counts)}</span>
                </Link>
              </li>
            ))}
            {busy.length > 5 && <li className="pt-2.5 text-sm text-soft">E mais {busy.length - 5} câmeras com pessoas agora.</li>}
          </ul>
        )}
      </div>
    </Panel>
  )
}
