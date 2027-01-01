import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { DurationField, ScheduleField } from '@/components/time-fields'
import { Button, Checkbox, LoadError, Loading, Notice, Panel, SelectField, Switch, TextField, useToast } from '@/components/ui'
import { api } from '@/lib/api'
import { levels, LEVELS, useBehaviorRules } from '@/lib/behavior'
import { length } from '@/lib/format'
import { useCan } from '@/lib/session'
import type { BehaviorRule, BehaviorSettings, Camera, CameraBehavior, Level } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { useSettings } from '@/lib/use-settings'

type Draft = Omit<CameraBehavior, 'pacing_turns'> & { pacing_turns: string }
const toDraft = (value: CameraBehavior): Draft => ({ ...value, pacing_turns: value.pacing_turns?.toString() ?? '' })

function Form({ camera, saved, defaults, rules }: { camera: Camera; saved: CameraBehavior; defaults: BehaviorSettings; rules: BehaviorRule[] }) {
  const client = useQueryClient()
  const toast = useToast()
  const errors = useFormErrors()
  const [draft, setDraft] = useState(() => toDraft(saved))
  const change = (values: Partial<Draft>) => setDraft((old) => ({ ...old, ...values }))
  const save = useMutation({
    mutationFn: () =>
      api.put<CameraBehavior>(`/cameras/${camera.id}/options/behavior`, {
        ...draft,
        pacing_turns: draft.pacing_turns.trim() === '' ? null : Number(draft.pacing_turns),
      }),
    onSuccess: (value) => {
      client.setQueryData(['camera-options', camera.id, 'behavior'], value)
      setDraft(toDraft(value))
      toast('Comportamento atualizado')
    },
    onError: errors.capture,
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate()
  }
  const on = (key: string) => !draft.off.includes(key)
  return (
    <form onSubmit={submit} className="grid gap-5">
      {errors.message && <Notice tone="critical" title={errors.message} />}
      <Switch
        label="Observar a imagem inteira"
        hint="Percebe parada longa, vai e vem e repetições em qualquer lugar. Desligado, só as zonas contam."
        checked={draft.enabled}
        onChange={(enabled) => change({ enabled })}
      />
      {draft.enabled && (
        <>
          <fieldset>
            <legend className="mb-1 text-sm font-medium">O que observar</legend>
            <div className="grid gap-x-4 sm:grid-cols-2">
              {rules
                .filter((rule) => rule.by_camera)
                .map(({ key, label, description, experimental }) => (
                  <Checkbox
                    key={key}
                    label={experimental ? `${label} (experimental)` : label}
                    hint={description}
                    checked={on(key)}
                    onChange={(event) => change({ off: event.target.checked ? draft.off.filter((item) => item !== key) : [...draft.off, key] })}
                  />
                ))}
            </div>
          </fieldset>
          <div className="grid gap-4 sm:grid-cols-2">
            {on('standing') && (
              <DurationField
                label="Parada no mesmo lugar por"
                hint="Em branco, vale o padrão do sistema."
                placeholder={`Padrão: ${length(defaults.standing_seconds)}`}
                min={10}
                max={7200}
                value={draft.standing_seconds}
                error={errors.fields.standing_seconds}
                onChange={(standing_seconds) => change({ standing_seconds })}
              />
            )}
            {on('pacing') && (
              <TextField
                label="Vai e vem: quantas voltas"
                hint="Em branco, vale o padrão do sistema."
                type="number"
                inputMode="numeric"
                min={2}
                max={20}
                value={draft.pacing_turns}
                placeholder={`Padrão: ${defaults.pacing_turns}`}
                error={errors.fields.pacing_turns}
                onChange={(event) => change({ pacing_turns: event.target.value })}
              />
            )}
          </div>
          <ScheduleField
            legend="Quando observar"
            hint="Em um lugar movimentado durante o dia, escolha só o horário em que isso interessa. As zonas têm os próprios horários."
            error={errors.fields.schedules}
            value={draft.schedules}
            onChange={(schedules) => change({ schedules })}
          />
          <SelectField
            label="Nível de risco"
            hint={levels[draft.level].hint}
            value={draft.level}
            error={errors.fields.level}
            onChange={(event) => change({ level: event.target.value as Level })}
            className="sm:max-w-sm"
          >
            {LEVELS.map((level) => (
              <option key={level} value={level}>
                {levels[level].label}
              </option>
            ))}
          </SelectField>
          <Switch
            label="Avisar"
            hint="Mostra um aviso no painel na hora. Desligado, só fica no histórico."
            checked={draft.notify}
            onChange={(notify) => change({ notify })}
          />
        </>
      )}
      <div className="flex justify-end">
        <Button type="submit" variant="primary" busy={save.isPending}>
          Salvar comportamento
        </Button>
      </div>
    </form>
  )
}

/** O que observar em uma câmera fora das zonas. */
export function BehaviorPanel({ camera }: { camera: Camera }) {
  const can = useCan()
  const rules = useBehaviorRules()
  const defaults = useSettings<BehaviorSettings>('behavior').query
  const options = useQuery({
    queryKey: ['camera-options', camera.id, 'behavior'],
    queryFn: () => api.get<CameraBehavior>(`/cameras/${camera.id}/options/behavior`),
  })
  const error = options.error ?? defaults.error ?? rules.error
  return (
    <Panel
      title="Comportamento"
      actions={
        can('zones.manage') && (
          <Link to={`/cameras/${camera.id}/zonas`} className="font-medium text-lens underline underline-offset-4">
            Zonas desta câmera
          </Link>
        )
      }
    >
      {error ? (
        <LoadError
          error={error}
          retry={() => {
            void options.refetch()
            void defaults.refetch()
            void rules.refetch()
          }}
        />
      ) : options.data && defaults.data && rules.data ? (
        <Form key={camera.id} camera={camera} saved={options.data} defaults={defaults.data} rules={rules.data} />
      ) : (
        <Loading />
      )}
    </Panel>
  )
}
