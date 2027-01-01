import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Trash2 } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Button, LoadError, Loading, Notice, Panel, Switch, TextField, useConfirm, useToast } from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import { CAMERAS_KEY, useCameras } from '@/lib/cameras'
import type { Camera, CameraSource, StreamKind, StreamTest } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { CameraStatusLabel, SimulationBadge } from '../../cameras/camera-status'
import { BehaviorPanel } from './BehaviorPanel'
import { DetectionPanel } from './DetectionPanel'
import { EnvironmentPanel } from './EnvironmentPanel'
import { RecordingPanel } from './RecordingPanel'
import { RiskPanel } from './RiskPanel'
import { emptySource, EnvironmentSelect, SourceFields, TestResult, type SourceValues } from './source-form'

function General({ camera }: { camera: Camera }) {
  const client = useQueryClient()
  const toast = useToast()
  const errors = useFormErrors()
  const [name, setName] = useState(camera.name)
  const [environment, setEnvironment] = useState(camera.environment_id ?? '')
  const [enabled, setEnabled] = useState(camera.enabled)
  const save = useMutation({
    mutationFn: () => api.patch<Camera>(`/cameras/${camera.id}`, { name, environment_id: environment || null, enabled }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: CAMERAS_KEY })
      toast('Câmera atualizada')
    },
    onError: errors.capture,
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate()
  }
  return (
    <Panel title="Identificação" actions={<CameraStatusLabel state={camera.status.status} />}>
      <form onSubmit={submit} className="grid gap-4">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField label="Nome" value={name} onChange={(event) => setName(event.target.value)} required maxLength={120} error={errors.fields.name} />
          <EnvironmentSelect value={environment} onChange={setEnvironment} error={errors.fields.environment_id} />
        </div>
        <Switch label="Câmera ativa" hint="Desativada, ela sai da tela e deixa de ser vigiada, gravada e analisada." checked={enabled} onChange={setEnabled} />
        <div className="flex justify-end">
          <Button type="submit" variant="primary" busy={save.isPending}>
            Salvar
          </Button>
        </div>
      </form>
    </Panel>
  )
}

function Connection({ camera }: { camera: Camera }) {
  const client = useQueryClient()
  const toast = useToast()
  const errors = useFormErrors()
  const [source, setSource] = useState<SourceValues>(emptySource)
  const key = ['camera-source', camera.id]
  const { data, error, refetch } = useQuery({ queryKey: key, queryFn: () => api.get<CameraSource>(`/cameras/${camera.id}/source`), staleTime: Infinity })
  useEffect(() => {
    if (data) setSource({ main_url: data.main_url ?? '', sub_url: data.sub_url ?? '', username: data.username, password: '' })
  }, [data])

  // A senha em branco significa "manter a guardada".
  const body = () => {
    const { password, ...rest } = source
    return password ? source : rest
  }
  const test = useMutation({
    mutationFn: () => api.post<Partial<Record<StreamKind, StreamTest>>>('/cameras/test', { ...body(), camera_id: camera.id }),
    onError: errors.capture,
  })
  const save = useMutation({
    mutationFn: () => api.patch<Camera>(`/cameras/${camera.id}`, body()),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: key })
      void client.invalidateQueries({ queryKey: CAMERAS_KEY })
      toast('Conexão atualizada')
    },
    onError: errors.capture,
  })
  if (camera.device_id)
    return (
      <Panel title="Conexão">
        <p className="text-soft">
          O endereço vem do equipamento cadastrado, canal {camera.channel}. Para trocar o IP ou a senha,{' '}
          <Link to="/configuracoes/cameras" className="font-medium text-lens underline underline-offset-4">
            edite o equipamento
          </Link>
          .
        </p>
      </Panel>
    )
  if (error) return <LoadError error={error} retry={() => void refetch()} />
  if (!data) return <Loading />
  return (
    <Panel title="Conexão">
      <form
        className="grid gap-4"
        onSubmit={(event) => {
          event.preventDefault()
          errors.clear()
          save.mutate()
        }}
      >
        {errors.message && <Notice tone="critical" title={errors.message} />}
        <SourceFields
          value={source}
          onChange={(value) => {
            setSource(value)
            test.reset()
          }}
          errors={errors.fields}
          savedPassword={data.has_password}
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
            onClick={() => {
              errors.clear()
              test.mutate()
            }}
          >
            Testar conexão
          </Button>
          <Button type="submit" variant="primary" busy={save.isPending}>
            Salvar conexão
          </Button>
        </div>
      </form>
    </Panel>
  )
}

export function EditCameraPage() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const client = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const cameras = useCameras()
  const camera = cameras.data?.find((item) => item.id === id)
  if (cameras.isPending) return <Loading />
  if (!cameras.data) return <LoadError error={cameras.error} retry={() => void cameras.refetch()} />
  if (!camera) return <Notice tone="attention" title="Esta câmera não existe mais" action={<Link to="/configuracoes/cameras">Ver as câmeras</Link>} />

  const remove = async () => {
    const yes = await confirm({
      title: `Excluir ${camera.name}?`,
      body: 'A câmera e toda a gravação contínua dela são apagadas. Os vídeos salvos ficam. Para só parar de usar por um tempo, desative.',
      confirm: 'Excluir câmera',
      danger: true,
    })
    if (!yes) return
    try {
      await api.delete(`/cameras/${camera.id}`)
      void client.invalidateQueries({ queryKey: CAMERAS_KEY })
      toast('Câmera excluída')
      void navigate('/configuracoes/cameras')
    } catch (error) {
      toast(errorMessage(error), 'critical')
    }
  }
  return (
    <>
      <header className="mb-4 flex flex-wrap items-center gap-2">
        <Link
          to="/configuracoes/cameras"
          aria-label="Voltar para as câmeras"
          className="-ml-2 inline-grid size-11 place-items-center rounded-field text-soft hover:bg-raised hover:text-ink"
        >
          <ArrowLeft aria-hidden className="size-5" />
        </Link>
        <h2 className="text-xl font-semibold">{camera.name}</h2>
        {camera.is_simulation && <SimulationBadge />}
        <Link to={`/cameras/${camera.id}`} className="ml-auto font-medium text-lens underline underline-offset-4">
          Ver ao vivo
        </Link>
      </header>
      <div className="grid gap-4">
        {Object.values(camera.streams).some((stream) => stream?.reorder) && (
          <Notice tone="attention" title="Esta câmera envia imagens fora de ordem">
            Por isso o vídeo ao vivo fica alguns segundos atrasado. Na página da própria câmera, nas opções de vídeo, desligue os
            “quadros B” (B-frames).
          </Notice>
        )}
        <General key={camera.id} camera={camera} />
        <Connection camera={camera} />
        <RecordingPanel camera={camera} />
        <DetectionPanel camera={camera} />
        <BehaviorPanel camera={camera} />
        <EnvironmentPanel camera={camera} />
        <RiskPanel camera={camera} />
        <div className="flex justify-end">
          <Button icon={Trash2} variant="ghost" className="text-critical hover:text-critical" onClick={() => void remove()}>
            Excluir câmera
          </Button>
        </div>
      </div>
    </>
  )
}
