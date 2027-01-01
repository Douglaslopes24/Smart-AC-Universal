import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { Button, LoadError, Loading, Notice, Panel, Status, Switch, TextField, useConfirm, useToast, type Tone } from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import { HOME_URL, useFoundSensors, useHomeAssistant } from '@/lib/environment'
import { ago, number } from '@/lib/format'
import type { HomeAssistant, IntegrationStatus } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { useNow } from '@/lib/use-now'

const looks: Record<IntegrationStatus['state'], { tone: Tone; label: string }> = {
  online: { tone: 'ok', label: 'Conectado' },
  connecting: { tone: 'neutral', label: 'Conectando' },
  off: { tone: 'neutral', label: 'Desligado' },
  error: { tone: 'critical', label: 'Sem conexão' },
  unknown: { tone: 'attention', label: 'Serviço sem resposta' },
}

function Connection({ home, refresh, set }: { home: HomeAssistant; refresh: () => void; set: (value: HomeAssistant) => void }) {
  const toast = useToast()
  const confirm = useConfirm()
  const errors = useFormErrors()
  const now = useNow()
  const [draft, setDraft] = useState({ enabled: home.has_token ? home.enabled : true, address: home.address, verify_tls: home.verify_tls, token: '' })
  const change = (values: Partial<typeof draft>) => setDraft((old) => ({ ...old, ...values }))
  const { status } = home
  const look = looks[status.state]
  const save = useMutation({
    mutationFn: () => api.put<HomeAssistant>(HOME_URL, { ...draft, token: draft.token.trim() || null }),
    onSuccess: (value) => {
      set(value)
      setDraft({ enabled: value.enabled, address: value.address, verify_tls: value.verify_tls, token: '' })
      toast('Conexão salva')
    },
    onError: errors.capture,
  })
  const forget = async () => {
    const yes = await confirm({
      title: 'Apagar a conexão?',
      body: 'O endereço e o token são apagados. Os sensores continuam cadastrados, sem informação, até você conectar de novo.',
      confirm: 'Apagar conexão',
      danger: true,
    })
    if (!yes) return
    try {
      await api.delete(HOME_URL)
      setDraft({ enabled: true, address: '', verify_tls: true, token: '' })
      refresh()
      toast('Conexão apagada')
    } catch (error) {
      toast(errorMessage(error), 'critical')
    }
  }
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate()
  }
  const secure = draft.address.trim().toLowerCase().startsWith('https:')
  return (
    <Panel
      title="Conexão"
      description="O SmartGuard lê os sensores do Home Assistant. Nenhuma imagem é enviada para ele."
      actions={home.has_token && <Status tone={look.tone}>{look.label}</Status>}
    >
      <form onSubmit={submit} className="grid gap-5">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        {home.has_token && home.enabled && status.detail && (
          <Notice tone={status.state === 'error' ? 'critical' : 'attention'} title={status.detail} />
        )}
        {status.state === 'online' && (
          <p className="text-sm text-soft">
            Versão {status.version}
            {status.since && `, conectado ${ago(status.since, now)}`}.
          </p>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField
            label="Endereço"
            hint="O mesmo que você usa no navegador. Exemplo: http://192.168.1.10:8123"
            required
            inputMode="url"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={255}
            value={draft.address}
            error={errors.fields.address}
            onChange={(event) => change({ address: event.target.value })}
          />
          <TextField
            label="Token de acesso"
            hint={home.has_token ? 'Já existe um guardado. Preencha só para trocar.' : 'Veja abaixo como criar.'}
            type="password"
            autoComplete="off"
            required={!home.has_token}
            maxLength={4096}
            value={draft.token}
            placeholder={home.has_token ? 'Guardado' : ''}
            error={errors.fields.token}
            onChange={(event) => change({ token: event.target.value })}
          />
        </div>
        {(secure || !draft.verify_tls) && (
          <Switch
            label="Aceitar certificado próprio"
            hint="Para quem criou o próprio certificado. A conexão continua cifrada, mas sem garantia de quem está do outro lado."
            checked={!draft.verify_tls}
            onChange={(own) => change({ verify_tls: !own })}
          />
        )}
        {home.has_token && (
          <Switch
            label="Manter conectado"
            hint="Desligado, os sensores ficam sem informação."
            checked={draft.enabled}
            onChange={(enabled) => change({ enabled })}
          />
        )}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" busy={save.isPending}>
            {home.has_token ? 'Salvar conexão' : 'Conectar'}
          </Button>
          {home.has_token && (
            <Button variant="ghost" onClick={() => void forget()}>
              Apagar conexão
            </Button>
          )}
        </div>
      </form>
    </Panel>
  )
}

function Found() {
  const { data } = useFoundSensors(true)
  if (!data) return null
  const used = data.filter((item) => item.sensor_id).length
  return (
    <Panel
      title="Sensores encontrados"
      actions={
        <Link to="/configuracoes/ambiente" className="font-medium text-lens underline underline-offset-4">
          Escolher os sensores
        </Link>
      }
    >
      <p className="text-soft">
        {data.length === 0
          ? 'O Home Assistant não tem nenhum sensor de fumaça, calor, gás, água ou temperatura.'
          : `${data.length === 1 ? '1 sensor pode ser usado' : `${number(data.length)} sensores podem ser usados`} para os alertas do ambiente. ${
              used === 0 ? 'Nenhum está cadastrado.' : used === 1 ? '1 está cadastrado.' : `${number(used)} estão cadastrados.`
            }`}
      </p>
    </Panel>
  )
}

const steps = [
  'No Home Assistant, toque no seu nome, no canto de baixo do menu.',
  'Abra a aba Segurança e vá até “Tokens de acesso de longa duração”, no fim da página.',
  'Toque em “Criar token”, dê o nome SmartGuard e copie o texto que aparece. Ele só é mostrado uma vez.',
  'Cole o texto no campo “Token de acesso” e toque em Conectar.',
]

export function HomeAssistantSection() {
  const home = useHomeAssistant()
  if (home.error && !home.data) return <LoadError error={home.error} retry={() => void home.refetch()} />
  if (!home.data) return <Loading />
  return (
    <div className="grid gap-4">
      <Connection home={home.data} set={home.set} refresh={() => void home.refresh()} />
      {home.data.status.state === 'online' && <Found />}
      <Panel title="Como criar o token">
        <ol className="grid max-w-prose list-decimal gap-2 pl-5">
          {steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
        <p className="mt-3 max-w-prose text-sm text-soft">
          Use uma conta do Home Assistant só para o SmartGuard, sem ser administradora. O token fica cifrado neste servidor e nunca volta
          para o navegador.
        </p>
      </Panel>
    </div>
  )
}
