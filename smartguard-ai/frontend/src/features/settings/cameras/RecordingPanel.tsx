import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { Button, LoadError, Loading, Notice, Panel, SelectField, Switch, TextField, useToast } from '@/components/ui'
import { RecordingLabel } from '@/features/recordings/RecordingLabel'
import { api } from '@/lib/api'
import { cx } from '@/lib/cx'
import { useRecordingStatus } from '@/lib/recordings'
import type { Camera, CameraRecording, RecordingMode, RecordingSettings, StreamKind } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { useSettings } from '@/lib/use-settings'

const modes: { value: RecordingMode; label: string; hint: string }[] = [
  { value: 'continuous', label: 'O tempo todo', hint: 'Guarda tudo até o fim do prazo.' },
  { value: 'events', label: 'Só eventos', hint: 'Guarda os vídeos dos eventos e dos momentos que você salvar. O resto sai depois de 10 minutos.' },
  { value: 'off', label: 'Desligada', hint: 'A câmera só aparece ao vivo.' },
]

type Draft = Omit<CameraRecording, 'retention_days' | 'pre_seconds' | 'post_seconds'> &
  Record<'retention_days' | 'pre_seconds' | 'post_seconds', string>

const toDraft = (value: CameraRecording): Draft => ({
  ...value,
  retention_days: value.retention_days?.toString() ?? '',
  pre_seconds: value.pre_seconds?.toString() ?? '',
  post_seconds: value.post_seconds?.toString() ?? '',
})
const optional = (text: string) => (text.trim() === '' ? null : Number(text))

function Form({ camera, saved, defaults }: { camera: Camera; saved: CameraRecording; defaults: RecordingSettings }) {
  const client = useQueryClient()
  const toast = useToast()
  const errors = useFormErrors()
  const [draft, setDraft] = useState(() => toDraft(saved))
  const change = (values: Partial<Draft>) => setDraft({ ...draft, ...values })
  const path = `/cameras/${camera.id}/options/recording`
  const save = useMutation({
    mutationFn: () =>
      api.put<CameraRecording>(path, {
        ...draft,
        retention_days: optional(draft.retention_days),
        pre_seconds: optional(draft.pre_seconds),
        post_seconds: optional(draft.post_seconds),
      }),
    onSuccess: (value) => {
      client.setQueryData(['camera-options', camera.id, 'recording'], value)
      setDraft(toDraft(value))
      toast('Gravação atualizada')
    },
    onError: errors.capture,
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate()
  }
  const numbers: { key: 'retention_days' | 'pre_seconds' | 'post_seconds'; label: string; min: number; max: number }[] = [
    ...(draft.mode === 'continuous' ? [{ key: 'retention_days' as const, label: 'Guardar por (dias)', min: 1, max: 3650 }] : []),
    { key: 'pre_seconds', label: 'Antes do evento (segundos)', min: 0, max: 300 },
    { key: 'post_seconds', label: 'Depois do evento (segundos)', min: 5, max: 600 },
  ]
  return (
    <form onSubmit={submit} className="grid gap-5">
      {errors.message && <Notice tone="critical" title={errors.message} />}
      <fieldset className="grid gap-2 sm:grid-cols-3">
        <legend className="mb-1.5 text-sm font-medium">Quando gravar</legend>
        {modes.map(({ value, label, hint }) => (
          <label
            key={value}
            className={cx(
              'flex cursor-pointer items-start gap-3 rounded-field border p-3',
              draft.mode === value ? 'border-lens bg-lens-wash' : 'border-line hover:border-faint',
            )}
          >
            <input
              type="radio"
              name="modo"
              checked={draft.mode === value}
              onChange={() => change({ mode: value })}
              className="mt-0.5 size-5 shrink-0 accent-lens"
            />
            <span>
              <span className="font-medium">{label}</span>
              <span className="block text-sm text-soft">{hint}</span>
            </span>
          </label>
        ))}
      </fieldset>
      {draft.mode !== 'off' && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {numbers.map(({ key, label, min, max }) => (
              <TextField
                key={key}
                label={label}
                type="number"
                inputMode="numeric"
                min={min}
                max={max}
                value={draft[key]}
                placeholder={`Padrão: ${defaults[key]}`}
                error={errors.fields[key]}
                onChange={(event) => change({ [key]: event.target.value })}
              />
            ))}
            {camera.has_sub && (
              <SelectField label="Imagem gravada" value={draft.stream} onChange={(event) => change({ stream: event.target.value as StreamKind })}>
                <option value="main">Principal, melhor qualidade</option>
                <option value="sub">Secundária, ocupa menos disco</option>
              </SelectField>
            )}
          </div>
          <p className="-mt-2 text-sm text-soft">Em branco, vale o padrão de Configurações, Armazenamento.</p>
          <Switch
            label="Gravar o som"
            hint="Gravar conversas exige mais cuidado com a privacidade. Avise quem circula no local."
            checked={draft.audio}
            onChange={(audio) => change({ audio })}
          />
        </>
      )}
      <div className="flex justify-end">
        <Button type="submit" variant="primary" busy={save.isPending}>
          Salvar gravação
        </Button>
      </div>
    </form>
  )
}

/** Ajustes de gravação de uma câmera. */
export function RecordingPanel({ camera }: { camera: Camera }) {
  const status = useRecordingStatus().of(camera.id)
  const defaults = useSettings<RecordingSettings>('recording').query
  const options = useQuery({
    queryKey: ['camera-options', camera.id, 'recording'],
    queryFn: () => api.get<CameraRecording>(`/cameras/${camera.id}/options/recording`),
  })
  const error = options.error ?? defaults.error
  return (
    <Panel
      title="Gravação"
      actions={
        <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
          {camera.enabled && status && <RecordingLabel status={status} reason />}
          <Link to={`/gravacoes?camera=${camera.id}`} className="font-medium text-lens underline underline-offset-4">
            Ver gravações
          </Link>
        </span>
      }
    >
      {error ? (
        <LoadError
          error={error}
          retry={() => {
            void options.refetch()
            void defaults.refetch()
          }}
        />
      ) : options.data && defaults.data ? (
        <Form key={camera.id} camera={camera} saved={options.data} defaults={defaults.data} />
      ) : (
        <Loading />
      )}
    </Panel>
  )
}
