import { useSearchParams } from 'react-router-dom'
import { LoadError, Loading, SelectField } from '@/components/ui'
import { useCameras } from '@/lib/cameras'
import { cx } from '@/lib/cx'
import { groups } from '@/lib/detection'
import { useNow } from '@/lib/use-now'
import { dayOf } from '@/lib/zoned'
import { CamerasTable } from './CamerasTable'
import { RepeatsPanel } from './RepeatsPanel'
import { RhythmPanel } from './RhythmPanel'
import { patternSpans, spanRange } from './spans'
import { StaysPanel } from './StaysPanel'

/** O que se repete no local: horários de pico, tempo de permanência, idas e vindas, e um resumo por câmera. */
export function PatternsPage() {
  const today = dayOf(useNow(60_000))
  const cameras = useCameras()
  const [params, setParams] = useSearchParams()
  const span = patternSpans.find(({ value }) => value === params.get('periodo')) ?? patternSpans[1]!
  const group = groups.find(({ key }) => key === params.get('tipo'))?.key ?? 'person'
  const change = (key: string, value: string | null) =>
    setParams(
      (old) => {
        value ? old.set(key, value) : old.delete(key)
        return old
      },
      { replace: true },
    )
  if (cameras.isPending) return <Loading />
  if (!cameras.data) return <LoadError error={cameras.error} retry={() => void cameras.refetch()} />
  const cameraId = cameras.data.some(({ id }) => id === params.get('camera')) ? params.get('camera')! : ''
  const names = new Map(cameras.data.map(({ id, name }) => [id, name]))
  const range = spanRange(span, today)
  const which = `${span.value}-${cameraId}`
  return (
    <>
      <p className="mb-4 text-soft">O que costuma acontecer em frente às câmeras, e quem vai e volta.</p>
      <div className="mb-4 flex flex-wrap items-end gap-x-4 gap-y-3">
        <div role="group" aria-label="Período" className="flex rounded-field border border-line p-0.5">
          {patternSpans.map(({ value, label }) => (
            <button
              key={value}
              type="button"
              aria-pressed={span.value === value}
              onClick={() => change('periodo', value === '30' ? null : value)}
              className={cx('min-h-10 rounded-[6px] px-3 text-sm font-medium', span.value === value ? 'bg-lens-wash text-ink' : 'text-soft hover:text-ink')}
            >
              {label}
            </button>
          ))}
        </div>
        <SelectField label="Câmera" value={cameraId} onChange={(event) => change('camera', event.target.value || null)} className="w-full sm:w-64">
          <option value="">Todas</option>
          {cameras.data.map(({ id, name }) => (
            <option key={id} value={id}>
              {name}
            </option>
          ))}
        </SelectField>
        <SelectField label="O que contar" value={group} onChange={(event) => change('tipo', event.target.value === 'person' ? null : event.target.value)} className="w-full sm:w-48">
          {groups.map(({ key, label }) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </SelectField>
      </div>
      <div className="grid gap-4 xl:gap-5">
        <RhythmPanel key={`r-${which}`} weeks={span.weeks} cameraId={cameraId} group={group} />
        <StaysPanel range={range} cameraId={cameraId} group={group} names={names} />
        <RepeatsPanel key={`i-${which}`} span={span} range={range} today={today} cameraId={cameraId} names={names} />
        <CamerasTable range={range} cameras={cameraId ? cameras.data.filter(({ id }) => id === cameraId) : cameras.data} group={group} />
      </div>
    </>
  )
}
