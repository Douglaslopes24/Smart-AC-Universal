import { Cctv } from 'lucide-react'
import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Button, Empty, LoadError, Loading, Notice, SelectField, TextField } from '@/components/ui'
import { useEventMarks } from '@/lib/behavior'
import { useCameras } from '@/lib/cameras'
import { useMarks } from '@/lib/detection'
import { useRecordedDays, useRecordingStatus, useTimeline } from '@/lib/recordings'
import { useCan } from '@/lib/session'
import type { Camera } from '@/lib/types'
import { useNow } from '@/lib/use-now'
import { clockField, dayOf, instantAt, parseClock, secondsOfDay } from '@/lib/zoned'
import { DayList } from './DayList'
import { DayPicker } from './DayPicker'
import { KeepPanel } from './KeepPanel'
import { Stage } from './Stage'
import { Timeline, type Selection } from './Timeline'
import { useReplay } from './use-replay'

/** Vai direto a um horário do dia escolhido. */
function ClockSearch({ at, onSearch }: { at: number | null; onSearch: (seconds: number) => void }) {
  const [text, setText] = useState('')
  const submit = (event: FormEvent) => {
    event.preventDefault()
    const seconds = parseClock(text)
    if (seconds !== null) onSearch(seconds)
  }
  return (
    <form onSubmit={submit} className="flex items-end gap-2">
      <TextField
        label="Ir para o horário"
        type="time"
        step={1}
        value={text}
        required
        placeholder={at === null ? undefined : clockField(at)}
        onChange={(event) => setText(event.target.value)}
        className="w-40"
      />
      <Button type="submit">Ir</Button>
    </form>
  )
}

function Player({ cameras, camera, start, onPlace }: {
  cameras: Camera[]
  camera: Camera
  start: number | null
  onPlace: (camera: string, at: number | null) => void
}) {
  const now = useNow(10_000)
  const can = useCan()
  const replay = useReplay(camera.id, start)
  const { at, jumps, seek } = replay
  const [day, setDay] = useState(() => dayOf(start ?? Date.now()))
  const [selection, setSelection] = useState<Selection | null>(null)
  const days = useRecordedDays(camera.id)
  const timeline = useTimeline(camera.id, day)
  const marks = useMarks(camera.id, day)
  const events = useEventMarks(camera.id, day, can('incidents.view'))
  const status = useRecordingStatus().of(camera.id)
  const spans = timeline.data?.spans
  const today = dayOf(now)
  const known = useMemo(() => [...new Set([...(days.data ?? []), ...(spans?.length ? [day] : [])])].sort(), [days.data, spans, day])

  // Ao passar da meia-noite tocando, a linha do tempo muda de dia junto.
  const current = at === null ? null : dayOf(at)
  useEffect(() => {
    if (current) setDay(current)
  }, [current])
  // O endereço guarda a câmera e o último salto: recarregar ou compartilhar abre no mesmo lugar.
  useEffect(() => {
    if (jumps) onPlace(camera.id, at)
    // Só a cada salto.
  }, [jumps])

  const go = (instant: number) => seek(instant, true)
  const openDay = (next: string) => {
    setSelection(null)
    // Mesma hora em outro dia: é assim que se compara a rotina de um local.
    if (at === null) setDay(next)
    else go(instantAt(next, secondsOfDay(at)))
  }
  const latest = async () => {
    const list = spans?.length && day === today ? spans : null
    const end = list ? Date.parse(list.at(-1)!.ended_at) : days.data?.length ? instantAt(days.data.at(-1)!, 86_399) : null
    if (list && end) go(Math.max(Date.parse(list.at(-1)!.started_at), end - 60_000))
    else if (days.data?.length) setDay(days.data.at(-1)!)
  }
  const next = at === null ? null : (spans?.map((span) => Date.parse(span.started_at)).find((time) => time > at) ?? null)
  const hasAny = Boolean(days.data?.length || spans?.length)

  return (
    // Em tela larga a coluna da direita tem câmera, dia, horário e lista. No celular o vídeo vem logo depois da câmera.
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_21rem] xl:grid-rows-[auto_auto_1fr_auto] xl:gap-x-5">
      <div className="flex flex-wrap items-end gap-x-4 gap-y-3 xl:col-start-2 xl:row-start-1">
        <SelectField label="Câmera" value={camera.id} onChange={(event) => onPlace(event.target.value, at)} className="w-full sm:w-64 xl:w-full">
          {cameras.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </SelectField>
        <DayPicker day={day} days={known} onChange={openDay} />
      </div>
      <div className="min-w-0 xl:col-start-1 xl:row-span-3 xl:row-start-1">
        <Stage camera={camera} replay={replay} next={next} onLatest={hasAny ? () => void latest() : undefined}>
          <Timeline
            day={day}
            data={timeline.data}
            marks={marks.data}
            events={events.data}
            at={at}
            jumps={jumps}
            now={now}
            selection={selection}
            onSeek={go}
          />
        </Stage>
        {timeline.error && <LoadError error={timeline.error} retry={() => void timeline.refetch()} />}
      </div>
      <div className="grid gap-3 xl:col-start-2 xl:row-start-2">
        <ClockSearch at={at} onSearch={(seconds) => go(instantAt(day, seconds))} />
        {status?.state === 'off' && (
          <Notice tone="attention" title="A gravação desta câmera está desligada">
            O que já foi gravado continua disponível até o fim do prazo.
          </Notice>
        )}
      </div>
      <KeepPanel
        key={`${camera.id}-${day}`}
        cameraId={camera.id}
        day={day}
        instant={replay.instant}
        onSelection={setSelection}
        className="xl:col-start-1 xl:row-start-4"
      />
      <DayList data={timeline.data} events={events.data} onSeek={go} className="self-start xl:col-start-2 xl:row-span-2 xl:row-start-3" />
    </div>
  )
}

export function ReplayPage() {
  const [params, setParams] = useSearchParams()
  const cameras = useCameras()
  // O instante do endereço só vale na abertura. Depois quem manda é o tocador.
  const [start] = useState(() => {
    const at = Date.parse(params.get('em') ?? '')
    return Number.isNaN(at) ? null : at
  })
  if (cameras.isPending) return <Loading />
  if (!cameras.data) return <LoadError error={cameras.error} retry={() => void cameras.refetch()} />
  const camera = cameras.data.find((item) => item.id === params.get('camera')) ?? cameras.data[0]
  if (!camera)
    return (
      <div className="rounded-card border border-line bg-panel">
        <Empty icon={Cctv} title="Nenhuma câmera cadastrada">
          As gravações aparecem aqui depois que a primeira câmera for cadastrada.
        </Empty>
      </div>
    )
  const place = (id: string, at: number | null) =>
    setParams({ camera: id, ...(at !== null && { em: new Date(at).toISOString() }) }, { replace: true })
  return <Player cameras={cameras.data} camera={camera} start={start} onPlace={place} />
}
