import { useMutation } from '@tanstack/react-query'
import { Radar } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Empty, Notice, Panel, Status, TextField, useToast } from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import type { Camera, FoundDevice, NetworkScan, OnvifDevice, StreamKind, StreamTest } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { describeStream } from '../../cameras/camera-status'
import type { BrandPrefill } from './BrandForm'
import { ChannelList, type ChannelChoice } from './channel-list'
import { EnvironmentSelect } from './source-form'

interface Alternatives {
  onBrand: (prefill: BrandPrefill) => void
}

/** Pergunta ao equipamento quais vídeos ele oferece e cadastra os escolhidos. */
function OnvifImport({ device, onBack, onBrand }: { device: FoundDevice; onBack: () => void } & Alternatives) {
  const navigate = useNavigate()
  const toast = useToast()
  const errors = useFormErrors()
  const [username, setUsername] = useState('admin')
  const [password, setPassword] = useState('')
  const [environment, setEnvironment] = useState('')
  const [channels, setChannels] = useState<ChannelChoice[]>([])
  const [saving, setSaving] = useState(false)

  const connect = useMutation({
    mutationFn: () =>
      api.post<OnvifDevice>('/devices/inspect', { host: device.host, port: device.onvif_port, path: device.onvif_path, username, password }),
    onSuccess: async (found) => {
      setChannels(found.channels.map(({ number, name }) => ({ number, name, selected: true, test: 'testing' })))
      for (const channel of found.channels) {
        const result = await api
          .post<Partial<Record<StreamKind, StreamTest>>>('/cameras/test', { main_url: channel.sub_url ?? channel.main_url, username, password })
          .catch((error: unknown) => ({ main: { ok: false, message: errorMessage(error) } as StreamTest }))
        setChannels((list) =>
          list.map((item) => (item.number === channel.number ? { ...item, test: result.main, selected: Boolean(result.main?.ok) } : item)),
        )
      }
    },
    onError: errors.capture,
  })

  const chosen = channels.filter((channel) => channel.selected)
  const testing = channels.some((channel) => channel.test === 'testing')
  const save = async () => {
    setSaving(true)
    let added = 0
    try {
      for (const { number, name } of chosen) {
        const channel = connect.data?.channels.find((item) => item.number === number)
        if (!channel) continue
        await api.post<Camera>('/cameras', {
          name: name.trim() || `Câmera ${number}`,
          environment_id: environment || null,
          main_url: channel.main_url,
          sub_url: channel.sub_url,
          username,
          password,
          manufacturer: connect.data?.manufacturer || null,
          model: connect.data?.model || null,
        })
        added++
      }
      toast(added === 1 ? 'Câmera adicionada' : `${added} câmeras adicionadas`)
      void navigate('/cameras')
    } catch (error) {
      toast(`${added ? `${added} adicionadas. ` : ''}${errorMessage(error)}`, 'critical')
    } finally {
      setSaving(false)
    }
  }
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    setChannels([])
    connect.mutate()
  }

  return (
    <Panel
      title={device.name || device.model || device.host}
      description={connect.data ? [connect.data.manufacturer, connect.data.model].filter(Boolean).join(' ') : device.host}
      actions={
        <Button small variant="ghost" onClick={onBack}>
          Voltar à lista
        </Button>
      }
    >
      <form onSubmit={submit} className="grid gap-4">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        {errors.fields.host && (
          <Notice
            tone="attention"
            title={errors.fields.host}
            action={
              <Button small onClick={() => onBrand({ host: device.host, port: device.rtsp_port ?? undefined, brand: device.brand })}>
                Cadastrar pela marca
              </Button>
            }
          >
            Alguns modelos pedem que o ONVIF seja ligado e tenha um usuário próprio.
          </Notice>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField label="Usuário" value={username} onChange={(event) => setUsername(event.target.value)} autoComplete="off" autoCapitalize="none" />
          <TextField label="Senha" type="password" autoComplete="new-password" value={password} onChange={(event) => setPassword(event.target.value)} error={errors.fields.password} />
          {channels.length > 0 && <EnvironmentSelect value={environment} onChange={setEnvironment} />}
        </div>
        {channels.length > 0 && (
          <ChannelList
            channels={channels}
            onChange={setChannels}
            detail={({ number }) => {
              const main = connect.data?.channels.find((item) => item.number === number)?.main
              return main && describeStream(main)
            }}
          />
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button type="submit" variant={channels.length ? 'secondary' : 'primary'} busy={connect.isPending || testing}>
            {channels.length ? 'Conectar de novo' : 'Conectar'}
          </Button>
          {chosen.length > 0 && (
            <Button variant="primary" busy={saving} disabled={testing} onClick={() => void save()}>
              {chosen.length === 1 ? 'Adicionar 1 câmera' : `Adicionar ${chosen.length} câmeras`}
            </Button>
          )}
        </div>
      </form>
    </Panel>
  )
}

export function NetworkSearch({ onBrand }: Alternatives) {
  const errors = useFormErrors()
  const [range, setRange] = useState('')
  const [chosen, setChosen] = useState<FoundDevice | null>(null)
  const scan = useMutation({
    mutationFn: () => api.post<NetworkScan>('/devices/scan', { range: range.trim() || null }),
    onError: errors.capture,
  })
  if (chosen) return <OnvifImport device={chosen} onBack={() => setChosen(null)} onBrand={onBrand} />

  const pick = (device: FoundDevice) => {
    if (device.onvif_port) setChosen(device)
    else onBrand({ host: device.host, port: device.rtsp_port ?? undefined, brand: device.brand })
  }
  return (
    <Panel title="Procurar na rede" description="Encontra câmeras e gravadores ligados na mesma rede deste servidor. Leva até um minuto.">
      <form
        className="grid gap-4"
        onSubmit={(event) => {
          event.preventDefault()
          errors.clear()
          scan.mutate()
        }}
      >
        {errors.message && <Notice tone="critical" title={errors.message} />}
        <div className="flex flex-wrap items-start gap-3">
          <TextField
            label="Faixa de rede (opcional)"
            placeholder="192.168.1.0/24"
            className="min-w-56 flex-1"
            value={range}
            onChange={(event) => setRange(event.target.value)}
            hint="Vazio, procura na rede do servidor. Preencha se as câmeras ficam em outra rede."
            error={errors.fields.range}
          />
          <Button type="submit" variant="primary" icon={Radar} busy={scan.isPending} className="mt-[1.65rem]">
            {scan.isPending ? 'Procurando' : 'Procurar'}
          </Button>
        </div>
      </form>
      {scan.data &&
        (scan.data.devices.length === 0 ? (
          <Empty icon={Radar} title="Nenhum equipamento encontrado">
            Procurei em {scan.data.networks.join(', ') || 'nenhuma rede local'}. Confira se as câmeras estão ligadas e na mesma rede, ou
            cadastre pela marca.
          </Empty>
        ) : (
          <ul className="mt-5 divide-y divide-line border-t border-line">
            {scan.data.devices.map((device) => (
              <li key={device.host} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="min-w-0">
                  <p className="font-medium">{device.name || device.model || 'Equipamento de vídeo'}</p>
                  <p className="text-sm text-soft">
                    {[device.host, device.name && device.model, device.onvif_port ? 'ONVIF' : 'RTSP'].filter(Boolean).join(', ')}
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  {device.known && <Status tone="ok">Já cadastrado</Status>}
                  <Button small onClick={() => pick(device)}>
                    {device.known ? 'Abrir' : 'Adicionar'}
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        ))}
    </Panel>
  )
}
