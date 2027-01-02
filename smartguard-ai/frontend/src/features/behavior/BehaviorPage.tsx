import { TriangleAlert, X } from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import { Button, Empty, LoadError, Loading, Notice, Panel, SelectField } from '@/components/ui'
import { levels, LEVELS, useBehaviorRules, useEvents } from '@/lib/behavior'
import { useCameras } from '@/lib/cameras'
import { cx } from '@/lib/cx'
import { daysRange, daysText } from '@/features/analysis/spans'
import { useNow } from '@/lib/use-now'
import { useZones } from '@/lib/zones'
import { dayBounds, dayOf, shiftDay } from '@/lib/zoned'
import { EventDialog } from './EventDialog'
import { EventRow } from './EventRow'

const spans = [
  { value: '', label: 'Hoje', days: 1 },
  { value: '7', label: '7 dias', days: 7 },
  { value: '30', label: '30 dias', days: 30 },
  { value: 'tudo', label: 'Tudo', days: null },
]

const families = [
  { key: 'behavior', label: 'Comportamento' },
  { key: 'environment', label: 'Ambiente' },
] as const

/** Tudo o que o sistema percebeu, com filtros. O endereço guarda os filtros e o acontecimento aberto. */
export function BehaviorPage() {
  const now = useNow(60_000)
  const cameras = useCameras()
  const rules = useBehaviorRules()
  const [params, setParams] = useSearchParams()
  const text = (key: string) => params.get(key) ?? ''
  const span = spans.find((item) => item.value === text('periodo')) ?? spans[0]!
  const [camera, zone, level, rule, open] = [text('camera'), text('zona'), text('nivel'), text('tipo'), text('evento')]
  // Quem vem da página de padrões já chega com os dias escolhidos. Eles valem mais do que o período.
  const [first, last] = [text('de'), text('ate')]
  const days = [first, last].every((day) => /^\d{4}-\d{2}-\d{2}$/.test(day)) && first <= last ? daysRange(first, last) : undefined
  const zones = useZones(camera || undefined)
  const change = (values: Record<string, string>) =>
    setParams(
      (old) => {
        for (const [key, value] of Object.entries(values)) value ? old.set(key, value) : old.delete(key)
        return old
      },
      { replace: true },
    )
  const list = useEvents({
    camera_id: camera,
    zone_id: zone,
    level,
    rule,
    since: days
      ? new Date(days.from).toISOString()
      : span.days
        ? new Date(dayBounds(shiftDay(dayOf(now), 1 - span.days))[0]).toISOString()
        : undefined,
    until: days && new Date(days.to).toISOString(),
  })
  const filtered = Boolean(camera || zone || level || rule)
  return (
    <>
      <p className="mb-4 max-w-prose text-soft">
        O que o sistema percebeu nas câmeras, nas zonas e nos sensores. Um acontecimento diz o que foi visto, e não a intenção de alguém.
      </p>
      <div className="mb-4 flex flex-wrap items-end gap-x-4 gap-y-3">
        <div role="group" aria-label="Período" className="flex rounded-field border border-line p-0.5">
          {spans.map(({ value, label }) => (
            <button
              key={value}
              type="button"
              aria-pressed={!days && span.value === value}
              onClick={() => change({ periodo: value, de: '', ate: '' })}
              className={cx('min-h-10 rounded-[6px] px-3 text-sm font-medium', !days && span.value === value ? 'bg-lens-wash text-ink' : 'text-soft hover:text-ink')}
            >
              {label}
            </button>
          ))}
        </div>
        {days && (
          <Button icon={X} onClick={() => change({ de: '', ate: '' })} aria-label={`Tirar o filtro de ${daysText(first, last)}`}>
            {daysText(first, last)}
          </Button>
        )}
        <SelectField label="Câmera" value={camera} onChange={(event) => change({ camera: event.target.value, zona: '' })} className="w-full sm:w-52">
          <option value="">Todas</option>
          {cameras.data?.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </SelectField>
        {camera && Boolean(zones.data?.length) && (
          <SelectField label="Zona" value={zone} onChange={(event) => change({ zona: event.target.value })} className="w-full sm:w-52">
            <option value="">Todas</option>
            {zones.data?.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </SelectField>
        )}
        <SelectField label="Nível" value={level} onChange={(event) => change({ nivel: event.target.value })} className="w-[calc(50%-0.5rem)] sm:w-52">
          <option value="">Todos</option>
          {LEVELS.slice(1).map((item, index, all) => (
            <option key={item} value={item}>
              {index === all.length - 1 ? `Só ${levels[item].label.toLowerCase()}` : `${levels[item].label} ou mais`}
            </option>
          ))}
        </SelectField>
        <SelectField label="Tipo" value={rule} onChange={(event) => change({ tipo: event.target.value })} className="w-[calc(50%-0.5rem)] sm:w-64">
          <option value="">Todos</option>
          {families.map(({ key, label }) => (
            <optgroup key={key} label={label}>
              {rules.data
                ?.filter((item) => item.family === key)
                .map((item) => (
                  <option key={item.key} value={item.key}>
                    {item.label}
                  </option>
                ))}
            </optgroup>
          ))}
        </SelectField>
      </div>
      <Panel spoken="Lista de acontecimentos">
        {list.isPending ? (
          <Loading />
        ) : list.error && !list.items.length ? (
          <LoadError error={list.error} retry={() => void list.refetch()} />
        ) : list.items.length === 0 ? (
          <Empty
            icon={TriangleAlert}
            title={filtered ? 'Nada com esses filtros' : !days && span.days === 1 ? 'Nada aconteceu hoje' : 'Nada aconteceu neste período'}
          >
            {filtered
              ? 'Troque os filtros para ver outros acontecimentos.'
              : 'Zonas desenhadas sobre a imagem de uma câmera dizem ao sistema o que observar em cada lugar.'}
          </Empty>
        ) : (
          <>
            {list.error && (
              <Notice tone="attention" title="A lista pode estar desatualizada">
                {list.error.message}
              </Notice>
            )}
            <ul data-events className="-my-3 divide-y divide-line">
              {list.items.map((event) => (
                <EventRow key={event.id} event={event} onOpen={() => change({ evento: event.id })} />
              ))}
            </ul>
            {list.hasNextPage && (
              <div className="mt-5 flex justify-center">
                <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
                  Carregar mais
                </Button>
              </div>
            )}
          </>
        )}
      </Panel>
      <EventDialog id={open || null} known={list.items.find((item) => item.id === open)} onClose={() => change({ evento: '' })} />
    </>
  )
}
