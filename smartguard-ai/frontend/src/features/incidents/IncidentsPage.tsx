import { Siren } from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import { Button, Empty, LoadError, Loading, Notice, PageHeader, Panel, SelectField } from '@/components/ui'
import { levels, LEVELS, useBehaviorRules } from '@/lib/behavior'
import { useCameras } from '@/lib/cameras'
import { cx } from '@/lib/cx'
import { reviews, themes, THEMES, useIncidents } from '@/lib/incidents'
import type { Review } from '@/lib/types'
import { useNow } from '@/lib/use-now'
import { dayBounds, dayOf, shiftDay } from '@/lib/zoned'
import { IncidentRow } from './IncidentRow'

const spans = [
  { value: 'hoje', label: 'Hoje', days: 1 },
  { value: '', label: '7 dias', days: 7 },
  { value: '30', label: '30 dias', days: 30 },
  { value: 'tudo', label: 'Tudo', days: null },
]
const REVIEWS = Object.keys(reviews) as Review[]
/** No filtro de tipo, um assunto inteiro em vez de um tipo só. */
const WHOLE = 'tudo:'

/** Todos os incidentes, com filtros guardados no endereço. */
export function IncidentsPage() {
  const now = useNow(60_000)
  const cameras = useCameras()
  const rules = useBehaviorRules()
  const [params, setParams] = useSearchParams()
  const text = (key: string) => params.get(key) ?? ''
  const span = spans.find((item) => item.value === text('periodo')) ?? spans[1]!
  const [camera, level, kind, situation] = [text('camera'), text('nivel'), text('tipo'), text('situacao')]
  const change = (key: string, value: string) =>
    setParams(
      (old) => {
        value ? old.set(key, value) : old.delete(key)
        return old
      },
      { replace: true },
    )
  const list = useIncidents({
    camera_id: camera,
    level,
    theme: kind.startsWith(WHOLE) ? kind.slice(WHOLE.length) : undefined,
    rule: kind.startsWith(WHOLE) ? undefined : kind,
    review: situation === 'aberto' ? undefined : situation,
    open: situation === 'aberto' ? true : undefined,
    since: span.days ? new Date(dayBounds(shiftDay(dayOf(now), 1 - span.days))[0]).toISOString() : undefined,
  })
  const filtered = Boolean(camera || level || kind || situation)
  const half = 'w-[calc(50%-0.5rem)]'
  return (
    <>
      <PageHeader title="Incidentes" description="O que aconteceu no mesmo lugar e na mesma hora, junto, com uma nota de risco de 0 a 100." />
      <div className="mb-4 flex flex-wrap items-end gap-x-4 gap-y-3">
        <div role="group" aria-label="Período" className="flex rounded-field border border-line p-0.5">
          {spans.map(({ value, label }) => (
            <button
              key={label}
              type="button"
              aria-pressed={span.value === value}
              onClick={() => change('periodo', value)}
              className={cx('min-h-10 rounded-[6px] px-3 text-sm font-medium', span.value === value ? 'bg-lens-wash text-ink' : 'text-soft hover:text-ink')}
            >
              {label}
            </button>
          ))}
        </div>
        <SelectField label="Câmera" value={camera} onChange={(event) => change('camera', event.target.value)} className={`${half} sm:w-48`}>
          <option value="">Todas</option>
          {cameras.data?.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </SelectField>
        <SelectField label="Situação" value={situation} onChange={(event) => change('situacao', event.target.value)} className={`${half} sm:w-40`}>
          <option value="">Todas</option>
          <option value="aberto">Em andamento</option>
          {REVIEWS.map((item) => (
            <option key={item} value={item}>
              {reviews[item].label}
            </option>
          ))}
        </SelectField>
        <SelectField label="Nível" value={level} onChange={(event) => change('nivel', event.target.value)} className={`${half} sm:w-44`}>
          <option value="">Todos</option>
          {LEVELS.slice(1).map((item, index, all) => (
            <option key={item} value={item}>
              {index === all.length - 1 ? `Só ${levels[item].label.toLowerCase()}` : `${levels[item].label} ou mais`}
            </option>
          ))}
        </SelectField>
        <SelectField label="Tipo" value={kind} onChange={(event) => change('tipo', event.target.value)} className={`${half} sm:w-60`}>
          <option value="">Todos</option>
          {THEMES.map((theme) => (
            <optgroup key={theme} label={themes[theme].label}>
              <option value={WHOLE + theme}>{themes[theme].label}: tudo</option>
              {rules.data
                ?.filter((item) => item.theme === theme)
                .map((item) => (
                  <option key={item.key} value={item.key}>
                    {item.label}
                  </option>
                ))}
            </optgroup>
          ))}
        </SelectField>
      </div>
      <Panel spoken="Lista de incidentes">
        {list.isPending ? (
          <Loading />
        ) : list.error && !list.items.length ? (
          <LoadError error={list.error} retry={() => void list.refetch()} />
        ) : list.items.length === 0 ? (
          <Empty icon={Siren} title={filtered ? 'Nenhum incidente com esses filtros' : 'Nenhum incidente neste período'}>
            {filtered
              ? 'Troque os filtros para ver outros incidentes.'
              : 'Quando alguém entrar onde não devia, ou um sensor acionar, o incidente aparece aqui com foto, vídeo e a explicação da nota.'}
          </Empty>
        ) : (
          <>
            {list.error && (
              <Notice tone="attention" title="A lista pode estar desatualizada">
                {list.error.message}
              </Notice>
            )}
            <ul data-incidents className="-my-3 divide-y divide-line">
              {list.items.map((incident) => (
                <IncidentRow key={incident.id} incident={incident} />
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
    </>
  )
}
