import { useQuery } from '@tanstack/react-query'
import { ArrowRight, CircleDot } from 'lucide-react'
import { Link } from 'react-router-dom'
import { DurationField, ScheduleField } from '@/components/time-fields'
import { Checkbox, Choices, Notice, SelectField, Switch, TextField } from '@/components/ui'
import { api } from '@/lib/api'
import { levels, LEVELS } from '@/lib/behavior'
import { cx } from '@/lib/cx'
import { groupOf, groups } from '@/lib/detection'
import { HAZARDS, hazards, isHazard } from '@/lib/environment'
import { useCan } from '@/lib/session'
import type { CameraDetection, Level, ObjectGroup, ZoneDraft, ZoneKind, ZoneObject } from '@/lib/types'
import { isLine, ZONE_KINDS, zoneKinds } from '@/lib/zones'

const sensitivities: { value: ZoneDraft['sensitivity']; label: string; hint: string }[] = [
  { value: 'low', label: 'Baixa', hint: 'Espera mais antes de avisar. Menos enganos.' },
  { value: 'normal', label: 'Normal', hint: 'Serve para a maioria dos lugares.' },
  { value: 'high', label: 'Alta', hint: 'Avisa mais cedo, com mais enganos.' },
]
const sides: { value: 'both' | 'ab' | 'ba'; label: string; hint?: string }[] = [
  { value: 'both', label: 'Nenhum', hint: 'Avisa nos dois sentidos.' },
  { value: 'ab', label: 'De A para B', hint: 'Avisa só de B para A.' },
  { value: 'ba', label: 'De B para A', hint: 'Avisa só de A para B.' },
]

/** Linhas de cima para baixo, como na tela. ``null`` é o meio: qualquer direção. */
const compass = [225, 270, 315, 180, null, 0, 135, 90, 45]
const compassNames: Record<number, string> = {
  0: 'para a direita',
  45: 'para a direita, vindo para a câmera',
  90: 'vindo para a câmera',
  135: 'para a esquerda, vindo para a câmera',
  180: 'para a esquerda',
  225: 'para a esquerda, afastando-se da câmera',
  270: 'afastando-se da câmera',
  315: 'para a direita, afastando-se da câmera',
}

/** Oito direções bastam: só conta como contrário quem anda quase no sentido oposto. */
function Compass({ value, onChange, hint }: { value: number | null; onChange: (value: number | null) => void; hint: string }) {
  const current = value === null ? null : (Math.round(value / 45) * 45) % 360
  return (
    <fieldset>
      <legend className="mb-1.5 text-sm font-medium">Direção permitida</legend>
      <div className="flex items-center gap-4">
        <div className="grid w-fit shrink-0 grid-cols-3 gap-1">
          {compass.map((degrees) => (
            <button
              key={String(degrees)}
              type="button"
              aria-pressed={current === degrees}
              aria-label={degrees === null ? 'Qualquer direção' : `Só ${compassNames[degrees]}`}
              title={degrees === null ? 'Qualquer direção' : `Só ${compassNames[degrees]}`}
              onClick={() => onChange(degrees)}
              className={cx(
                'grid size-11 place-items-center rounded-field border',
                current === degrees ? 'border-lens bg-lens-wash text-ink' : 'border-line text-soft hover:border-faint hover:text-ink',
              )}
            >
              {degrees === null ? <CircleDot aria-hidden className="size-5" /> : <ArrowRight aria-hidden className="size-5" style={{ transform: `rotate(${degrees}deg)` }} />}
            </button>
          ))}
        </div>
        <p className="text-sm text-soft">{current === null ? hint : `Só ${compassNames[current]}. Avisa quando alguém anda ao contrário.`}</p>
      </div>
    </fieldset>
  )
}

/** Uma zona só enxerga o que a câmera procura. Sem este aviso, ela ficaria calada sem explicação. */
function Unseen({ cameraId, objects }: { cameraId: string; objects: ZoneObject[] }) {
  const can = useCan()
  const { data } = useQuery({
    queryKey: ['camera-options', cameraId, 'detection'],
    queryFn: () => api.get<CameraDetection>(`/cameras/${cameraId}/options/detection`),
    enabled: can('cameras.manage'),
  })
  const unseen = data?.enabled ? objects.filter((item): item is ObjectGroup => !isHazard(item) && !data.objects.includes(item)) : []
  if (!unseen.length) return null
  return (
    <p className="text-sm text-attention">
      Esta câmera não procura {unseen.map((item) => groupOf(item).label.toLowerCase()).join(', ')}.{' '}
      <Link to={`/configuracoes/cameras/${cameraId}`} className="font-medium underline underline-offset-4">
        Mudar o que ela procura
      </Link>
    </p>
  )
}

const limitText: Partial<Record<ZoneKind, string>> = {
  access: 'Avisar quando alguém ficar ali mais de',
  dwell: 'Avisar quando alguém ficar mais de',
}

/** Ajustes de uma zona. Só aparece o que tem efeito no tipo dela. */
export function ZoneForm({
  cameraId,
  value,
  errors,
  onChange,
}: {
  cameraId: string
  value: ZoneDraft
  errors: Record<string, string>
  onChange: (changes: Partial<ZoneDraft>) => void
}) {
  const { kind } = value
  const ignored = kind === 'ignore'
  const area = !isLine(kind) && !ignored
  const items: { key: ZoneObject; label: string }[] = [...groups, ...(ignored ? HAZARDS.map((key) => ({ key, label: hazards[key].label })) : [])]
  const toggle = (key: ZoneObject, on: boolean) =>
    onChange({ objects: items.map((item) => item.key).filter((item) => (item === key ? on : value.objects.includes(item))) })
  // Fogo, fumaça e água só podem ser ignorados. Ao trocar de tipo, eles saem da lista junto com as opções.
  const changeKind = (next: ZoneKind) =>
    onChange({ kind: next, ...(next !== 'ignore' && { objects: value.objects.filter((item) => !isHazard(item)) }) })
  return (
    <div className="grid gap-5">
      <TextField
        label="Nome"
        hint="Como você chama este lugar. Aparece nos avisos."
        placeholder={`Exemplo: ${zoneKinds[kind].example}`}
        required
        maxLength={80}
        value={value.name}
        error={errors.name}
        onChange={(event) => onChange({ name: event.target.value })}
      />
      {isLine(kind) ? (
        <p className="text-sm text-soft">{zoneKinds.line.what}</p>
      ) : (
        <SelectField label="Tipo" hint={zoneKinds[kind].what} value={kind} error={errors.kind} onChange={(event) => changeKind(event.target.value as ZoneKind)}>
          {ZONE_KINDS.filter((item) => !isLine(item)).map((item) => (
            <option key={item} value={item}>
              {zoneKinds[item].label}
            </option>
          ))}
        </SelectField>
      )}
      {ignored && (
        <Notice tone="info" title="O que for marcado abaixo não é visto nesta área">
          Quem sai dela aparece como alguém que acabou de chegar. Deixe um espaço entre ela e as linhas virtuais. Desenhe com folga: quem
          está atrás de um carro ou de um muro parece mais longe do que está.
        </Notice>
      )}

      <fieldset>
        <legend className="mb-1 text-sm font-medium">{ignored ? 'O que ignorar' : 'O que observar'}</legend>
        <div className="grid grid-cols-2 gap-x-3">
          {items.map(({ key, label }) => (
            <Checkbox key={key} label={label} checked={value.objects.includes(key)} onChange={(event) => toggle(key, event.target.checked)} />
          ))}
        </div>
        {value.objects.length === 0 ? (
          <p role="alert" className="text-sm text-critical">
            Escolha pelo menos um item.
          </p>
        ) : (
          <>
            {ignored && <p className="text-sm text-soft">Marque fogo para um fogão ou uma lareira, e água para uma piscina.</p>}
            {!ignored && <Unseen cameraId={cameraId} objects={value.objects} />}
            {(kind === 'access' || kind === 'watch' || kind === 'dwell') && !value.objects.includes('vehicle') && (
              <p className="text-sm text-soft">Com veículos, avisa também quando um deles chega e para aqui.</p>
            )}
          </>
        )}
      </fieldset>

      {isLine(kind) && (
        <Choices
          stacked
          legend="Sentido permitido"
          value={value.side ?? 'both'}
          onChange={(side) => onChange({ side: side === 'both' ? null : side })}
          items={sides}
        />
      )}
      {area && (
        <>
          <DurationField
            key={kind}
            label={limitText[kind] ?? 'Tempo máximo de permanência'}
            hint={kind === 'dwell' ? undefined : 'Em branco, não há limite.'}
            placeholder="Sem limite"
            required={kind === 'dwell'}
            min={5}
            max={86_400}
            value={value.max_seconds}
            error={errors.max_seconds}
            onChange={(max_seconds) => onChange({ max_seconds })}
          />
          <Compass
            value={value.heading}
            onChange={(heading) => onChange({ heading })}
            hint={kind === 'exit' ? 'Qualquer uma. Avisa quando alguém entra por aqui.' : 'Qualquer uma. Escolha uma seta para avisar quem anda ao contrário.'}
          />
        </>
      )}
      <ScheduleField
        legend="Quando vale"
        hint={ignored ? undefined : 'Fora do horário, ninguém conta como dentro da zona.'}
        error={errors.schedules}
        value={value.schedules}
        onChange={(schedules) => onChange({ schedules })}
      />
      {!ignored && (
        <>
          <Choices stacked legend="Sensibilidade" value={value.sensitivity} onChange={(sensitivity) => onChange({ sensitivity })} items={sensitivities} />
          <SelectField label="Nível de risco" hint={levels[value.level].hint} value={value.level} onChange={(event) => onChange({ level: event.target.value as Level })}>
            {LEVELS.map((level) => (
              <option key={level} value={level}>
                {levels[level].label}
              </option>
            ))}
          </SelectField>
          <Switch
            label="Avisar"
            hint="Mostra um aviso no painel na hora. Desligado, só fica no histórico."
            checked={value.notify}
            onChange={(notify) => onChange({ notify })}
          />
        </>
      )}
      <Switch label="Zona ativa" hint="Desativada, ela fica guardada e não faz nada." checked={value.enabled} onChange={(enabled) => onChange({ enabled })} />
    </div>
  )
}
