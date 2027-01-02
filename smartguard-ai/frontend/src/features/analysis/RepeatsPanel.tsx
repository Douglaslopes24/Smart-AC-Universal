import { Repeat2, X } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ColumnChart } from '@/components/charts'
import { Button, Empty, LoadError, Loading, Panel } from '@/components/ui'
import { useBehaviorRules } from '@/lib/behavior'
import type { Range } from '@/lib/detection'
import { length, number } from '@/lib/format'
import { useRepeats } from '@/lib/patterns'
import { useCan } from '@/lib/session'
import type { RepeatPlace } from '@/lib/types'
import { columnDays, daysRange, daysText, timeColumns, type PatternSpan } from './spans'

const many: Record<string, string> = { repeated: 'passagens', approaches: 'aproximações' }
const times = (count: number) => `${number(count)} ${count === 1 ? 'vez' : 'vezes'}`
/** "até 7 passagens, uma a cada 2 min 30 s" */
const measures = ({ rule, most, interval }: RepeatPlace) =>
  [most && many[rule] && `até ${number(most)} ${many[rule]}`, interval && `uma a cada ${length(interval)}`].filter(Boolean).join(', ')

/** Quem passou várias vezes ou rodou por ali: em que dias e em que lugares. */
export function RepeatsPanel({ span, range, today, cameraId, names }: {
  span: PatternSpan
  range: Range
  today: string
  cameraId: string
  names: Map<string, string>
}) {
  const can = useCan()
  const rules = useBehaviorRules().data
  const [chosen, setChosen] = useState<string | null>(null)
  const days = chosen === null ? null : columnDays(span, chosen)
  const all = useRepeats(range, cameraId, true)
  const part = useRepeats(days ? daysRange(days.first, days.last) : range, cameraId, days !== null)
  const title = 'Idas e vindas'
  if (!all.data) return <Panel title={title}>{all.error ? <LoadError error={all.error} retry={() => void all.refetch()} /> : <Loading />}</Panel>
  const columns = timeColumns(span, today, all.data.times)
  const total = columns.reduce((sum, { value }) => sum + (value ?? 0), 0)
  const places = days ? part.data?.places : all.data.places
  const linkTo = ({ camera_id, zone_id, rule }: RepeatPlace) =>
    `/analise/comportamento?${new URLSearchParams({
      tipo: rule,
      ...(camera_id && { camera: camera_id }),
      ...(camera_id && zone_id && { zona: zone_id }),
      ...(days ? { de: days.first, ate: days.last } : span.value === '90' ? { periodo: 'tudo' } : { periodo: span.value }),
    })}`
  return (
    <Panel
      title={title}
      description={total > 0 ? `${times(total)} ${span.when}. Um morador que sai e volta também conta.` : undefined}
      actions={
        days && (
          <Button small icon={X} onClick={() => setChosen(null)}>
            Ver o período todo
          </Button>
        )
      }
    >
      {total === 0 ? (
        <Empty icon={Repeat2} title={`Nada se repetiu ${span.when}`}>
          Entram aqui as passagens repetidas, o vai e vem, as aproximações e a circulação por várias áreas ou câmeras.
        </Empty>
      ) : (
        <>
          <ColumnChart
            columns={columns}
            format={times}
            axis={number}
            label={`Idas e vindas ${span.when}`}
            selected={chosen}
            every={span.value === '7' ? 1 : span.value === '30' ? 5 : 3}
            height={160}
            onSelect={(key) => setChosen((old) => (old === key ? null : key))}
          />
          <h3 className="mt-4 mb-1 font-semibold">{days ? `Onde, ${days.first === days.last ? 'em' : 'de'} ${daysText(days.first, days.last)}` : 'Onde'}</h3>
          {!places ? (
            part.error ? <LoadError error={part.error} retry={() => void part.refetch()} /> : <Loading />
          ) : places.length === 0 ? (
            <p className="py-2 text-soft">Nada se repetiu nesses dias.</p>
          ) : (
            <ul data-repeats className="divide-y divide-line">
              {places.map((place) => {
                const label = rules?.find(({ key }) => key === place.rule)?.label ?? 'Idas e vindas'
                const camera = (place.camera_id && names.get(place.camera_id)) ?? place.camera_name
                const detail = measures(place)
                return (
                  <li key={`${place.camera_id}-${place.zone_id}-${place.rule}`} className="py-2.5">
                    <div className="flex items-baseline justify-between gap-4">
                      <p className="min-w-0 font-semibold">
                        {can('incidents.view') ? (
                          <Link to={linkTo(place)} title="Ver os acontecimentos" className="hover:underline">
                            {label}
                          </Link>
                        ) : (
                          label
                        )}
                      </p>
                      <p className="shrink-0 font-semibold tabular-nums">{times(place.events)}</p>
                    </div>
                    {/* No celular, as medidas descem para a linha seguinte em vez de espremer o nome do lugar. */}
                    <p className="flex flex-wrap justify-between gap-x-4 text-sm text-soft">
                      <span className="truncate">{[place.zone_name, camera].filter(Boolean).join(', ')}</span>
                      {detail && <span>{detail}</span>}
                    </p>
                  </li>
                )
              })}
            </ul>
          )}
        </>
      )}
    </Panel>
  )
}
