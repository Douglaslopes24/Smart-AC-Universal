import { useMutation, useQuery } from '@tanstack/react-query'
import { useRef, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Notice, Panel, SelectField, TextField, useToast } from '@/components/ui'
import { api, ApiError, errorMessage } from '@/lib/api'
import type { Brand, Device, StreamTest } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { ChannelList, type ChannelChoice } from './channel-list'
import { EnvironmentSelect } from './source-form'

/** Poucos por vez: gravadores mais simples aceitam poucas conexões juntas. */
const PARALLEL = 2

export interface BrandPrefill {
  host?: string
  port?: number
  brand?: string
}

export const useBrands = () =>
  useQuery({ queryKey: ['brands'], queryFn: () => api.get<Brand[]>('/devices/brands'), staleTime: Infinity })

/** Câmera IP, DVR ou NVR pela marca: o sistema monta os endereços e mostra uma foto de cada canal. */
export function BrandForm({ prefill = {} }: { prefill?: BrandPrefill }) {
  const navigate = useNavigate()
  const toast = useToast()
  const errors = useFormErrors()
  const brands = useBrands()
  const [device, setDevice] = useState({
    name: '',
    brand: prefill.brand ?? '',
    host: prefill.host ?? '',
    rtsp_port: String(prefill.port ?? 554),
    username: 'admin',
    password: '',
    channels: '1',
  })
  const [environment, setEnvironment] = useState('')
  const [channels, setChannels] = useState<ChannelChoice[]>([])
  const [scanning, setScanning] = useState(false)
  const run = useRef(0)

  const set = (field: keyof typeof device) => (event: { target: { value: string } }) => {
    run.current++ // o que estava sendo testado não vale mais
    setScanning(false)
    setChannels([])
    errors.clearField(field)
    setDevice({ ...device, [field]: event.target.value })
  }
  const connection = {
    brand: device.brand,
    host: device.host,
    rtsp_port: Number(device.rtsp_port),
    username: device.username,
    password: device.password,
  }
  const total = Math.min(256, Math.max(1, Number(device.channels) || 1))
  const defaultName = (number: number) =>
    total === 1 ? device.name || 'Câmera' : `${device.name ? `${device.name}, canal` : 'Canal'} ${number}`

  const scan = async (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    const current = ++run.current
    const list: ChannelChoice[] = Array.from({ length: total }, (_, index) => ({
      number: index + 1,
      name: defaultName(index + 1),
      selected: false,
    }))
    const publish = (number: number, change: Partial<ChannelChoice>) => {
      if (current !== run.current) return
      setChannels((shown) => shown.map((channel) => (channel.number === number ? { ...channel, ...change } : channel)))
    }
    const testOne = async (number: number) => {
      publish(number, { test: 'testing' })
      const test = await api.post<StreamTest>('/devices/test-channel', { ...connection, channel: number })
      publish(number, { test, selected: test.ok })
      return test
    }
    setChannels(list)
    setScanning(true)
    try {
      // O primeiro vai sozinho: com senha errada, insistir em todos os canais bloquearia o equipamento.
      const first = await testOne(1)
      if (current !== run.current) return
      if (first.code === 'credentials') {
        errors.set({ password: first.message ?? 'Usuário ou senha incorretos.' })
        setChannels([])
        return
      }
      const pending = list.slice(1).map((channel) => channel.number)
      const worker = async () => {
        for (let number = pending.shift(); number && current === run.current; number = pending.shift()) await testOne(number)
      }
      await Promise.all(Array.from({ length: PARALLEL }, worker))
    } catch (error) {
      if (current !== run.current) return
      setChannels([])
      if (error instanceof ApiError) errors.capture(error)
      else toast(errorMessage(error), 'critical')
    } finally {
      if (current === run.current) setScanning(false)
    }
  }

  const chosen = channels.filter((channel) => channel.selected)
  const save = useMutation({
    mutationFn: () =>
      api.post<Device>('/devices', {
        ...connection,
        name: device.name,
        channels: total,
        environment_id: environment || null,
        cameras: chosen.map(({ number, name }) => ({ channel: number, name: name.trim() || defaultName(number) })),
      }),
    onSuccess: () => {
      toast(chosen.length === 1 ? 'Câmera adicionada' : `${chosen.length} câmeras adicionadas`)
      void navigate('/cameras')
    },
    onError: errors.capture,
  })
  const plain = { autoComplete: 'off', autoCapitalize: 'none', spellCheck: false } as const

  return (
    <Panel title="Pela marca" description="Câmera IP, DVR ou NVR. O sistema monta o endereço e mostra uma foto de cada canal.">
      <form onSubmit={(event) => void scan(event)} className="grid gap-4">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField label="Nome do equipamento" value={device.name} onChange={set('name')} required maxLength={120} placeholder="Gravador da loja" error={errors.fields.name} />
          <SelectField
            label="Marca"
            value={device.brand}
            onChange={set('brand')}
            required
            hint={brands.data?.find((item) => item.key === device.brand)?.hint || 'Muitas marcas usam o mesmo formato da Dahua.'}
            error={errors.fields.brand}
          >
            <option value="" disabled>
              Escolha
            </option>
            {brands.data?.map((item) => (
              <option key={item.key} value={item.key}>
                {item.label}
              </option>
            ))}
          </SelectField>
          <TextField label="IP ou nome na rede" value={device.host} onChange={set('host')} required placeholder="192.168.1.108" error={errors.fields.host} {...plain} />
          <TextField label="Porta RTSP" type="number" min={1} max={65535} value={device.rtsp_port} onChange={set('rtsp_port')} required error={errors.fields.rtsp_port} />
          <TextField label="Usuário" value={device.username} onChange={set('username')} maxLength={120} error={errors.fields.username} {...plain} />
          <TextField label="Senha" type="password" autoComplete="new-password" value={device.password} onChange={set('password')} error={errors.fields.password} />
          <TextField
            label="Quantidade de canais"
            type="number"
            min={1}
            max={256}
            value={device.channels}
            onChange={set('channels')}
            required
            hint="1 para câmera IP. Em um gravador, o número de entradas."
            error={errors.fields.channels}
          />
          <EnvironmentSelect value={environment} onChange={setEnvironment} error={errors.fields.environment_id} />
        </div>
        {channels.length > 0 && <ChannelList channels={channels} onChange={setChannels} />}
        {!scanning && channels.length > 0 && !channels.some((channel) => channel.test !== 'testing' && channel.test?.ok) && (
          <Notice tone="attention" title="Nenhum canal enviou imagem">
            Confira a marca, a porta e se o RTSP está ligado no equipamento.
          </Notice>
        )}
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button type="submit" busy={scanning} variant={chosen.length ? 'secondary' : 'primary'}>
            {scanning ? 'Testando os canais' : channels.length ? 'Testar de novo' : 'Testar conexão'}
          </Button>
          {chosen.length > 0 && (
            <Button variant="primary" busy={save.isPending} disabled={scanning} onClick={() => save.mutate()}>
              {chosen.length === 1 ? 'Adicionar 1 câmera' : `Adicionar ${chosen.length} câmeras`}
            </Button>
          )}
        </div>
      </form>
    </Panel>
  )
}
