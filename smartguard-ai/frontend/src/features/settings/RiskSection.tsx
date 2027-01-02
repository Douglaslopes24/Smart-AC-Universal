import { Plus } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { night, ScheduleRow } from '@/components/time-fields'
import { Button, control, LoadError, Loading, Notice, Panel, SelectField, Status, TextField, useToast } from '@/components/ui'
import { ExperimentalBadge, ruleIcon } from '@/features/behavior/event-look'
import { levels, LEVELS, useBehaviorRules } from '@/lib/behavior'
import { cx } from '@/lib/cx'
import { FLOORS, themes, THEMES } from '@/lib/incidents'
import type { BehaviorRule, RiskPeriod, RiskSettings } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { useSettings } from '@/lib/use-settings'

const MOST_PERIODS = 10

type Counted = 'cameras' | 'people' | 'gap_minutes' | 'keep_days'
type PeriodDraft = Omit<RiskPeriod, 'points'> & { points: string }
type Draft = Record<Counted, string> & { weights: Record<string, string>; periods: PeriodDraft[]; keep_level: RiskSettings['keep_level'] }

const toDraft = (saved: RiskSettings, rules: BehaviorRule[]): Draft => ({
  weights: Object.fromEntries(rules.map(({ key, points }) => [key, String(saved.weights[key] ?? points)])),
  cameras: String(saved.cameras),
  people: String(saved.people),
  periods: saved.periods.map((period) => ({ ...period, points: String(period.points) })),
  gap_minutes: String(saved.gap_minutes),
  keep_level: saved.keep_level,
  keep_days: String(saved.keep_days),
})
const fromDraft = (draft: Draft): RiskSettings => ({
  weights: Object.fromEntries(Object.entries(draft.weights).map(([key, points]) => [key, Number(points)])),
  cameras: Number(draft.cameras),
  people: Number(draft.people),
  periods: draft.periods.map((period) => ({ ...period, points: Number(period.points) })),
  gap_minutes: Number(draft.gap_minutes),
  keep_level: draft.keep_level,
  keep_days: Number(draft.keep_days),
})

function Scale() {
  return (
    <Panel title="Como a nota funciona">
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {LEVELS.map((level, index) => {
          const next = LEVELS[index + 1]
          return (
            <div key={level}>
              <dt>
                <Status tone={levels[level].tone}>{levels[level].label}</Status>
              </dt>
              <dd className="text-lg font-semibold tabular-nums">
                {FLOORS[level]} a {next ? FLOORS[next] - 1 : 100}
              </dd>
            </div>
          )
        })}
      </dl>
      <p className="mt-4 max-w-prose text-sm text-soft">
        Cada tipo de acontecimento soma os pontos dele uma vez por incidente, por mais que se repita. O nível escolhido para uma zona é o
        mínimo: quem entra em uma zona crítica já começa em {FLOORS.critical}. A página do incidente mostra a conta, linha por linha.
      </p>
    </Panel>
  )
}

/** Um número de 0 a 100 ao lado do nome, para listas longas. */
function Weight({ rule, value, error, onChange }: { rule: BehaviorRule; value: string; error?: string; onChange: (value: string) => void }) {
  const Icon = ruleIcon(rule.key)
  const changed = value !== String(rule.points)
  return (
    <li className="flex items-center gap-3 py-1.5">
      <Icon aria-hidden className="size-5 shrink-0 text-soft" />
      <label htmlFor={`peso-${rule.key}`} className="min-w-0 flex-1 text-[0.95rem] leading-snug">
        {rule.label}
        {rule.experimental && (
          <span className="ml-2 inline-block align-middle">
            <ExperimentalBadge />
          </span>
        )}
        {(error ?? changed) && <span className={cx('block text-sm', error ? 'text-critical' : 'text-soft')}>{error ?? `Inicial: ${rule.points}`}</span>}
      </label>
      <div className="w-20 shrink-0">
        <input
          id={`peso-${rule.key}`}
          type="number"
          inputMode="numeric"
          required
          min={0}
          max={100}
          value={value}
          aria-invalid={error ? true : undefined}
          onChange={(event) => onChange(event.target.value)}
          className={cx(control, 'text-right tabular-nums', error ? 'border-critical' : changed ? 'border-lens' : 'border-line')}
        />
      </div>
    </li>
  )
}

function Form({ saved, rules, save }: { saved: RiskSettings; rules: BehaviorRule[]; save: ReturnType<typeof useSettings<RiskSettings>>['save'] }) {
  const toast = useToast()
  const errors = useFormErrors()
  const [draft, setDraft] = useState(() => toDraft(saved, rules))
  const change = (values: Partial<Draft>) => setDraft((old) => ({ ...old, ...values }))
  const changePeriod = (index: number, values: Partial<PeriodDraft>) =>
    change({ periods: draft.periods.map((period, other) => (other === index ? { ...period, ...values } : period)) })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate(fromDraft(draft), {
      onSuccess: (value) => {
        setDraft(toDraft(value, rules))
        toast('Nota de risco salva')
      },
      onError: errors.capture,
    })
  }
  const initial = Object.fromEntries(rules.map(({ key, points }) => [key, String(points)]))
  const touched = rules.some(({ key }) => draft.weights[key] !== initial[key])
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
    <form onSubmit={submit} className="grid gap-4">
      {errors.message && <Notice tone="critical" title={errors.message} />}
      <Panel
        title="Pontos de cada acontecimento"
        description="De 0 a 100. Com zero, o acontecimento fica registrado, mas não abre um incidente."
        actions={
          touched && (
            <Button small onClick={() => change({ weights: initial })}>
              Voltar aos iniciais
            </Button>
          )
        }
      >
        <div className="grid gap-x-10 gap-y-5 md:grid-cols-2 md:grid-rows-[auto_1fr]">
          {THEMES.map((theme) => (
            <section key={theme} className={theme === 'people' ? 'md:row-span-2' : undefined}>
              <h3 className="mb-1 font-semibold">{themes[theme].label}</h3>
              <ul className="divide-y divide-line">
                {rules
                  .filter((rule) => rule.theme === theme)
                  .map((rule) => (
                    <Weight
                      key={rule.key}
                      rule={rule}
                      value={draft.weights[rule.key] ?? ''}
                      error={errors.fields[`weights.${rule.key}`]}
                      onChange={(value) => setDraft((old) => ({ ...old, weights: { ...old.weights, [rule.key]: value } }))}
                    />
                  ))}
              </ul>
            </section>
          ))}
        </div>
      </Panel>

      <Panel title="O que aumenta ou diminui a nota" description="Cada câmera também pode ter o próprio ajuste, na página dela em Câmeras.">
        <div className="grid gap-5">
          <div className="grid gap-x-4 gap-y-5 sm:grid-cols-2">
            {count('cameras', 'Mais de uma câmera percebeu', 'Pontos somados quando o incidente passa por duas câmeras ou mais.', 0, 100)}
            {count('people', 'Mais de uma pessoa ao mesmo tempo', 'Pontos somados quando há duas pessoas ou mais.', 0, 100)}
          </div>
          <fieldset className="grid gap-2">
            <legend className="mb-1 font-medium">Horários</legend>
            <p className="mb-1 max-w-prose text-sm text-soft">
              Valem só para o que as pessoas fazem. Um número negativo diminui a nota, por exemplo no horário de funcionamento de uma loja.
            </p>
            {draft.periods.length > 0 && (
              <ul className="grid gap-3 lg:grid-cols-2">
                {draft.periods.map((period, index) => (
                  <ScheduleRow
                    key={index}
                    number={index + 1}
                    value={period}
                    onChange={(value) => changePeriod(index, value)}
                    onRemove={() => change({ periods: draft.periods.filter((_, other) => other !== index) })}
                    head={
                      <div className="grid grid-cols-[minmax(0,1fr)_6rem] gap-2">
                        <TextField
                          label="Nome"
                          required
                          maxLength={40}
                          value={period.name}
                          error={errors.fields[`periods.${index}.name`]}
                          onChange={(event) => changePeriod(index, { name: event.target.value })}
                        />
                        <TextField
                          label="Pontos"
                          type="number"
                          required
                          min={-50}
                          max={50}
                          value={period.points}
                          error={errors.fields[`periods.${index}.points`]}
                          onChange={(event) => changePeriod(index, { points: event.target.value })}
                        />
                      </div>
                    }
                  />
                ))}
              </ul>
            )}
            {draft.periods.length < MOST_PERIODS && (
              <div>
                <Button small icon={Plus} variant="ghost" onClick={() => change({ periods: [...draft.periods, { ...night, name: '', points: '15' }] })}>
                  Acrescentar um horário
                </Button>
              </div>
            )}
          </fieldset>
        </div>
      </Panel>

      <Panel title="Incidentes">
        <div className="grid gap-x-4 gap-y-5 sm:grid-cols-2">
          {count('gap_minutes', 'Juntar o que acontece em até (minutos)', 'Passado esse tempo sem nada novo no lugar, o incidente termina e o próximo é outro.', 1, 60)}
          <SelectField
            label="Guardar por mais tempo"
            hint="Vale também para o que alguém confirmar. Um alarme falso volta ao prazo normal."
            value={draft.keep_level}
            error={errors.fields.keep_level}
            onChange={(event) => change({ keep_level: event.target.value as RiskSettings['keep_level'] })}
          >
            <option value="critical">Os críticos</option>
            <option value="suspect">Os suspeitos e os críticos</option>
            <option value="never">Só os que alguém confirmar</option>
          </SelectField>
          {count('keep_days', 'Por quantos dias', 'Os vídeos desses incidentes não são apagados antes disso.', 30, 3650)}
        </div>
      </Panel>
      <div>
        <Button type="submit" variant="primary" busy={save.isPending}>
          Salvar
        </Button>
      </div>
    </form>
  )
}

/** Quanto cada coisa pesa na nota de risco, e como os acontecimentos viram incidentes. */
export function RiskSection() {
  const { query, save } = useSettings<RiskSettings>('risk')
  const rules = useBehaviorRules()
  const error = query.error ?? rules.error
  if (error)
    return (
      <LoadError
        error={error}
        retry={() => {
          void query.refetch()
          void rules.refetch()
        }}
      />
    )
  if (!query.data || !rules.data) return <Loading />
  return (
    <div className="grid gap-4">
      <Scale />
      <Form saved={query.data} rules={rules.data} save={save} />
      <p className="text-sm text-soft">
        Mudanças valem para o que acontecer daqui em diante. Os prazos dos outros vídeos ficam em{' '}
        <Link to="/configuracoes/armazenamento" className="font-medium text-lens underline underline-offset-4">
          Armazenamento
        </Link>
        .
      </p>
    </div>
  )
}
