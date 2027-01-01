import { useMutation, useQueryClient } from '@tanstack/react-query'
import { AlarmSmoke, Pencil, Plus, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { DurationField } from '@/components/time-fields'
import { Button, Empty, IconButton, LoadError, Loading, Notice, Panel, Status, Switch, useConfirm, useToast } from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import { useCameraNames, useEnvironments } from '@/lib/cameras'
import { useDetection } from '@/lib/detection'
import { FOUND, sensorKinds, SENSORS, sensorStatus, useSensors } from '@/lib/environment'
import { ago } from '@/lib/format'
import type { AnalysisEngine, EnvironmentSettings, Sensor } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { useNow } from '@/lib/use-now'
import { useSettings } from '@/lib/use-settings'
import { SensorDialog } from './SensorForm'

function General({ saved, save, model }: {
  saved: EnvironmentSettings
  save: ReturnType<typeof useSettings<EnvironmentSettings>>['save']
  model: AnalysisEngine['environment'] | undefined
}) {
  const toast = useToast()
  const errors = useFormErrors()
  const [draft, setDraft] = useState(saved)
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate(draft, { onSuccess: () => toast('Configurações salvas'), onError: errors.capture })
  }
  return (
    <Panel
      title="Pelas câmeras"
      description="O que procurar em cada câmera se escolhe nos ajustes dela."
      actions={
        <Link to="/configuracoes/cameras" className="font-medium text-lens underline underline-offset-4">
          Abrir as câmeras
        </Link>
      }
    >
      <form onSubmit={submit} className="grid gap-5">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        {saved.enabled && model?.problem && <Notice tone="critical" title={model.problem} />}
        <Switch
          label="Procurar fogo, fumaça e água nas imagens"
          hint="Desligado, só os sensores físicos geram alertas do ambiente."
          checked={draft.enabled}
          onChange={(enabled) => setDraft({ ...draft, enabled })}
        />
        <DurationField
          label="Juntar câmera e sensor em até"
          hint="Se um sensor e a câmera do mesmo lugar percebem o perigo dentro deste tempo, o que a câmera viu fica confirmado."
          required
          min={60}
          max={7200}
          value={draft.confirm_minutes * 60}
          error={errors.fields.confirm_minutes}
          onChange={(seconds) => setDraft({ ...draft, confirm_minutes: Math.round((seconds ?? 0) / 60) })}
        />
        {model?.title && (
          <p className="text-sm text-soft">
            Modelo em uso: {model.title}. Licença {model.license}.
          </p>
        )}
        <div>
          <Button type="submit" variant="primary" busy={save.isPending}>
            Salvar
          </Button>
        </div>
      </form>
    </Panel>
  )
}

function Row({ sensor, onEdit }: { sensor: Sensor; onEdit: () => void }) {
  const client = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const now = useNow()
  const places = useEnvironments()
  const cameras = useCameraNames()
  const { icon: Icon, label } = sensorKinds[sensor.kind]
  const { tone, text } = sensorStatus(sensor)
  const remove = useMutation({
    mutationFn: () => api.delete(`/sensors/${sensor.id}`),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: SENSORS })
      client.removeQueries({ queryKey: FOUND })
      toast('Sensor excluído')
    },
    onError: (error) => toast(errorMessage(error), 'critical'),
  })
  const ask = async () => {
    const yes = await confirm({
      title: `Excluir ${sensor.name}?`,
      body: 'Ele deixa de gerar alertas aqui. No Home Assistant nada muda, e os acontecimentos já registrados continuam no histórico.',
      confirm: 'Excluir sensor',
      danger: true,
    })
    if (yes) remove.mutate()
  }
  const place = places.data?.find((item) => item.id === sensor.environment_id)?.name
  const camera = sensor.camera_id ? cameras.get(sensor.camera_id) : undefined
  return (
    <li data-sensor={sensor.name} className="flex items-start gap-3 py-3">
      <Icon aria-hidden className="mt-0.5 size-5 shrink-0 text-soft" />
      <div className="min-w-0 flex-1">
        <h3 className="leading-snug font-semibold break-words">{sensor.name}</h3>
        <p className="text-sm text-soft">{[label, place, camera && `vídeo de ${camera}`].filter(Boolean).join(', ')}</p>
        <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-sm">
          <Status tone={tone}>{text}</Status>
          {sensor.enabled && sensor.live.changed_at && <span className="text-soft">{ago(sensor.live.changed_at, now)}</span>}
        </p>
      </div>
      <IconButton label={`Editar ${sensor.name}`} icon={Pencil} onClick={onEdit} />
      <IconButton label={`Excluir ${sensor.name}`} icon={Trash2} onClick={() => void ask()} />
    </li>
  )
}

function Sensors() {
  const sensors = useSensors()
  const [editing, setEditing] = useState<Sensor | 'new' | null>(null)
  const list = sensors.data ?? []
  const add = (
    <Button variant={list.length ? 'secondary' : 'primary'} icon={Plus} onClick={() => setEditing('new')}>
      Adicionar sensor
    </Button>
  )
  return (
    <Panel
      title="Sensores físicos"
      description="Detectores de fumaça, calor, gás, água e temperatura ligados ao seu Home Assistant."
      actions={list.length > 0 && add}
    >
      {sensors.error && !sensors.data ? (
        <LoadError error={sensors.error} retry={() => void sensors.refetch()} />
      ) : sensors.isPending ? (
        <Loading />
      ) : list.length === 0 ? (
        <Empty icon={AlarmSmoke} title="Nenhum sensor cadastrado" action={add}>
          Um sensor confirma o que a câmera vê, e avisa mesmo onde não há câmera.
        </Empty>
      ) : (
        <ul className="-my-3 divide-y divide-line">
          {list.map((sensor) => (
            <Row key={sensor.id} sensor={sensor} onEdit={() => setEditing(sensor)} />
          ))}
        </ul>
      )}
      <SensorDialog open={editing !== null} sensor={editing === 'new' ? undefined : (editing ?? undefined)} onClose={() => setEditing(null)} />
    </Panel>
  )
}

/** Fogo, fumaça e água: o que as câmeras procuram e os sensores que confirmam. */
export function EnvironmentSection() {
  const { query, save } = useSettings<EnvironmentSettings>('environment')
  const engine = useDetection().data?.engine
  if (query.error) return <LoadError error={query.error} retry={() => void query.refetch()} />
  if (!query.data) return <Loading />
  return (
    <div className="grid gap-4">
      <Notice tone="info" title="Mantenha os detectores certificados">
        O SmartGuard ajuda a perceber mais cedo e mostra o que está acontecendo. Ele não substitui detectores de fumaça, de gás e de
        incêndio, nem o aviso aos bombeiros.
      </Notice>
      <Sensors />
      <General saved={query.data} save={save} model={engine?.environment} />
    </div>
  )
}
