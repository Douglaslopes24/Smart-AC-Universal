import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Button, Checkbox, Choices, LoadError, Loading, Notice, Panel, Switch, TextField, useToast } from '@/components/ui'
import { AnalysisLabel } from '@/features/cameras/analysis-look'
import { api } from '@/lib/api'
import { groups, useDetection } from '@/lib/detection'
import type { Camera, CameraDetection, ObjectGroup } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'

const sensitivities: { value: CameraDetection['sensitivity']; label: string; hint: string }[] = [
  { value: 'low', label: 'Baixa', hint: 'Menos enganos. Pode não notar quem está longe ou no escuro.' },
  { value: 'normal', label: 'Normal', hint: 'Serve para a maioria dos lugares.' },
  { value: 'high', label: 'Alta', hint: 'Nota mais cedo e mais longe, com mais enganos.' },
]
const details: { value: CameraDetection['detail']; label: string; hint: string }[] = [
  { value: 'light', label: 'Leve', hint: 'Menos da metade do processamento. Para portas e corredores, com pessoas perto.' },
  { value: 'normal', label: 'Normal', hint: 'Para entradas, garagens e quintais.' },
  { value: 'high', label: 'Detalhada', hint: 'Mais que o dobro do processamento. Para áreas grandes, com pessoas longe.' },
]

const engines: { value: CameraDetection['engine']; label: string; hint: string }[] = [
  { value: 'native', label: 'SmartGuard', hint: 'Acompanha cada pessoa várias vezes por segundo.' },
  { value: 'frigate', label: 'Frigate', hint: 'Avisa com menos frequência. Os caminhos e as caixas no vídeo ficam menos precisos.' },
]

type Draft = Omit<CameraDetection, 'fps'> & { fps: string }

function Form({ camera, saved, frigate }: { camera: Camera; saved: CameraDetection; frigate: boolean }) {
  const client = useQueryClient()
  const toast = useToast()
  const errors = useFormErrors()
  const [draft, setDraft] = useState<Draft>({ ...saved, fps: String(saved.fps) })
  const change = (values: Partial<Draft>) => setDraft({ ...draft, ...values })
  const save = useMutation({
    mutationFn: () => api.put<CameraDetection>(`/cameras/${camera.id}/options/detection`, { ...draft, fps: Number(draft.fps) }),
    onSuccess: (value) => {
      client.setQueryData(['camera-options', camera.id, 'detection'], value)
      setDraft({ ...value, fps: String(value.fps) })
      toast('Análise atualizada')
    },
    onError: errors.capture,
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    if (draft.objects.length) save.mutate()
  }
  const toggle = (key: ObjectGroup, on: boolean) =>
    change({ objects: groups.map((group) => group.key).filter((item) => (item === key ? on : draft.objects.includes(item))) })
  return (
    <form onSubmit={submit} className="grid gap-5">
      {errors.message && <Notice tone="critical" title={errors.message} />}
      <Switch
        label="Analisar esta câmera"
        hint="Reconhece quem e o que aparece, e acompanha o movimento."
        checked={draft.enabled}
        onChange={(enabled) => change({ enabled })}
      />
      {draft.enabled && (
        <>
          <fieldset>
            <legend className="mb-1 text-sm font-medium">O que procurar</legend>
            <div className="grid gap-x-4 sm:grid-cols-2 lg:grid-cols-3">
              {groups.map(({ key, label, hint }) => (
                <Checkbox
                  key={key}
                  label={label}
                  hint={hint}
                  checked={draft.objects.includes(key)}
                  onChange={(event) => toggle(key, event.target.checked)}
                />
              ))}
            </div>
            {draft.objects.length === 0 && (
              <p role="alert" className="mt-1 text-sm text-critical">
                Escolha pelo menos um item, ou desligue a análise desta câmera.
              </p>
            )}
          </fieldset>
          {(frigate || saved.engine === 'frigate') && (
            <Choices legend="Quem analisa" value={draft.engine} onChange={(engine) => change({ engine })} items={engines} />
          )}
          <Choices legend="Sensibilidade" value={draft.sensitivity} onChange={(sensitivity) => change({ sensitivity })} items={sensitivities} />
          <Choices legend="Detalhe da imagem analisada" value={draft.detail} onChange={(detail) => change({ detail })} items={details} />
          <TextField
            label="Imagens analisadas por segundo"
            hint="Com 5 dá para acompanhar pessoas. Mais do que isso só ajuda com movimentos muito rápidos."
            type="number"
            inputMode="numeric"
            required
            min={1}
            max={15}
            value={draft.fps}
            error={errors.fields.fps}
            onChange={(event) => change({ fps: event.target.value })}
            className="sm:max-w-sm"
          />
        </>
      )}
      <div className="flex justify-end">
        <Button type="submit" variant="primary" busy={save.isPending}>
          Salvar análise
        </Button>
      </div>
    </form>
  )
}

/** Ajustes de IA de uma câmera. */
export function DetectionPanel({ camera }: { camera: Camera }) {
  const detection = useDetection()
  const status = detection.of(camera.id)
  const options = useQuery({
    queryKey: ['camera-options', camera.id, 'detection'],
    queryFn: () => api.get<CameraDetection>(`/cameras/${camera.id}/options/detection`),
  })
  return (
    <Panel title="Inteligência artificial" actions={camera.enabled && status && <AnalysisLabel status={status} reason />}>
      {options.error ? (
        <LoadError error={options.error} retry={() => void options.refetch()} />
      ) : options.data ? (
        <Form key={camera.id} camera={camera} saved={options.data} frigate={Boolean(detection.data?.engine?.frigate)} />
      ) : (
        <Loading />
      )}
    </Panel>
  )
}
