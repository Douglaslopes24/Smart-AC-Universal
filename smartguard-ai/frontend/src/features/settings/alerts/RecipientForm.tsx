import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ChevronDown } from 'lucide-react'
import { useId, useState, type FormEvent, type ReactNode } from 'react'
import { ScheduleField } from '@/components/time-fields'
import { Button, Checkbox, Choices, Dialog, DialogActions, Notice, SelectField, Switch, TextField, useToast } from '@/components/ui'
import { channels, CHANNELS, RECIPIENTS, topics, TOPICS, useChannels } from '@/lib/alerts'
import { api } from '@/lib/api'
import { levels, LEVELS, useBehaviorRules } from '@/lib/behavior'
import { useCameras } from '@/lib/cameras'
import { themes, THEMES } from '@/lib/incidents'
import type { Channel, Level, Recipient, RecipientDraft } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { connections } from '../connection-look'
import { ChatPicker } from './ChatPicker'

const blank = (channel: Channel): RecipientDraft => ({
  name: '', channel, address: '', enabled: true, min_level: 'suspect', off: [], camera_ids: [], schedules: [], always_critical: true,
  system: [...TOPICS], photo: true, video: true, can_answer: true,
})
const fromSaved = ({ id: _, paused_until: __, problem: ___, last_sent_at: ____, ...draft }: Recipient): RecipientDraft => draft

const toggled = <T,>(list: T[], item: T, on: boolean) => (on ? [...list, item] : list.filter((other) => other !== item))

function Group({ legend, children }: { legend: string; children: ReactNode }) {
  return (
    <fieldset className="grid min-w-0 gap-4 border-t border-line pt-5">
      <legend className="float-left mb-1 w-full text-lg font-semibold">{legend}</legend>
      {children}
    </fieldset>
  )
}

/** Uma lista comprida que quase ninguém precisa mudar. Fechada, diz como está. */
function Folded({ title, summary, children }: { title: string; summary: string; children: ReactNode }) {
  return (
    <details className="group rounded-field border border-line">
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-3 px-3 py-2 [&::-webkit-details-marker]:hidden">
        <span className="min-w-0 flex-1">
          <span className="block text-[0.95rem]">{title}</span>
          <span className="block text-sm text-soft">{summary}</span>
        </span>
        <ChevronDown aria-hidden className="size-5 shrink-0 text-soft transition-transform group-open:rotate-180" />
      </summary>
      <div className="border-t border-line p-3">{children}</div>
    </details>
  )
}

function Rules({ off, onChange }: { off: string[]; onChange: (off: string[]) => void }) {
  const { data } = useBehaviorRules()
  const summary = off.length === 0 ? 'Todos' : off.length === 1 ? 'Todos, menos 1' : `Todos, menos ${off.length}`
  return (
    <Folded title="Tipos de acontecimento" summary={summary}>
      <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2">
        {THEMES.map((theme) => (
          <fieldset key={theme} className={theme === 'people' ? 'sm:row-span-2' : undefined}>
            <legend className="text-sm font-semibold">{themes[theme].label}</legend>
            {data
              ?.filter((rule) => rule.theme === theme)
              .map(({ key, label }) => (
                <Checkbox key={key} label={label} checked={!off.includes(key)} onChange={(event) => onChange(toggled(off, key, !event.target.checked))} />
              ))}
          </fieldset>
        ))}
      </div>
    </Folded>
  )
}

const choice = 'flex min-h-11 items-center gap-2.5 text-[0.95rem]'

function Cameras({ value, all, error, onAll, onChange }: {
  value: string[]
  all: boolean
  error?: string
  onAll: (all: boolean) => void
  onChange: (value: string[]) => void
}) {
  const name = useId()
  const { data } = useCameras()
  return (
    <fieldset className="grid min-w-0 content-start gap-1">
      <legend className="text-sm font-medium">Câmeras</legend>
      <div className="flex flex-wrap gap-x-5">
        <label className={choice}>
          <input type="radio" name={name} checked={all} onChange={() => onAll(true)} className="size-5 accent-lens" />
          Todas
        </label>
        <label className={choice}>
          <input type="radio" name={name} checked={!all} onChange={() => onAll(false)} className="size-5 accent-lens" />
          Só as escolhidas
        </label>
      </div>
      {all ? (
        <p className="text-sm text-soft">Inclui as que você cadastrar depois.</p>
      ) : (
        <div className="grid max-h-60 gap-x-6 overflow-y-auto rounded-field border border-line px-3 py-1 sm:grid-cols-2">
          {data?.map((camera) => (
            <Checkbox
              key={camera.id}
              label={camera.name}
              checked={value.includes(camera.id)}
              onChange={(event) => onChange(toggled(value, camera.id, event.target.checked))}
            />
          ))}
        </div>
      )}
      {error && <p className="text-sm text-critical">{error}</p>}
    </fieldset>
  )
}

function Form({ recipient, start, onDone }: { recipient?: Recipient; start: RecipientDraft; onDone: () => void }) {
  const client = useQueryClient()
  const toast = useToast()
  const errors = useFormErrors()
  const states = useChannels().data
  const [draft, setDraft] = useState(start)
  const [allCameras, setAllCameras] = useState(start.camera_ids.length === 0)
  // Preenchido com o nome da conversa até a pessoa escrever outro.
  const [named, setNamed] = useState(Boolean(start.name))
  const change = (values: Partial<RecipientDraft>) => setDraft((old) => ({ ...old, ...values }))
  const { label } = channels[draft.channel]
  const telegram = draft.channel === 'telegram'
  const save = useMutation({
    mutationFn: () => {
      const body = { ...draft, camera_ids: allCameras ? [] : draft.camera_ids }
      return recipient ? api.put<Recipient>(`/notifications/recipients/${recipient.id}`, body) : api.post<Recipient>('/notifications/recipients', body)
    },
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: RECIPIENTS })
      toast(recipient ? 'Destinatário atualizado' : 'Destinatário cadastrado')
      onDone()
    },
    onError: errors.capture,
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    const missing: Record<string, string> = {}
    if (!draft.address.trim()) missing.address = telegram ? 'Escolha a conversa que vai receber.' : 'Informe o número.'
    if (!allCameras && !draft.camera_ids.length) missing.camera_ids = 'Escolha pelo menos uma câmera.'
    if (Object.keys(missing).length) errors.set(missing)
    else save.mutate()
  }
  return (
    <form onSubmit={submit} noValidate={false} className="grid gap-5">
      {errors.message && <Notice tone="critical" title={errors.message} />}
      <Choices
        legend="Por onde recebe"
        value={draft.channel}
        onChange={(channel) => {
          // O endereço de um aplicativo não serve no outro.
          change({ channel, address: channel === start.channel ? start.address : '' })
          errors.clear()
        }}
        items={CHANNELS.map((channel) => {
          const state = states?.find((item) => item.channel === channel)
          return { value: channel, label: channels[channel].label, hint: state && (state.has_token ? connections[state.status.state].label : 'Ainda não configurado') }
        })}
      />
      {telegram ? (
        <ChatPicker
          value={draft.address}
          current={recipient?.channel === 'telegram' ? recipient.name : undefined}
          error={errors.fields.address}
          channel={states?.find((item) => item.channel === 'telegram')}
          onPick={(chat) => {
            errors.clearField('address')
            // Em um grupo, qualquer pessoa poderia tocar nos botões. Quem quiser isso liga depois.
            change({ address: chat.id, can_answer: !chat.group, ...(!named && { name: chat.name.slice(0, 80) }) })
          }}
          onType={(address) => change({ address })}
        />
      ) : (
        <TextField
          label="Número do WhatsApp"
          hint="Com o código do país. Exemplo: +55 11 99999-0000"
          type="tel"
          autoComplete="off"
          maxLength={40}
          value={draft.address}
          error={errors.fields.address}
          onChange={(event) => change({ address: event.target.value })}
          className="sm:max-w-sm"
        />
      )}
      <TextField
        label="Nome"
        hint="Aparece no registro e quando a pessoa confere um alerta."
        required
        maxLength={80}
        value={draft.name}
        error={errors.fields.name}
        onChange={(event) => {
          setNamed(true)
          change({ name: event.target.value })
        }}
        className="sm:max-w-sm"
      />

      <Group legend="O que avisar">
        <SelectField
          label="Incidentes a partir de"
          hint={levels[draft.min_level].hint}
          value={draft.min_level}
          error={errors.fields.min_level}
          onChange={(event) => change({ min_level: event.target.value as Level })}
          className="sm:max-w-sm"
        >
          {LEVELS.map((level) => (
            <option key={level} value={level}>
              {levels[level].label}
              {level === 'info' && ', ou seja, tudo'}
            </option>
          ))}
        </SelectField>
        <Cameras
          value={draft.camera_ids}
          all={allCameras}
          error={errors.fields.camera_ids}
          onAll={(all) => {
            setAllCameras(all)
            errors.clearField('camera_ids')
          }}
          onChange={(camera_ids) => change({ camera_ids })}
        />
        <Rules off={draft.off} onChange={(off) => change({ off })} />
        <fieldset>
          <legend className="text-sm font-medium">Problemas do próprio sistema</legend>
          <div className="grid gap-x-6 sm:grid-cols-3">
            {TOPICS.map((topic) => (
              <Checkbox
                key={topic}
                {...topics[topic]}
                checked={draft.system.includes(topic)}
                onChange={(event) => change({ system: toggled(draft.system, topic, event.target.checked) })}
              />
            ))}
          </div>
        </fieldset>
      </Group>

      <Group legend="Quando avisar">
        <ScheduleField
          legend="Horários"
          hint="Fogo, fumaça e gás avisam a qualquer hora."
          error={errors.fields.schedules}
          value={draft.schedules}
          onChange={(schedules) => change({ schedules })}
        />
        {draft.schedules.length > 0 && (
          <Switch
            label="Incidentes críticos a qualquer hora"
            hint="Uma invasão avisa mesmo fora desses horários."
            checked={draft.always_critical}
            onChange={(always_critical) => change({ always_critical })}
          />
        )}
      </Group>

      <Group legend="Como avisar">
        <Switch label="Mandar a foto" hint="Com um contorno em volta do que foi visto." checked={draft.photo} onChange={(photo) => change({ photo })} />
        <Switch label="Mandar o vídeo" hint="Chega depois do alerta, quando o momento termina de ser gravado." checked={draft.video} onChange={(video) => change({ video })} />
        {telegram && (
          <Switch
            label="Pode responder pelo Telegram"
            hint="Botões para dizer se aconteceu de verdade e para silenciar por uma hora. Em um grupo, valem para todos que estão nele."
            checked={draft.can_answer}
            onChange={(can_answer) => change({ can_answer })}
          />
        )}
        <p className="text-sm text-soft">As fotos e os vídeos saem da sua rede e passam pelos servidores do {label}.</p>
        {recipient && (
          <Switch label="Receber alertas" hint="Desligado, a pessoa fica no cadastro sem receber nada." checked={draft.enabled} onChange={(enabled) => change({ enabled })} />
        )}
      </Group>
      <DialogActions>
        <Button onClick={onDone}>Cancelar</Button>
        <Button type="submit" variant="primary" busy={save.isPending}>
          {recipient ? 'Salvar' : 'Cadastrar'}
        </Button>
      </DialogActions>
    </form>
  )
}

/** Cadastra quem recebe os alertas, ou muda o que a pessoa escolheu. */
export function RecipientDialog({ recipient, open, channel, onClose }: {
  recipient?: Recipient
  open: boolean
  /** O aplicativo já escolhido em um cadastro novo. */
  channel: Channel
  onClose: () => void
}) {
  return (
    <Dialog open={open} onClose={onClose} wide title={recipient ? `Editar ${recipient.name}` : 'Acrescentar quem recebe'}>
      <Form key={recipient?.id ?? 'new'} recipient={recipient} start={recipient ? fromSaved(recipient) : blank(channel)} onDone={onClose} />
    </Dialog>
  )
}
