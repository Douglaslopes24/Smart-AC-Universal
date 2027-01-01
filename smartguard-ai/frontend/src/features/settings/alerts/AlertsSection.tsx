import { useMutation, useQueryClient } from '@tanstack/react-query'
import { BellOff, BellRing, MailCheck, Pencil, Plus, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import {
  Button, Empty, IconButton, LoadError, Loading, Notice, Panel, SelectField, Status, TextField, useConfirm, useToast, type Tone,
} from '@/components/ui'
import { channels, CHANNELS, identity, messageStatus, RECIPIENTS, useChannels, useRecipients, useTestMessage } from '@/lib/alerts'
import { api, errorMessage } from '@/lib/api'
import { levels } from '@/lib/behavior'
import { useCameraNames } from '@/lib/cameras'
import { ago, number, sinceText } from '@/lib/format'
import { useCan } from '@/lib/session'
import type { AlertSettings, ChannelState, Recipient, SentMessage } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { useNow } from '@/lib/use-now'
import { useSettings } from '@/lib/use-settings'
import { connections } from '../connection-look'
import { Messages } from './Messages'
import { RecipientDialog } from './RecipientForm'

function Channels({ states }: { states: ChannelState[] }) {
  const can = useCan()
  return (
    <Panel title="Por onde os alertas saem">
      <ul className="-my-2 divide-y divide-line">
        {states.map(({ channel, has_token: saved, enabled, status }) => {
          const { icon: Icon, label, settings } = channels[channel]
          const look = connections[status.state]
          return (
            <li key={channel} data-channel={channel} className="flex items-center gap-3 py-2">
              <Icon aria-hidden className="size-5 shrink-0 text-soft" />
              <div className="min-w-0 flex-1">
                <p className="flex flex-wrap items-center gap-x-3">
                  <span className="font-semibold">{label}</span>
                  {saved && <Status tone={look.tone}>{look.label}</Status>}
                </p>
                <p className="text-sm break-words text-soft">
                  {saved ? (enabled && status.detail) || identity(status) : channel === 'telegram' ? 'Gratuito, com um robô seu.' : 'Pela API oficial, com um número próprio.'}
                </p>
              </div>
              {can('settings.manage') && (
                <Link
                  to={settings}
                  aria-label={`${saved ? 'Ajustar' : 'Conectar'} o ${label}`}
                  className="inline-flex min-h-11 items-center font-medium text-lens underline underline-offset-4"
                >
                  {saved ? 'Ajustar' : 'Conectar'}
                </Link>
              )}
            </li>
          )
        })}
      </ul>
    </Panel>
  )
}

// ---------------------------------------------------------------- quem recebe

/** "A partir de suspeito, em todas as câmeras, a qualquer hora" */
function choices({ min_level: level, camera_ids: cameras, schedules, off }: Recipient, names: Map<string, string>): string {
  const from = { info: 'Tudo', critical: 'Só o que é crítico' }[level as string] ?? `A partir de ${levels[level].label.toLowerCase()}`
  const where = !cameras.length
    ? 'em todas as câmeras'
    : cameras.length === 1
      ? `em ${names.get(cameras[0]!) ?? '1 câmera'}`
      : `em ${number(cameras.length)} câmeras`
  const types = off.length ? `menos ${off.length === 1 ? '1 tipo' : `${off.length} tipos`}` : ''
  return [from, types, where, schedules.length ? 'em horários marcados' : 'a qualquer hora'].filter(Boolean).join(', ')
}

function situation({ enabled, paused_until: paused, problem }: Recipient, state: ChannelState | undefined, now: number): { tone: Tone; text: string } {
  if (!enabled) return { tone: 'neutral', text: 'Desligado' }
  if (problem) return { tone: 'critical', text: 'Não está recebendo' }
  if (state && !(state.enabled && state.has_token)) return { tone: 'attention', text: `O ${state.label} está desligado` }
  if (paused && Date.parse(paused) > now) return { tone: 'attention', text: `Silenciado até ${sinceText(paused)}` }
  return { tone: 'ok', text: 'Recebendo' }
}

/** O resultado do teste aparece ao lado de quem foi testado, e não em um aviso que some. */
function TestResult({ recipient, id }: { recipient: Recipient; id: string }) {
  const { data } = useTestMessage(recipient.id, id)
  const look = data && messageStatus(data)
  return (
    <p role="status" className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-sm">
      <Status tone={look?.tone ?? 'neutral'}>{look ? `Teste: ${look.text.toLowerCase().replace('whatsapp', 'WhatsApp')}` : 'Enviando o teste'}</Status>
      {data?.error && data.status !== 'sent' && data.error !== recipient.problem && <span className="text-soft">{data.error}</span>}
    </p>
  )
}

function Person({ recipient, state, onEdit }: { recipient: Recipient; state: ChannelState | undefined; onEdit: () => void }) {
  const client = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const now = useNow()
  const names = useCameraNames()
  const { icon: Icon, label } = channels[recipient.channel]
  const look = situation(recipient, state, now)
  const paused = recipient.paused_until !== null && Date.parse(recipient.paused_until) > now
  const url = `/notifications/recipients/${recipient.id}`
  const refresh = () => void client.invalidateQueries({ queryKey: RECIPIENTS })
  const failed = (error: unknown) => toast(errorMessage(error), 'critical')
  const test = useMutation({ mutationFn: () => api.post<SentMessage>(`${url}/test`), onError: failed })
  const pause = useMutation({ mutationFn: (minutes: number) => api.put<Recipient>(`${url}/pause`, { minutes }), onSuccess: refresh, onError: failed })
  const remove = useMutation({
    mutationFn: () => api.delete(url),
    onSuccess: () => {
      refresh()
      toast('Destinatário excluído')
    },
    onError: failed,
  })
  const ask = async () => {
    const yes = await confirm({
      title: `Excluir ${recipient.name}?`,
      body: 'Esta pessoa deixa de receber alertas. O registro do que já foi enviado continua.',
      confirm: 'Excluir',
      danger: true,
    })
    if (yes) remove.mutate()
  }
  const working = recipient.enabled && state?.enabled && state.has_token
  return (
    <li data-recipient={recipient.name} className="flex flex-wrap items-start gap-x-3 gap-y-2 py-4">
      <Icon aria-label={label} className="mt-0.5 size-5 shrink-0 text-soft" />
      <div className="min-w-0 flex-1 basis-52">
        <h3 className="leading-snug font-semibold break-words">{recipient.name}</h3>
        <p className="text-sm text-soft">{choices(recipient, names)}</p>
        <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-sm">
          <Status tone={look.tone}>{look.text}</Status>
          <span className="text-soft">{recipient.last_sent_at ? `última mensagem ${ago(recipient.last_sent_at, now)}` : 'nenhuma mensagem ainda'}</span>
        </p>
        {recipient.enabled && recipient.problem && <p className="mt-0.5 text-sm break-words text-soft">{recipient.problem}</p>}
        {test.data && <TestResult recipient={recipient} id={test.data.id} />}
      </div>
      <div className="-mr-2 -ml-3 flex flex-wrap items-center gap-1 sm:ml-0">
        {working && (
          <Button small variant="ghost" icon={MailCheck} busy={test.isPending} aria-label={`Enviar um teste para ${recipient.name}`} onClick={() => test.mutate()}>
            Testar
          </Button>
        )}
        {working && (
          <Button
            small
            variant="ghost"
            icon={paused ? BellRing : BellOff}
            busy={pause.isPending}
            aria-label={paused ? `Voltar a avisar ${recipient.name}` : `Silenciar ${recipient.name} por 1 hora`}
            onClick={() => pause.mutate(paused ? 0 : 60)}
          >
            {paused ? 'Voltar a avisar' : 'Silenciar 1 h'}
          </Button>
        )}
        <IconButton label={`Editar ${recipient.name}`} icon={Pencil} onClick={onEdit} />
        <IconButton label={`Excluir ${recipient.name}`} icon={Trash2} onClick={() => void ask()} />
      </div>
    </li>
  )
}

function People({ states, people }: { states: ChannelState[]; people: Recipient[] }) {
  const [editing, setEditing] = useState<Recipient | 'new' | null>(null)
  const ready = states.find((state) => state.enabled && state.has_token)
  const add = (
    <Button variant={people.length ? 'secondary' : 'primary'} icon={Plus} onClick={() => setEditing('new')}>
      Acrescentar
    </Button>
  )
  return (
    <Panel title="Quem recebe" description="Cada pessoa, ou grupo, escolhe o que quer saber e em que horários." actions={people.length > 0 && add}>
      {people.length === 0 ? (
        <Empty icon={BellRing} title="Ninguém recebe alertas no celular" action={ready && add}>
          {ready ? 'Acrescente a primeira pessoa e envie um teste.' : 'Conecte o Telegram ou o WhatsApp para começar. O Telegram é gratuito e mais simples.'}
        </Empty>
      ) : (
        <ul className="-my-4 divide-y divide-line">
          {people.map((person) => (
            <Person key={person.id} recipient={person} state={states.find((state) => state.channel === person.channel)} onEdit={() => setEditing(person)} />
          ))}
        </ul>
      )}
      <RecipientDialog
        open={editing !== null}
        recipient={editing === 'new' ? undefined : (editing ?? undefined)}
        channel={ready?.channel ?? CHANNELS[0]!}
        onClose={() => setEditing(null)}
      />
    </Panel>
  )
}

// ---------------------------------------------------------------- registro e ajustes

const filters = [
  { value: '', label: 'Todas' },
  { value: 'failed', label: 'As que não saíram' },
  { value: 'waiting', label: 'As que estão na fila' },
]

function Sent({ people }: { people: Recipient[] }) {
  const [status, setStatus] = useState('')
  const [person, setPerson] = useState('')
  return (
    <Panel title="Mensagens">
      <div className="mb-5 grid gap-3 sm:grid-cols-2">
        <SelectField label="Mostrar" value={status} onChange={(event) => setStatus(event.target.value)}>
          {filters.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </SelectField>
        <SelectField label="Para" value={person} onChange={(event) => setPerson(event.target.value)}>
          <option value="">Qualquer pessoa</option>
          {people.map(({ id, name }) => (
            <option key={id} value={id}>
              {name}
            </option>
          ))}
        </SelectField>
      </div>
      <Messages
        filters={{ status: status || undefined, recipient_id: person || undefined }}
        empty={<p className="py-4 text-center text-soft">{status || person ? 'Nenhuma mensagem assim.' : 'Nenhuma mensagem foi enviada ainda.'}</p>}
      />
    </Panel>
  )
}

type Counted = Exclude<keyof AlertSettings, 'panel_url'>
type Draft = Record<keyof AlertSettings, string>
const toDraft = (saved: AlertSettings) => Object.fromEntries(Object.entries(saved).map(([key, value]) => [key, String(value)])) as Draft
const fromDraft = ({ panel_url, ...counted }: Draft) =>
  ({ panel_url, ...Object.fromEntries(Object.entries(counted).map(([key, value]) => [key, Number(value)])) }) as AlertSettings

function General({ saved, save }: { saved: AlertSettings; save: ReturnType<typeof useSettings<AlertSettings>>['save'] }) {
  const toast = useToast()
  const errors = useFormErrors()
  const [draft, setDraft] = useState(() => toDraft(saved))
  const change = (key: keyof Draft, value: string) => setDraft((old) => ({ ...old, [key]: value }))
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate(fromDraft(draft), {
      onSuccess: (value) => {
        setDraft(toDraft(value))
        toast('Configurações salvas')
      },
      onError: errors.capture,
    })
  }
  const count = (key: Counted, label: string, hint: string, min: number, max: number) => (
    <TextField
      label={label}
      hint={hint}
      type="number"
      inputMode="numeric"
      required
      min={min}
      max={max}
      value={draft[key]}
      error={errors.fields[key]}
      onChange={(event) => change(key, event.target.value)}
    />
  )
  const here = window.location.origin
  return (
    <Panel title="Regras para todos">
      <form onSubmit={submit} className="grid gap-5">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        <div className="min-w-0">
          <TextField
            label="Endereço do painel"
            hint="Vira o atalho “Abrir no painel” nas mensagens. Precisa funcionar no celular de quem recebe. Em branco, as mensagens vão sem ele."
            inputMode="url"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={255}
            placeholder="https://192.168.1.20"
            value={draft.panel_url}
            error={errors.fields.panel_url}
            onChange={(event) => change('panel_url', event.target.value)}
          />
          {draft.panel_url !== here && (
            <Button small variant="ghost" className="mt-1 -ml-3 max-w-full" onClick={() => change('panel_url', here)}>
              <span className="truncate">Usar o endereço desta página, {here}</span>
            </Button>
          )}
        </div>
        <div className="grid gap-x-4 gap-y-5 sm:grid-cols-2">
          {count('repeat_minutes', 'Repetir enquanto continuar (minutos)', 'A espera dobra a cada repetição. Zero avisa uma vez só.', 0, 240)}
          {count('offline_minutes', 'Câmera sem imagem por (minutos)', 'Só avisa depois desse tempo. Quedas de segundos são comuns.', 1, 120)}
          {count('most_per_hour', 'Máximo por hora para cada pessoa', 'Passando disso, só os críticos continuam chegando. Zero tira o limite.', 0, 500)}
          {count('history_days', 'Guardar o registro por (dias)', 'Depois disso, as mensagens antigas saem da lista acima.', 7, 3650)}
        </div>
        <div>
          <Button type="submit" variant="primary" busy={save.isPending}>
            Salvar
          </Button>
        </div>
      </form>
    </Panel>
  )
}

function Settings() {
  const { query, save } = useSettings<AlertSettings>('alerts')
  if (query.error) return <LoadError error={query.error} retry={() => void query.refetch()} />
  return query.data ? <General saved={query.data} save={save} /> : <Loading />
}

/** Alertas no celular: por onde saem, quem recebe e o que já foi enviado. */
export function AlertsSection() {
  const can = useCan()
  const states = useChannels()
  const people = useRecipients()
  const error = states.error ?? people.error
  if (error && !(states.data && people.data))
    return (
      <LoadError
        error={error}
        retry={() => {
          void states.refetch()
          void people.refetch()
        }}
      />
    )
  if (!states.data || !people.data) return <Loading />
  return (
    <div className="grid gap-4">
      {states.data.some(({ status }) => status.simulation) && (
        <Notice tone="attention" title="Ambiente de testes">
          As mensagens vão para servidores simulados, e não para o Telegram e o WhatsApp de verdade.
        </Notice>
      )}
      <Channels states={states.data} />
      <People states={states.data} people={people.data} />
      <Sent people={people.data} />
      {can('settings.manage') && <Settings />}
    </div>
  )
}
