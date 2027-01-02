import { X } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { ColumnChart } from '@/components/charts'
import { Button, LoadError, Loading, Notice, Panel, SelectField } from '@/components/ui'
import { DayPicker } from '@/features/recordings/DayPicker'
import { useCameras } from '@/lib/cameras'
import { cx } from '@/lib/cx'
import { groupOf, groups, useCameraMovement, useDetection, useMovement, useMovementDays } from '@/lib/detection'
import { dayName, length, number } from '@/lib/format'
import { useCan } from '@/lib/session'
import type { CameraMovement, ObjectGroup } from '@/lib/types'
import { useNow } from '@/lib/use-now'
import { dayOf } from '@/lib/zoned'
import { busiest, dayColumns, hourColumns, rangeOf, sum, type Span } from './movement'
import { Passages } from './Passages'
import { ZoneTotals } from './ZoneTotals'

const HOUR = 3_600_000
const spans: { value: Span; label: string }[] = [
  { value: 'dia', label: 'Dia' },
  { value: '7', label: '7 dias' },
  { value: '30', label: '30 dias' },
]

/** Câmeras da mais movimentada para a menos. Tocar em uma mostra só ela. */
function Ranking({ rows, group, names, onChoose }: { rows: CameraMovement[]; group: ObjectGroup; names: Map<string, string>; onChoose: (id: string) => void }) {
  const list = [...names]
    .map(([id, name]) => ({ id, name, ...sum(rows.filter((row) => row.camera_id === id), group) }))
    .filter((item) => item.passages > 0)
    .sort((a, b) => b.passages - a.passages)
  const top = list[0]?.passages ?? 1
  if (list.length < 2) return null
  return (
    <Panel title="Por câmera">
      <ul className="-my-1.5">
        {list.map(({ id, name, passages, seconds }) => (
          <li key={id}>
            <button
              type="button"
              onClick={() => onChoose(id)}
              aria-label={`${name}: ${number(passages)} passagens. Mostrar só esta câmera`}
              className="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 rounded-field px-2 py-1.5 text-left hover:bg-raised sm:grid-cols-[minmax(0,13rem)_minmax(0,1fr)_auto]"
            >
              <span className="truncate">{name}</span>
              <span className="order-last col-span-2 h-3 sm:order-none sm:col-span-1">
                <span className="block h-full rounded-r-[4px] bg-[var(--series-1)]" style={{ width: `max(2px, ${(passages / top) * 100}%)` }} />
              </span>
              <span className="text-right tabular-nums">
                <span className="font-semibold">{number(passages)}</span>
                {group === 'person' && <span className="ml-2 inline-block text-sm text-soft sm:min-w-24">média {length(seconds / passages)}</span>}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {group === 'person' && <p className="mt-3 text-sm text-soft">A média é o tempo que cada pessoa ficou à vista.</p>}
    </Panel>
  )
}

export function AnalysisPage() {
  const can = useCan()
  const now = useNow(60_000)
  const cameras = useCameras()
  const engine = useDetection().data?.engine
  const [params, setParams] = useSearchParams()
  const today = dayOf(now)
  const asked = params.get('dia') ?? ''
  const day = /^\d{4}-\d{2}-\d{2}$/.test(asked) && asked <= today ? asked : today
  const span = spans.find((item) => item.value === params.get('periodo'))?.value ?? 'dia'
  const group = groups.find((item) => item.key === params.get('tipo'))?.key ?? 'person'
  const cameraId = cameras.data?.some((camera) => camera.id === params.get('camera')) ? params.get('camera')! : ''
  const hour = span === 'dia' ? params.get('hora') : null

  const change = (values: Record<string, string | null>) =>
    setParams(
      (old) => {
        for (const [key, value] of Object.entries(values)) value ? old.set(key, value) : old.delete(key)
        return old
      },
      { replace: true },
    )

  const range = rangeOf(span, span === 'dia' ? day : today)
  const movement = useMovement(range, span === 'dia' ? 'hour' : 'day', cameraId)
  const ranking = useCameraMovement(range, !cameraId)
  const days = useMovementDays(cameraId)
  if (cameras.isPending) return <Loading />
  if (!cameras.data) return <LoadError error={cameras.error} retry={() => void cameras.refetch()} />

  const rows = movement.data ?? []
  const total = sum(rows, group)
  const columns = span === 'dia' ? hourColumns(day, rows, group, now) : dayColumns(span, today, rows, group)
  const best = busiest(columns)
  const plural = groupOf(group).label.toLowerCase()
  const count = (value: number) => `${number(value)} ${value === 1 ? 'passagem' : 'passagens'}`
  const chosen = hour !== null ? columns.find((column) => column.key === hour) : undefined
  const list = chosen ? { from: Number(chosen.key), to: Number(chosen.key) + HOUR } : range
  const when = span === 'dia' ? (day === today ? 'hoje' : dayName(day)) : `nos últimos ${span} dias`
  const names = new Map(cameras.data.map((camera) => [camera.id, camera.name]))

  return (
    <>
      <p className="mb-4 text-soft">O que passou em frente às câmeras. Quem sai e volta é contado de novo.</p>
      {engine === null && (
        <div className="mb-4">
          <Notice tone="critical" title="O serviço de análise está parado">
            Nada novo é reconhecido até ele voltar. A gravação continua.
          </Notice>
        </div>
      )}
      {engine && !engine.enabled && (
        <div className="mb-4">
          <Notice
            tone="attention"
            title="A análise está desligada"
            action={can('settings.manage') && <Link to="/configuracoes/ia" className="font-medium text-lens underline underline-offset-4">Ver os ajustes</Link>}
          >
            O que já foi registrado continua aqui.
          </Notice>
        </div>
      )}

      <div className="mb-4 flex flex-wrap items-end gap-x-4 gap-y-3">
        <div role="group" aria-label="Período" className="flex rounded-field border border-line p-0.5">
          {spans.map(({ value, label }) => (
            <button
              key={value}
              type="button"
              aria-pressed={span === value}
              onClick={() => change({ periodo: value === 'dia' ? null : value, hora: null })}
              className={cx('min-h-10 rounded-[6px] px-3 text-sm font-medium', span === value ? 'bg-lens-wash text-ink' : 'text-soft hover:text-ink')}
            >
              {label}
            </button>
          ))}
        </div>
        {span === 'dia' && (
          <DayPicker
            day={day}
            days={[...new Set([...(days.data ?? []), today])].sort()}
            onChange={(next) => change({ dia: next === today ? null : next, hora: null })}
            note="Os dias destacados têm movimento registrado."
          />
        )}
        <SelectField label="Câmera" value={cameraId} onChange={(event) => change({ camera: event.target.value || null })} className="w-full sm:w-64">
          <option value="">Todas</option>
          {cameras.data.map((camera) => (
            <option key={camera.id} value={camera.id}>
              {camera.name}
            </option>
          ))}
        </SelectField>
      </div>

      <div role="group" aria-label="O que mostrar" className="mb-4 grid grid-cols-3 gap-2 lg:grid-cols-6">
        {groups.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            type="button"
            aria-pressed={group === key}
            onClick={() => change({ tipo: key === 'person' ? null : key })}
            className={cx(
              'min-w-0 rounded-card border p-3 text-left',
              group === key ? 'border-lens bg-lens-wash' : 'border-line bg-panel hover:border-faint',
            )}
          >
            <span className="flex items-center gap-1.5 text-sm text-soft">
              <Icon aria-hidden className="size-4 shrink-0" />
              <span className="truncate">{label}</span>
            </span>
            <span className="mt-0.5 block text-2xl font-semibold">{movement.data ? number(sum(rows, key).passages) : '…'}</span>
          </button>
        ))}
      </div>

      <div className="grid gap-4 xl:gap-5">
        <Panel
          title={`Passagens de ${plural} por ${span === 'dia' ? 'hora' : 'dia'}`}
          description={
            best
              ? `${count(total.passages)} ${when}. Mais movimento ${span === 'dia' ? `das ${best.name}` : `em ${best.name}`}, com ${number(best.value ?? 0)}.`
              : undefined
          }
        >
          {movement.error && !movement.data ? (
            <LoadError error={movement.error} retry={() => void movement.refetch()} />
          ) : !movement.data ? (
            <Loading />
          ) : (
            <>
              <ColumnChart
                columns={columns}
                format={number}
                label={`Passagens de ${plural} ${when}`}
                selected={span === 'dia' ? hour : undefined}
                every={span === '30' ? 5 : span === '7' ? 1 : 3}
                onSelect={(key) =>
                  span === 'dia' ? change({ hora: key === hour ? null : key }) : change({ periodo: null, dia: key === today ? null : key, hora: null })
                }
              />
              <details className="mt-3 text-sm">
                <summary className="w-fit text-soft hover:text-ink">Ver em tabela</summary>
                <table className="mt-2 w-full max-w-md text-left">
                  <thead className="text-soft">
                    <tr className="border-b border-line">
                      <th className="py-1.5 pr-4 font-medium">{span === 'dia' ? 'Hora' : 'Dia'}</th>
                      <th className="py-1.5 pr-4 text-right font-medium">Passagens</th>
                      <th className="py-1.5 font-medium">Ao mesmo tempo</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {columns
                      .filter((column) => column.value)
                      .map((column) => (
                        <tr key={column.key}>
                          <td className="py-1.5 pr-4">{column.name}</td>
                          <td className="py-1.5 pr-4 text-right tabular-nums">{number(column.value ?? 0)}</td>
                          <td className="py-1.5">{column.detail ?? 'uma de cada vez'}</td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </details>
            </>
          )}
        </Panel>
        {!cameraId && ranking.data && <Ranking rows={ranking.data} group={group} names={names} onChoose={(id) => change({ camera: id })} />}
        <ZoneTotals range={range} cameraId={cameraId} names={names} period={span !== 'dia' ? span : day === today ? '' : 'tudo'} />
        <Panel
          title={chosen ? `${groupOf(group).label} das ${chosen.name}` : `${groupOf(group).label} ${when}`}
          actions={
            chosen && (
              <Button small icon={X} onClick={() => change({ hora: null })}>
                Ver o dia todo
              </Button>
            )
          }
        >
          <Passages key={`${group}-${cameraId}-${list.from}`} cameraId={cameraId} group={group} from={list.from} to={list.to} />
        </Panel>
      </div>
    </>
  )
}
