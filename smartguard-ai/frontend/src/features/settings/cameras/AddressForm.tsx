import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Checkbox, Notice, Panel, TextField, useToast } from '@/components/ui'
import { api } from '@/lib/api'
import type { Camera, StreamKind, StreamTest } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { emptySource, EnvironmentSelect, SourceFields, TestResult, type SourceValues } from './source-form'

/** Cadastro de uma câmera pelo endereço RTSP. */
export function AddressForm({ host }: { host?: string }) {
  const navigate = useNavigate()
  const toast = useToast()
  const errors = useFormErrors()
  const [name, setName] = useState('')
  const [environment, setEnvironment] = useState('')
  const [simulation, setSimulation] = useState(false)
  const [source, setSource] = useState<SourceValues>({ ...emptySource, main_url: host ? `rtsp://${host}:554/` : '' })

  const test = useMutation({
    mutationFn: () => api.post<Partial<Record<StreamKind, StreamTest>>>('/cameras/test', source),
    onError: errors.capture,
  })
  const save = useMutation({
    mutationFn: () =>
      api.post<Camera>('/cameras', { ...source, sub_url: source.sub_url || null, name, environment_id: environment || null, is_simulation: simulation }),
    onSuccess: (camera) => {
      toast('Câmera adicionada')
      void navigate(`/cameras/${camera.id}`)
    },
    onError: errors.capture,
  })
  const change = (value: SourceValues) => {
    setSource(value)
    test.reset()
  }
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate()
  }

  return (
    <Panel title="Endereço da câmera">
      <form onSubmit={submit} className="grid gap-4">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField label="Nome" value={name} onChange={(event) => setName(event.target.value)} required maxLength={120} placeholder="Portão da rua" error={errors.fields.name} />
          <EnvironmentSelect value={environment} onChange={setEnvironment} error={errors.fields.environment_id} />
        </div>
        <SourceFields value={source} onChange={change} errors={errors.fields} />
        <Checkbox
          label="É um vídeo de teste, e não uma câmera de verdade"
          hint="A imagem leva o selo Simulação em todo o sistema."
          checked={simulation}
          onChange={(event) => setSimulation(event.target.checked)}
        />
        {test.data && (
          <div className="grid gap-3 sm:grid-cols-2">
            {test.data.main && <TestResult title="Imagem principal" result={test.data.main} />}
            {test.data.sub && <TestResult title="Imagem secundária" result={test.data.sub} />}
          </div>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button
            busy={test.isPending}
            disabled={!source.main_url}
            onClick={() => {
              errors.clear()
              test.mutate()
            }}
          >
            Testar conexão
          </Button>
          <Button type="submit" variant="primary" busy={save.isPending}>
            Adicionar câmera
          </Button>
        </div>
      </form>
    </Panel>
  )
}
