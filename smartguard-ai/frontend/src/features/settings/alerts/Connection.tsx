import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Button, Notice, Panel, Status, Switch, TextField, useConfirm, useToast } from '@/components/ui'
import { channels, channelUrl, identity } from '@/lib/alerts'
import { api, errorMessage } from '@/lib/api'
import { ago } from '@/lib/format'
import type { ChannelState } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { useNow } from '@/lib/use-now'
import { connections } from '../connection-look'

interface Props<T extends ChannelState> {
  state: T
  description: string
  /** O que vai junto com o token. */
  values?: Record<string, string>
  /** Os campos de ``values``, com o erro de cada um. */
  fields?: (errors: Record<string, string>) => ReactNode
  tokenHint: string
  tokenMax: number
  set: (value: T) => void
  refresh: () => void
}

/** A ligação com um aplicativo de mensagens: o token, como ela vai e o botão de apagar. */
export function Connection<T extends ChannelState>({ state, description, values, fields, tokenHint, tokenMax, set, refresh }: Props<T>) {
  const toast = useToast()
  const confirm = useConfirm()
  const errors = useFormErrors()
  const now = useNow()
  const { channel, status, has_token: saved } = state
  const { label } = channels[channel]
  const look = connections[status.state]
  const [enabled, setEnabled] = useState(saved ? state.enabled : true)
  const [token, setToken] = useState('')
  const save = useMutation({
    mutationFn: () => api.put<T>(channelUrl(channel), { ...values, enabled, token: token.trim() || null }),
    onSuccess: (value) => {
      set(value)
      setEnabled(value.enabled)
      setToken('')
      toast('Conexão salva')
    },
    onError: errors.capture,
  })
  const forget = async () => {
    const yes = await confirm({
      title: `Apagar a conexão com o ${label}?`,
      body: 'O token é apagado e nenhum alerta sai mais por aqui. Quem recebe continua no cadastro e volta a receber quando você conectar de novo.',
      confirm: 'Apagar conexão',
      danger: true,
    })
    if (!yes) return
    try {
      await api.delete(channelUrl(channel))
      setEnabled(true)
      setToken('')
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
  return (
    <Panel title="Conexão" description={description} actions={saved && <Status tone={look.tone}>{look.label}</Status>}>
      <form onSubmit={submit} className="grid gap-5">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        {saved && state.enabled && status.detail && <Notice tone={status.state === 'error' ? 'critical' : 'attention'} title={status.detail} />}
        {status.simulation && (
          <Notice tone="attention" title="Ambiente de testes">
            As mensagens vão para um {label} simulado, e não para o de verdade.
          </Notice>
        )}
        {status.state === 'online' && (
          <p className="break-words">
            <strong className="font-semibold">{identity(status)}</strong>
            {status.since && <span className="text-sm text-soft">, conectado {ago(status.since, now)}</span>}
          </p>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          {fields?.(errors.fields)}
          <TextField
            label="Token"
            hint={saved ? 'Já existe um guardado. Preencha só para trocar.' : tokenHint}
            type="password"
            autoComplete="off"
            required={!saved}
            maxLength={tokenMax}
            value={token}
            placeholder={saved ? 'Guardado' : ''}
            error={errors.fields.token}
            onChange={(event) => setToken(event.target.value)}
          />
        </div>
        {saved && <Switch label={`Enviar alertas pelo ${label}`} hint="Desligado, ninguém recebe por aqui." checked={enabled} onChange={setEnabled} />}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" busy={save.isPending}>
            {saved ? 'Salvar conexão' : 'Conectar'}
          </Button>
          {saved && (
            <Button variant="ghost" onClick={() => void forget()}>
              Apagar conexão
            </Button>
          )}
        </div>
      </form>
    </Panel>
  )
}

/** Como conseguir o que o formulário pede, na ordem. */
export function Steps({ title, items, children }: { title: string; items: string[]; children: ReactNode }) {
  return (
    <Panel title={title}>
      <ol className="grid max-w-prose list-decimal gap-2 pl-5">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ol>
      <div className="mt-3 max-w-prose text-sm text-soft">{children}</div>
    </Panel>
  )
}
