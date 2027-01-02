import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { DurationField } from '@/components/time-fields'
import { Button, LoadError, Loading, Notice, Panel, SelectField, TextField, useToast } from '@/components/ui'
import { ExperimentalBadge, ruleIcon } from '@/features/behavior/event-look'
import { levels, LEVELS, useBehaviorRules } from '@/lib/behavior'
import { number } from '@/lib/format'
import type { BehaviorSettings, Level } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { useSettings } from '@/lib/use-settings'

type Counted = 'pacing_turns' | 'approaches' | 'repeated' | 'areas' | 'cameras' | 'history_days'
type Draft = Omit<BehaviorSettings, Counted | 'running_speed'> & Record<Counted, string> & { speed: string }

const kmh = (speed: number) => String(Math.round(speed * 36) / 10)
const toDraft = ({ running_speed, ...rest }: BehaviorSettings): Draft => ({
  ...rest,
  speed: kmh(running_speed),
  pacing_turns: String(rest.pacing_turns),
  approaches: String(rest.approaches),
  repeated: String(rest.repeated),
  areas: String(rest.areas),
  cameras: String(rest.cameras),
  history_days: String(rest.history_days),
})
const fromDraft = ({ speed, ...rest }: Draft, saved: BehaviorSettings): BehaviorSettings => ({
  ...rest,
  // Ida e volta entre km/h e m/s perderia um pouco a cada gravação.
  running_speed: speed === kmh(saved.running_speed) ? saved.running_speed : Math.round((Number(speed) / 3.6) * 100) / 100,
  pacing_turns: Number(rest.pacing_turns),
  approaches: Number(rest.approaches),
  repeated: Number(rest.repeated),
  areas: Number(rest.areas),
  cameras: Number(rest.cameras),
  history_days: Number(rest.history_days),
})

function Form({ saved, save }: { saved: BehaviorSettings; save: ReturnType<typeof useSettings<BehaviorSettings>>['save'] }) {
  const toast = useToast()
  const errors = useFormErrors()
  const [draft, setDraft] = useState(() => toDraft(saved))
  const change = (values: Partial<Draft>) => setDraft({ ...draft, ...values })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate(fromDraft(draft, saved), {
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
      onChange={(event) => change({ [key]: event.target.value })}
    />
  )
  return (
    <Panel title="A partir de quanto avisar" description="Valem para todas as câmeras. Parada e vai e vem também podem mudar em cada câmera.">
      <form onSubmit={submit} className="grid gap-5">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        <div className="grid gap-x-4 gap-y-5 sm:grid-cols-2">
          <DurationField
            label="Parada no mesmo lugar por"
            hint="Uma zona de acesso ou de permanência usa o limite dela."
            required
            min={10}
            max={7200}
            value={draft.standing_seconds}
            error={errors.fields.standing_seconds}
            onChange={(seconds) => change({ standing_seconds: seconds ?? 0 })}
          />
          {count('pacing_turns', 'Vai e vem: quantas voltas', 'Mudanças de direção no mesmo lugar, em até 5 minutos.', 2, 20)}
          {count('approaches', 'Aproximações da mesma zona', 'Quantas vezes a mesma pessoa chega perto e se afasta, em até 15 minutos.', 2, 20)}
          {count('areas', 'Zonas diferentes visitadas', 'Quantas zonas alguém percorre, voltando a alguma, em até 10 minutos.', 2, 20)}
          {count('cameras', 'Câmeras diferentes percorridas', 'Quantas câmeras alguém percorre, voltando a alguma. Só conta se não havia mais ninguém à vista.', 2, 20)}
          <DurationField
            label="Percorrer as câmeras em até"
            hint="Quem leva mais tempo do que isso não conta."
            required
            min={60}
            max={3600}
            value={draft.cameras_minutes * 60}
            error={errors.fields.cameras_minutes}
            onChange={(seconds) => change({ cameras_minutes: Math.round((seconds ?? 0) / 60) })}
          />
          {count('repeated', 'Passagens pela mesma zona', 'Conta quem volta com roupa parecida. Pode não ser a mesma pessoa.', 2, 20)}
          <DurationField
            label="Lembrar das passagens por"
            hint="As cores das roupas são esquecidas depois disso. Rostos nunca são analisados."
            required
            min={120}
            max={7200}
            value={draft.repeated_minutes * 60}
            error={errors.fields.repeated_minutes}
            onChange={(seconds) => change({ repeated_minutes: Math.round((seconds ?? 0) / 60) })}
          />
          <TextField
            label="Corrida a partir de (km/h)"
            hint="Andar depressa fica perto de 7. A velocidade medida pela câmera é aproximada."
            type="number"
            inputMode="decimal"
            required
            min={5.4}
            max={28.8}
            step={0.1}
            value={draft.speed}
            error={errors.fields.running_speed}
            onChange={(event) => change({ speed: event.target.value })}
          />
          <SelectField
            label="Guardar o vídeo"
            hint="O momento é separado da gravação, com o antes e o depois."
            value={draft.clip_level}
            error={errors.fields.clip_level}
            onChange={(event) => change({ clip_level: event.target.value as Level })}
          >
            {LEVELS.map((level, index) => (
              <option key={level} value={level}>
                {index === 0 ? 'De todos os acontecimentos' : index === LEVELS.length - 1 ? 'Só dos críticos' : `A partir do nível ${levels[level].label}`}
              </option>
            ))}
          </SelectField>
          {count('history_days', 'Guardar os acontecimentos por (dias)', 'Os vídeos têm prazo próprio, em Armazenamento.', 1, 3650)}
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

function Known() {
  const { data, error, refetch } = useBehaviorRules()
  if (error) return <LoadError error={error} retry={() => void refetch()} />
  if (!data) return <Loading />
  const known = data.filter((rule) => rule.family === 'behavior')
  return (
    <Panel title={`O que o sistema procura: ${number(known.length)} comportamentos`}>
      <ul className="-my-1 grid gap-x-8 sm:grid-cols-2">
        {known.map((rule) => {
          const Icon = ruleIcon(rule.key)
          return (
            <li key={rule.key} className="flex items-start gap-3 py-2.5">
              <Icon aria-hidden className="mt-0.5 size-5 shrink-0 text-soft" />
              <div>
                <p className="flex flex-wrap items-center gap-2 font-semibold">
                  {rule.label}
                  {rule.experimental && <ExperimentalBadge />}
                </p>
                <p className="text-sm text-soft">{rule.description}</p>
              </div>
            </li>
          )
        })}
      </ul>
      <p className="mt-3 border-t border-line pt-3 text-sm text-soft">
        Nenhum deles diz quem a pessoa é ou o que ela pretende. Quem olha a imagem decide.
      </p>
    </Panel>
  )
}

export function BehaviorSection() {
  const { query, save } = useSettings<BehaviorSettings>('behavior')
  if (query.error) return <LoadError error={query.error} retry={() => void query.refetch()} />
  if (!query.data) return <Loading />
  return (
    <div className="grid gap-4">
      <Notice
        tone="info"
        title="Cada lugar tem as próprias regras"
        action={
          <Link to="/configuracoes/zonas" className="font-medium text-lens underline underline-offset-4">
            Abrir as zonas
          </Link>
        }
      >
        Onde ninguém deve entrar, que muro vigiar e quanto tempo alguém pode ficar se dizem nas zonas de cada câmera.
      </Notice>
      <Form saved={query.data} save={save} />
      <Known />
    </div>
  )
}
