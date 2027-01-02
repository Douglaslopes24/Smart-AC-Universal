import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Meter } from '@/components/charts'
import { Button, LoadError, Loading, Notice, Panel, SelectField, Status, Switch, useToast } from '@/components/ui'
import { api } from '@/lib/api'
import { useDetection } from '@/lib/detection'
import { HAZARDS, hazards, watchfulness } from '@/lib/environment'
import { percent } from '@/lib/format'
import type { Camera, CameraEnvironment, HazardSearch, Watchfulness } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'

function Form({ camera, saved, search }: { camera: Camera; saved: CameraEnvironment; search: HazardSearch | null }) {
  const client = useQueryClient()
  const toast = useToast()
  const errors = useFormErrors()
  const [draft, setDraft] = useState(saved)
  const save = useMutation({
    mutationFn: () => api.put<CameraEnvironment>(`/cameras/${camera.id}/options/environment`, draft),
    onSuccess: (value) => {
      client.setQueryData(['camera-options', camera.id, 'environment'], value)
      setDraft(value)
      toast('Fogo, fumaça e água atualizados')
    },
    onError: errors.capture,
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate()
  }
  const searching = HAZARDS.some((key) => draft[key] !== 'off')
  return (
    <form onSubmit={submit} className="grid gap-5">
      {errors.message && <Notice tone="critical" title={errors.message} />}
      <div className="grid gap-x-5 gap-y-5 sm:grid-cols-3">
        {HAZARDS.map((key) => {
          const peak = search?.state === 'active' && saved[key] !== 'off' ? search.peaks[key] : undefined
          return (
            <div key={key} className="grid content-start gap-3">
              <SelectField
                label={hazards[key].label}
                hint={hazards[key].hint}
                value={draft[key]}
                error={errors.fields[key]}
                onChange={(event) => setDraft({ ...draft, [key]: event.target.value as Watchfulness })}
              >
                {Object.entries(watchfulness).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </SelectField>
              {peak !== undefined && (
                <div data-peak={key}>
                  <p className="mb-1.5 flex justify-between text-sm text-soft">
                    Semelhança agora <span className="font-medium text-ink tabular-nums">{percent(peak * 100)}</span>
                  </p>
                  {/* Um valor alto sozinho ainda não é motivo de alerta, e por isso a cor não muda. */}
                  <Meter value={peak * 100} warn={101} danger={101} label={`${hazards[key].label}, semelhança agora`} />
                </div>
              )}
            </div>
          )
        })}
      </div>
      {searching && (
        <>
          <p className="text-sm text-soft">
            Um alerta só sai quando a semelhança fica alta e continua por alguns segundos no mesmo lugar. Um fogão, uma lareira ou uma
            piscina podem ficar de fora com uma zona ignorada.
          </p>
          <Switch
            label="Avisar"
            hint="Mostra um aviso no painel na hora. Desligado, só fica no histórico."
            checked={draft.notify}
            onChange={(notify) => setDraft({ ...draft, notify })}
          />
        </>
      )}
      <div className="flex justify-end">
        <Button type="submit" variant="primary" busy={save.isPending}>
          Salvar
        </Button>
      </div>
    </form>
  )
}

const states: Record<HazardSearch['state'], { tone: 'ok' | 'neutral' | 'attention' | 'critical'; label: string }> = {
  active: { tone: 'ok', label: 'Procurando' },
  starting: { tone: 'neutral', label: 'Começando a procurar' },
  waiting: { tone: 'attention', label: 'Esperando a imagem' },
  error: { tone: 'critical', label: 'Sem procurar' },
}

/** Quais perigos do ambiente procurar em uma câmera. */
export function EnvironmentPanel({ camera }: { camera: Camera }) {
  const search = useDetection().of(camera.id)?.around ?? null
  const options = useQuery({
    queryKey: ['camera-options', camera.id, 'environment'],
    queryFn: () => api.get<CameraEnvironment>(`/cameras/${camera.id}/options/environment`),
  })
  return (
    <Panel
      title="Fogo, fumaça e água"
      description="Ajuda a perceber mais cedo. Não substitui detectores de fumaça e de incêndio certificados."
      actions={camera.enabled && search && <Status tone={states[search.state].tone}>{states[search.state].label}</Status>}
    >
      {search?.detail && <p className="mb-4 text-sm text-soft">{search.detail}</p>}
      {options.error ? (
        <LoadError error={options.error} retry={() => void options.refetch()} />
      ) : options.data ? (
        <Form key={camera.id} camera={camera} saved={options.data} search={search} />
      ) : (
        <Loading />
      )}
    </Panel>
  )
}
