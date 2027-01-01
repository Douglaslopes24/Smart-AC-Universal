import { Link } from 'react-router-dom'
import { LoadError, Loading, Panel } from '@/components/ui'
import { levels, LEVELS, useBehaviorToday, useEvents } from '@/lib/behavior'
import { number } from '@/lib/format'
import { LevelLabel } from '../behavior/event-look'
import { EventRows } from '../behavior/RecentEvents'

/** Quanto foi percebido hoje, por nível, e o que aconteceu por último. */
export function EventsPanel() {
  const today = useBehaviorToday()
  const latest = useEvents({ limit: 4, since: today.data?.since }, Boolean(today.data))
  return (
    <Panel
      title="Acontecimentos de hoje"
      actions={
        <Link to="/analise/comportamento" className="font-medium text-lens underline underline-offset-4">
          Ver todos
        </Link>
      }
    >
      {today.error && !today.data ? (
        <LoadError error={today.error} retry={() => void today.refetch()} />
      ) : !today.data ? (
        <Loading />
      ) : (
        <div className="grid gap-5">
          <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            {LEVELS.toReversed().map((level) => (
              <div key={level}>
                <dt className="text-soft">
                  <LevelLabel level={level} />
                </dt>
                <dd>
                  <Link
                    to={`/analise/comportamento${level === 'info' ? '' : `?nivel=${level}`}`}
                    aria-label={`${levels[level].label}: ${number(today.data.levels[level])} hoje`}
                    className="text-2xl font-semibold hover:underline"
                  >
                    {number(today.data.levels[level])}
                  </Link>
                </dd>
              </div>
            ))}
          </dl>
          {latest.items.length > 0 ? (
            <div className="border-t border-line pt-3">
              <EventRows items={latest.items} />
            </div>
          ) : (
            latest.isSuccess && <p className="text-[0.95rem] text-soft">Nada foi percebido desde a meia-noite.</p>
          )}
        </div>
      )}
    </Panel>
  )
}
