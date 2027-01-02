import { Timer } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Empty, LoadError, Loading, Panel } from '@/components/ui'
import { groupOf, kindName, type Range } from '@/lib/detection'
import { dateTime, dayCount, length, number } from '@/lib/format'
import { stayLabel, useStays } from '@/lib/patterns'
import { useCan } from '@/lib/session'
import type { ObjectGroup, Passage } from '@/lib/types'
import { PassageDialog, PassagePhoto } from './Passages'

const secondsOf = (item: Passage) => (Date.parse(item.ended_at) - Date.parse(item.started_at)) / 1000

/** Por quanto tempo cada um fica à vista, e quem ficou mais. */
export function StaysPanel({ range, cameraId, group, names }: { range: Range; cameraId: string; group: ObjectGroup; names: Map<string, string> }) {
  const can = useCan()
  const stays = useStays(range, group, cameraId)
  const [open, setOpen] = useState<Passage | null>(null)
  const plural = groupOf(group).label.toLowerCase()
  const title = 'Permanência'
  if (!stays.data)
    return (
      <Panel title={title}>{stays.error ? <LoadError error={stays.error} retry={() => void stays.refetch()} /> : <Loading />}</Panel>
    )
  const { counts, steps, median, longest, kept_days } = stays.data
  const total = counts.reduce((sum, count) => sum + count, 0)
  const top = Math.max(1, ...counts)
  const short = range.to - range.from > (kept_days + 1) * 86_400_000
  const nameOf = (item: Passage) => names.get(item.camera_id) ?? 'Câmera excluída'
  return (
    <Panel
      title={title}
      description={
        <>
          {total > 0 && `Tempo que cada passagem de ${plural} ficou à vista. Metade não passou de ${length(median)}. `}
          {short && `Só as passagens dos últimos ${dayCount(kept_days)} ainda estão guardadas. `}
          {short && can('settings.manage') && (
            <Link to="/configuracoes/ia" className="text-lens underline underline-offset-4">
              Mudar o prazo
            </Link>
          )}
        </>
      }
    >
      {total === 0 ? (
        <Empty icon={Timer} title="Nenhuma passagem neste período">
          Quem ainda está em cena entra na conta quando sair.
        </Empty>
      ) : (
        <div className="grid items-start gap-x-8 gap-y-5 lg:grid-cols-2">
          <ul data-stays className="grid gap-2">
            {counts.map((count, index) => (
              <li key={index} className="grid grid-cols-[7.5rem_minmax(0,1fr)_auto] items-center gap-3">
                <span className="text-sm first-letter:uppercase">{stayLabel(steps, index)}</span>
                <span className="h-4">
                  {count > 0 && <span className="block h-full rounded-r-[4px] bg-[var(--series-1)]" style={{ width: `max(2px, ${(count / top) * 100}%)` }} />}
                </span>
                <span className="min-w-10 text-right font-semibold tabular-nums">{number(count)}</span>
              </li>
            ))}
          </ul>
          <section className="min-w-0">
            <h3 className="mb-1 font-semibold">Quem ficou mais tempo</h3>
            <ul data-longest className="divide-y divide-line">
              {longest.map((item) => (
                <li key={item.id} className="relative flex items-center gap-3 py-2 focus-within:bg-raised/50 hover:bg-raised/50">
                  <PassagePhoto item={item} className="h-14 w-11 shrink-0 rounded-field" />
                  <div className="min-w-0 flex-1">
                    <button type="button" onClick={() => setOpen(item)} className="text-left font-semibold after:absolute after:inset-0 after:rounded-field">
                      {length(secondsOf(item))}
                    </button>
                    <p className="truncate text-sm text-soft">
                      {kindName(item.kind)}, {nameOf(item)}, <time dateTime={item.started_at}>{dateTime(item.started_at)}</time>
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}
      <PassageDialog item={open} camera={open ? nameOf(open) : ''} onClose={() => setOpen(null)} />
    </Panel>
  )
}
