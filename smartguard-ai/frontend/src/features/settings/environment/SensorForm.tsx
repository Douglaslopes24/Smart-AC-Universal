import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Search } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { Button, Dialog, DialogActions, Empty, Loading, Notice, SelectField, Switch, TextField, useToast } from '@/components/ui'
import { api } from '@/lib/api'
import { levels, LEVELS } from '@/lib/behavior'
import { useCameras, useEnvironments } from '@/lib/cameras'
import { FOUND, reading, SENSOR_KINDS, sensorKinds, SENSORS, useFoundSensors, useHomeAssistant } from '@/lib/environment'
import type { FoundSensor, Level, Sensor, SensorDraft, SensorKind } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'

type Draft = Omit<SensorDraft, 'kind' | 'limit'> & { kind: SensorKind | ''; limit: string }

const fromFound = (item: FoundSensor): Draft => ({
  name: item.name.slice(0, 80), kind: item.kind ?? '', external_id: item.external_id, environment_id: null, camera_id: null,
  enabled: true, limit: item.numeric ? '60' : '', level: item.kind ? sensorKinds[item.kind].level : 'critical', notify: true,
})
const fromSaved = ({ id: _, source: __, live: ___, unit: ____, ...sensor }: Sensor): Draft => ({ ...sensor, limit: sensor.limit?.toString() ?? '' })

const said = ({ state, value, unit, numeric }: FoundSensor) =>
  numeric ? (value === null ? 'não responde' : reading(value, unit)) : ({ on: 'acionado', off: 'normal' }[state] ?? 'não responde')

/** O que o Home Assistant tem e pode ser um sensor de segurança. */
function Picker({ onPick }: { onPick: (item: FoundSensor) => void }) {
  const home = useHomeAssistant()
  const found = useFoundSensors(home.data?.status.state === 'online')
  const [text, setText] = useState('')
  if (home.isPending || (home.data?.status.state === 'online' && found.isPending)) return <Loading />
  if (home.data?.status.state !== 'online')
    return (
      <Notice
        tone="attention"
        title={home.data?.has_token ? 'Sem conexão com o Home Assistant' : 'Conecte o Home Assistant primeiro'}
        action={
          <Link to="/configuracoes/home-assistant" className="font-medium text-lens underline underline-offset-4">
            Abrir a conexão
          </Link>
        }
      >
        {home.data?.status.detail ?? 'Os sensores físicos da casa chegam por ele.'}
      </Notice>
    )
  const wanted = text.trim().toLowerCase()
  const items = (found.data ?? []).filter((item) => `${item.name} ${item.external_id}`.toLowerCase().includes(wanted))
  if (!found.data?.length)
    return (
      <Empty icon={Search} title="Nenhum sensor encontrado">
        O Home Assistant não tem nenhum sensor de fumaça, calor, gás, água ou temperatura.
      </Empty>
    )
  return (
    <div className="grid gap-3">
      {found.data.length > 6 && (
        <TextField label="Procurar" type="search" placeholder="Nome do sensor" value={text} onChange={(event) => setText(event.target.value)} />
      )}
      {items.length ? (
        <ul className="divide-y divide-line rounded-field border border-line">
          {items.map((item) => {
            const { icon: Icon, label } = item.kind ? sensorKinds[item.kind] : { icon: Search, label: 'Tipo não informado' }
            return (
              <li key={item.external_id}>
                <button
                  type="button"
                  disabled={item.sensor_id !== null}
                  onClick={() => onPick(item)}
                  className="flex w-full items-center gap-3 px-3 py-2.5 text-left enabled:hover:bg-raised disabled:opacity-55"
                >
                  <Icon aria-hidden className="size-5 shrink-0 text-soft" />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{item.name}</span>
                    <span className="block text-sm break-words text-soft">
                      {label}, {item.sensor_id ? 'já cadastrado' : said(item)}
                    </span>
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      ) : (
        <p className="text-sm text-soft">Nenhum sensor com esse nome.</p>
      )}
    </div>
  )
}

function Form({ sensor, start, onDone }: { sensor?: Sensor; start: Draft; onDone: () => void }) {
  const client = useQueryClient()
  const toast = useToast()
  const errors = useFormErrors()
  const cameras = useCameras()
  const environments = useEnvironments()
  const [draft, setDraft] = useState(start)
  const change = (values: Partial<Draft>) => setDraft((old) => ({ ...old, ...values }))
  const numeric = draft.external_id.startsWith('sensor.')
  const save = useMutation({
    mutationFn: () => {
      const body = { ...draft, limit: numeric && draft.limit.trim() !== '' ? Number(draft.limit) : null }
      return sensor ? api.put<Sensor>(`/sensors/${sensor.id}`, body) : api.post<Sensor>('/sensors', body)
    },
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: SENSORS })
      client.removeQueries({ queryKey: FOUND })
      toast(sensor ? 'Sensor atualizado' : 'Sensor cadastrado')
      onDone()
    },
    onError: errors.capture,
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate()
  }
  const camera = cameras.data?.find((item) => item.id === draft.camera_id)
  return (
    <form onSubmit={submit} className="grid gap-4">
      {(errors.message || errors.fields.external_id) && <Notice tone="critical" title={errors.message || errors.fields.external_id!} />}
      <TextField
        label="Nome"
        hint="Aparece nos avisos. Diga onde ele está."
        required
        maxLength={80}
        value={draft.name}
        error={errors.fields.name}
        onChange={(event) => change({ name: event.target.value })}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField
          label="O que ele detecta"
          required
          value={draft.kind}
          error={errors.fields.kind}
          onChange={(event) => {
            const kind = event.target.value as SensorKind
            change({ kind, level: sensorKinds[kind].level })
          }}
        >
          <option value="" disabled>
            Escolha
          </option>
          {SENSOR_KINDS.filter((key) => Boolean(sensorKinds[key].numeric) === numeric).map((key) => (
            <option key={key} value={key}>
              {sensorKinds[key].label}
            </option>
          ))}
        </SelectField>
        {numeric && (
          <TextField
            label={`Avisar acima de (${sensor?.unit ?? '°C'})`}
            hint="Detectores de incêndio por calor costumam usar perto de 60 °C."
            type="number"
            inputMode="decimal"
            step="any"
            required
            value={draft.limit}
            error={errors.fields.limit}
            onChange={(event) => change({ limit: event.target.value })}
          />
        )}
        <SelectField
          label="Ambiente"
          hint={camera?.environment_id ? 'O mesmo da câmera escolhida.' : 'Câmeras e sensores do mesmo ambiente se confirmam.'}
          disabled={Boolean(camera?.environment_id)}
          value={camera?.environment_id ?? draft.environment_id ?? ''}
          error={errors.fields.environment_id}
          onChange={(event) => change({ environment_id: event.target.value || null })}
        >
          <option value="">Sem ambiente</option>
          {environments.data?.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </SelectField>
        <SelectField
          label="Câmera que mostra o lugar"
          hint="O vídeo do alerta vem dela."
          value={draft.camera_id ?? ''}
          error={errors.fields.camera_id}
          onChange={(event) => {
            const chosen = cameras.data?.find((item) => item.id === event.target.value)
            change({ camera_id: chosen?.id ?? null, ...(chosen?.environment_id && { environment_id: chosen.environment_id }) })
          }}
        >
          <option value="">A primeira do mesmo ambiente</option>
          {cameras.data?.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </SelectField>
        <SelectField
          label="Nível de risco"
          hint={levels[draft.level].hint}
          value={draft.level}
          error={errors.fields.level}
          onChange={(event) => change({ level: event.target.value as Level })}
        >
          {LEVELS.map((level) => (
            <option key={level} value={level}>
              {levels[level].label}
            </option>
          ))}
        </SelectField>
      </div>
      <Switch
        label="Avisar"
        hint="Mostra um aviso no painel na hora. Desligado, só fica no histórico."
        checked={draft.notify}
        onChange={(notify) => change({ notify })}
      />
      {sensor && (
        <Switch label="Sensor ativo" hint="Desativado, ele fica guardado e não gera alertas." checked={draft.enabled} onChange={(enabled) => change({ enabled })} />
      )}
      <p className="text-sm break-words text-soft">No Home Assistant: {draft.external_id}</p>
      <DialogActions>
        <Button onClick={onDone}>Cancelar</Button>
        <Button type="submit" variant="primary" busy={save.isPending}>
          {sensor ? 'Salvar sensor' : 'Cadastrar sensor'}
        </Button>
      </DialogActions>
    </form>
  )
}

/** Cadastra um sensor, começando pela lista do Home Assistant, ou muda um que já existe. */
export function SensorDialog({ sensor, open, onClose }: { sensor?: Sensor; open: boolean; onClose: () => void }) {
  const [picked, setPicked] = useState<FoundSensor | null>(null)
  const close = () => {
    setPicked(null)
    onClose()
  }
  return (
    <Dialog
      open={open}
      onClose={close}
      wide
      title={sensor ? `Editar ${sensor.name}` : 'Adicionar sensor'}
      description={sensor ? undefined : picked ? 'Diga onde ele está e com que gravidade avisar.' : 'Escolha um dos sensores que o Home Assistant conhece.'}
    >
      {sensor ? (
        <Form key={sensor.id} sensor={sensor} start={fromSaved(sensor)} onDone={close} />
      ) : picked ? (
        <Form key={picked.external_id} start={fromFound(picked)} onDone={close} />
      ) : (
        <Picker onPick={setPicked} />
      )}
    </Dialog>
  )
}
