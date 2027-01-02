import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowUp, Cctv, Pencil, Plus, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import {
  Button,
  Dialog,
  DialogActions,
  Empty,
  IconButton,
  LoadError,
  Loading,
  Notice,
  Panel,
  TextField,
  useConfirm,
  useToast,
} from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import { CAMERAS_KEY, ENVIRONMENTS_KEY, groupCameras, useCameras, useEnvironments } from '@/lib/cameras'
import type { Camera, Device, Environment } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { CameraStatusLabel, describeStream, SimulationBadge } from '../../cameras/camera-status'
import { AddCameraLink } from '../../cameras/AddCameraLink'
import { useBrands } from './BrandForm'

/** Troca um item de lugar com o vizinho. */
export function moved<T>(list: T[], index: number, step: -1 | 1): T[] {
  const target = index + step
  if (target < 0 || target >= list.length) return list
  const next = [...list]
  ;[next[index], next[target]] = [next[target] as T, next[index] as T]
  return next
}

function MoveButtons({ name, index, count, onMove }: { name: string; index: number; count: number; onMove: (step: -1 | 1) => void }) {
  if (count < 2) return null
  return (
    <>
      <IconButton label={`Subir ${name}`} icon={ArrowUp} disabled={index === 0} onClick={() => onMove(-1)} />
      <IconButton label={`Descer ${name}`} icon={ArrowDown} disabled={index === count - 1} onClick={() => onMove(1)} />
    </>
  )
}

function CameraList({ cameras, environments }: { cameras: Camera[]; environments: Environment[] }) {
  const client = useQueryClient()
  const toast = useToast()
  const groups = groupCameras(cameras, environments)
  const move = async (group: Camera[], index: number, step: -1 | 1) => {
    const order = groups.flatMap(({ cameras: list }) => (list === group ? moved(group, index, step) : list))
    client.setQueryData(CAMERAS_KEY, order)
    try {
      await api.put('/cameras/order', { ids: order.map((camera) => camera.id) })
    } catch (error) {
      toast(errorMessage(error), 'critical')
    }
    void client.invalidateQueries({ queryKey: CAMERAS_KEY })
  }
  return (
    <div className="grid gap-5">
      {groups.map(({ environment, cameras: list }) => (
        <section key={environment?.id ?? 'none'} className="min-w-0">
          {groups.length > 1 && <h3 className="mb-1 text-sm font-semibold text-soft">{environment?.name ?? 'Sem ambiente'}</h3>}
          <ul className="divide-y divide-line">
            {list.map((camera, index) => (
              <li key={camera.id} className="flex items-center gap-1 py-1.5">
                <Link to={camera.id} className="min-w-0 flex-1 rounded-field py-1.5 hover:bg-raised">
                  <span className="flex flex-wrap items-center gap-x-3 gap-y-0.5">
                    <span className="font-medium">{camera.name}</span>
                    <CameraStatusLabel state={camera.status.status} />
                    {camera.is_simulation && <SimulationBadge />}
                  </span>
                  <span className="block truncate text-sm text-soft">
                    {camera.streams.main ? describeStream(camera.streams.main) : camera.status.reason ?? 'Características ainda não medidas'}
                  </span>
                </Link>
                <MoveButtons name={camera.name} index={index} count={list.length} onMove={(step) => void move(list, index, step)} />
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

function DeviceDialog({ device, onClose }: { device: Device | null; onClose: () => void }) {
  const client = useQueryClient()
  const toast = useToast()
  const errors = useFormErrors()
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => api.patch<Device>(`/devices/${device?.id}`, body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['devices'] })
      toast('Equipamento atualizado')
      onClose()
    },
    onError: errors.capture,
  })
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    errors.clear()
    const form = new FormData(event.currentTarget)
    const password = String(form.get('password'))
    save.mutate({
      name: form.get('name'),
      host: form.get('host'),
      rtsp_port: Number(form.get('rtsp_port')),
      username: form.get('username'),
      ...(password && { password }),
    })
  }
  return (
    <Dialog open={device !== null} onClose={onClose} title="Editar equipamento" description="A mudança vale para todas as câmeras dele.">
      <form onSubmit={submit} className="grid gap-4">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        <TextField label="Nome" name="name" defaultValue={device?.name} required maxLength={120} error={errors.fields.name} />
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField label="IP ou nome na rede" name="host" defaultValue={device?.host} required autoComplete="off" error={errors.fields.host} />
          <TextField label="Porta RTSP" name="rtsp_port" type="number" min={1} max={65535} defaultValue={device?.rtsp_port} required error={errors.fields.rtsp_port} />
          <TextField label="Usuário" name="username" defaultValue={device?.username} autoComplete="off" autoCapitalize="none" error={errors.fields.username} />
          <TextField
            label="Senha"
            name="password"
            type="password"
            autoComplete="new-password"
            placeholder={device?.has_password ? 'Guardada. Digite só para trocar' : undefined}
            error={errors.fields.password}
          />
        </div>
        <DialogActions>
          <Button onClick={onClose}>Cancelar</Button>
          <Button type="submit" variant="primary" busy={save.isPending}>
            Salvar
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}

function Devices() {
  const client = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const brands = useBrands()
  const [editing, setEditing] = useState<Device | null>(null)
  const { data } = useQuery({ queryKey: ['devices'], queryFn: () => api.get<Device[]>('/devices') })
  if (!data?.length) return null
  const remove = async (device: Device) => {
    const yes = await confirm({
      title: `Excluir ${device.name}?`,
      body: device.cameras === 1 ? 'A câmera dele também é excluída.' : `As ${device.cameras} câmeras dele também são excluídas.`,
      confirm: 'Excluir equipamento',
      danger: true,
    })
    if (!yes) return
    try {
      await api.delete(`/devices/${device.id}`)
      toast('Equipamento excluído')
    } catch (error) {
      toast(errorMessage(error), 'critical')
    }
    void client.invalidateQueries({ queryKey: ['devices'] })
    void client.invalidateQueries({ queryKey: CAMERAS_KEY })
  }
  return (
    <Panel title="Equipamentos" description="Gravadores e câmeras cadastrados pela marca. O IP e a senha ficam em um lugar só.">
      <ul className="-my-1 divide-y divide-line">
        {data.map((device) => (
          <li key={device.id} className="flex items-center justify-between gap-2 py-2">
            <div className="min-w-0">
              <p className="font-medium">{device.name}</p>
              <p className="text-sm text-soft">
                {brands.data?.find((brand) => brand.key === device.brand)?.label ?? device.brand}, {device.host},{' '}
                {device.cameras === 1 ? '1 câmera' : `${device.cameras} câmeras`}
              </p>
            </div>
            <div className="flex">
              <IconButton label={`Editar ${device.name}`} icon={Pencil} onClick={() => setEditing(device)} />
              <IconButton label={`Excluir ${device.name}`} icon={Trash2} onClick={() => void remove(device)} />
            </div>
          </li>
        ))}
      </ul>
      <DeviceDialog key={editing?.id} device={editing} onClose={() => setEditing(null)} />
    </Panel>
  )
}

function EnvironmentDialog({ item, onClose }: { item: Environment | 'new' | null; onClose: () => void }) {
  const client = useQueryClient()
  const errors = useFormErrors()
  const editing = item && item !== 'new' ? item : null
  const save = useMutation({
    mutationFn: (name: string) => (editing ? api.patch(`/environments/${editing.id}`, { name }) : api.post('/environments', { name })),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ENVIRONMENTS_KEY })
      onClose()
    },
    onError: errors.capture,
  })
  return (
    <Dialog open={item !== null} onClose={onClose} title={editing ? 'Renomear ambiente' : 'Novo ambiente'}>
      <form
        className="grid gap-4"
        onSubmit={(event) => {
          event.preventDefault()
          errors.clear()
          save.mutate(String(new FormData(event.currentTarget).get('name')))
        }}
      >
        <TextField label="Nome" name="name" defaultValue={editing?.name} required maxLength={80} placeholder="Garagem" error={errors.fields.name ?? errors.message} />
        <DialogActions>
          <Button onClick={onClose}>Cancelar</Button>
          <Button type="submit" variant="primary" busy={save.isPending}>
            {editing ? 'Salvar' : 'Criar ambiente'}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}

function Environments({ items }: { items: Environment[] }) {
  const client = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const [editing, setEditing] = useState<Environment | 'new' | null>(null)
  const act = async (work: () => Promise<unknown>) => {
    try {
      await work()
    } catch (error) {
      toast(errorMessage(error), 'critical')
    }
    void client.invalidateQueries({ queryKey: ENVIRONMENTS_KEY })
    void client.invalidateQueries({ queryKey: CAMERAS_KEY })
  }
  const move = (index: number, step: -1 | 1) => {
    const order = moved(items, index, step)
    client.setQueryData(ENVIRONMENTS_KEY, order)
    void act(() => api.put('/environments/order', { ids: order.map((item) => item.id) }))
  }
  const remove = async (item: Environment) => {
    const yes = await confirm({
      title: `Excluir ${item.name}?`,
      body: item.cameras ? 'As câmeras continuam cadastradas, sem ambiente.' : undefined,
      confirm: 'Excluir ambiente',
      danger: true,
    })
    if (yes) await act(() => api.delete(`/environments/${item.id}`))
  }
  return (
    <Panel
      title="Ambientes"
      description="Agrupe as câmeras por lugar: garagem, recepção, quintal."
      actions={
        <Button small icon={Plus} onClick={() => setEditing('new')}>
          Novo ambiente
        </Button>
      }
    >
      {items.length > 0 && (
        <ul className="-my-1 divide-y divide-line">
          {items.map((item, index) => (
            <li key={item.id} className="flex flex-wrap items-center justify-between gap-x-2 py-1">
              <p className="min-w-0 py-1.5">
                <span className="font-medium">{item.name}</span>{' '}
                <span className="text-sm text-soft">{item.cameras === 1 ? '1 câmera' : `${item.cameras} câmeras`}</span>
              </p>
              <div className="ml-auto flex">
                <MoveButtons name={item.name} index={index} count={items.length} onMove={(step) => move(index, step)} />
                <IconButton label={`Renomear ${item.name}`} icon={Pencil} onClick={() => setEditing(item)} />
                <IconButton label={`Excluir ${item.name}`} icon={Trash2} onClick={() => void remove(item)} />
              </div>
            </li>
          ))}
        </ul>
      )}
      <EnvironmentDialog key={editing === 'new' ? 'new' : editing?.id} item={editing} onClose={() => setEditing(null)} />
    </Panel>
  )
}

export function CamerasSection() {
  const cameras = useCameras()
  const environments = useEnvironments()
  if (cameras.isPending || environments.isPending) return <Loading />
  if (!cameras.data) return <LoadError error={cameras.error} retry={() => void cameras.refetch()} />
  return (
    <div className="grid gap-4">
      <Panel title="Câmeras" actions={cameras.data.length > 0 && <AddCameraLink />}>
        {cameras.data.length === 0 ? (
          <Empty icon={Cctv} title="Nenhuma câmera cadastrada" action={<AddCameraLink />}>
            O sistema procura câmeras e gravadores na rede, ou você informa o endereço.
          </Empty>
        ) : (
          <CameraList cameras={cameras.data} environments={environments.data ?? []} />
        )}
      </Panel>
      <Devices />
      <Environments items={environments.data ?? []} />
    </div>
  )
}
