import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Button, LoadError, Loading, Notice, Panel, TextField, useToast } from '@/components/ui'
import { api } from '@/lib/api'
import type { Camera } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'

interface CameraRisk {
  points: number
}

function Form({ camera, saved }: { camera: Camera; saved: CameraRisk }) {
  const client = useQueryClient()
  const toast = useToast()
  const errors = useFormErrors()
  const [points, setPoints] = useState(String(saved.points))
  const save = useMutation({
    mutationFn: () => api.put<CameraRisk>(`/cameras/${camera.id}/options/risk`, { points: Number(points) }),
    onSuccess: (value) => {
      client.setQueryData(['camera-options', camera.id, 'risk'], value)
      setPoints(String(value.points))
      toast('Nota de risco atualizada')
    },
    onError: errors.capture,
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate()
  }
  return (
    <form onSubmit={submit} className="grid gap-4">
      {errors.message && <Notice tone="critical" title={errors.message} />}
      <TextField
        label="Pontos a mais ou a menos"
        hint="De −50 a 50, somados uma vez a cada incidente desta câmera. Zero não muda nada."
        type="number"
        required
        min={-50}
        max={50}
        step={1}
        value={points}
        error={errors.fields.points}
        onChange={(event) => setPoints(event.target.value)}
        className="sm:max-w-sm"
      />
      <div className="flex justify-end">
        <Button type="submit" variant="primary" busy={save.isPending}>
          Salvar nota de risco
        </Button>
      </div>
    </form>
  )
}

/** Quanto esta câmera pesa na nota dos incidentes. */
export function RiskPanel({ camera }: { camera: Camera }) {
  const { data, error, refetch } = useQuery({
    queryKey: ['camera-options', camera.id, 'risk'],
    queryFn: () => api.get<CameraRisk>(`/cameras/${camera.id}/options/risk`),
  })
  return (
    <Panel title="Nota de risco" description="Um cofre preocupa mais do que um corredor por onde todos passam.">
      {error ? <LoadError error={error} retry={() => void refetch()} /> : data ? <Form key={camera.id} camera={camera} saved={data} /> : <Loading />}
    </Panel>
  )
}
