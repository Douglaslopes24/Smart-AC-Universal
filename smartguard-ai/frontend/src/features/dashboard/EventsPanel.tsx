import { Link } from 'react-router-dom'
import { LoadError, Loading, Panel } from '@/components/ui'
import { levels, LEVELS, useBehaviorToday } from '@/lib/behavior'
import { number } from '@/lib/format'
import { LevelLabel } from '../behavior/event-look'

/** Quanto foi percebido hoje, por nível. Os detalhes estão nos incidentes, logo acima. */
export function EventsPanel() {
  const { data: today, error, refetch } = useBehaviorToday()
  return (
    <Panel
      title="Acontecimentos de hoje"
      actions={
        <Link to="/analise/comportamento" className="font-medium text-lens underline underline-offset-4">
          Ver todos
        </Link>
      }
    >
      {error && !today ? (
        <LoadError error={error} retry={() => void refetch()} />
      ) : !today ? (
        <Loading />
      ) : (
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          {LEVELS.toReversed().map((level) => (
            <div key={level}>
              <dt className="text-soft">
                <LevelLabel level={level} />
              </dt>
              <dd>
                <Link
                  to={`/analise/comportamento${level === 'info' ? '' : `?nivel=${level}`}`}
                  aria-label={`${levels[level].label}: ${number(today.levels[level])} hoje`}
                  className="text-2xl font-semibold hover:underline"
                >
                  {number(today.levels[level])}
                </Link>
              </dd>
            </div>
          ))}
        </dl>
      )}
    </Panel>
  )
}
