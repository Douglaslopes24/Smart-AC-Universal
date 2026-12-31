import { ArrowLeft } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Button, Notice, SelectField, TextField } from '@/components/ui'
import { api, ApiError } from '@/lib/api'
import { cx } from '@/lib/cx'
import { useSession } from '@/lib/session'
import { timezones, suggestedTimezone } from '@/lib/timezones'
import type { Me } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { EntryLayout } from '../auth/EntryLayout'
import { PASSWORD_HINT } from '../auth/PasswordForm'

const steps = ['Código', 'Local', 'Administrador'] as const
const stepOfField: Record<string, number> = { setup_code: 0, site_name: 1, timezone: 1 }

export function SetupPage() {
  const { signedIn, reload } = useSession()
  const errors = useFormErrors()
  const [step, setStep] = useState(0)
  const [busy, setBusy] = useState(false)
  const [values, setValues] = useState({
    setup_code: '',
    site_name: '',
    timezone: suggestedTimezone(),
    full_name: '',
    username: '',
    password: '',
    repeat: '',
  })
  const form = useRef<HTMLFormElement>(null)

  useEffect(() => {
    form.current?.querySelector<HTMLElement>('input, select')?.focus()
  }, [step])

  const field = (name: keyof typeof values) => ({
    name,
    value: values[name],
    required: true,
    error: errors.fields[name],
    onChange: (event: { target: { value: string } }) => {
      setValues((current) => ({ ...current, [name]: event.target.value }))
      errors.clearField(name)
    },
  })

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (step < steps.length - 1) {
      setStep(step + 1)
      return
    }
    if (values.password !== values.repeat) {
      errors.set({ repeat: 'As duas senhas precisam ser iguais.' })
      return
    }
    setBusy(true)
    errors.clear()
    try {
      const { repeat: _, ...body } = values
      signedIn(await api.post<Me>('/setup', body))
    } catch (error) {
      setBusy(false)
      errors.capture(error)
      if (error instanceof ApiError) {
        if (error.code === 'already_configured') void reload()
        const wrong = Object.keys(error.fields)[0]
        if (wrong) setStep(stepOfField[wrong] ?? 2)
      }
    }
  }

  return (
    <EntryLayout title="Primeiro acesso">
      <ol className="mb-6 flex gap-2" aria-label="Etapas">
        {steps.map((name, index) => (
          <li key={name} aria-current={index === step ? 'step' : undefined} className="flex-1">
            <span className={cx('block h-1 rounded-full', index <= step ? 'bg-lens' : 'bg-line')} />
            <span className={cx('mt-1.5 block text-sm', index === step ? 'font-semibold' : 'text-soft')}>{name}</span>
          </li>
        ))}
      </ol>
      <form ref={form} onSubmit={submit} className="grid gap-4">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        {step === 0 && (
          <TextField
            label="Código de configuração"
            autoComplete="off"
            autoCapitalize="characters"
            spellCheck={false}
            hint={
              <>
                O instalador mostra este código no final. Para ver de novo, execute no servidor, dentro da pasta do SmartGuard:{' '}
                <code className="mt-1 block overflow-x-auto rounded-field bg-panel px-2 py-1 text-ink">docker compose exec api python -m backend.cli setup-code</code>
              </>
            }
            {...field('setup_code')}
          />
        )}
        {step === 1 && (
          <>
            <TextField label="Nome do local" placeholder="Ex.: Casa da praia" maxLength={80} hint="Aparece no painel e nos alertas." {...field('site_name')} />
            <SelectField label="Fuso horário" hint="Usado nas gravações, nas agendas e nos alertas." {...field('timezone')}>
              {timezones().map((zone) => (
                <option key={zone} value={zone}>
                  {zone.replaceAll('_', ' ')}
                </option>
              ))}
            </SelectField>
          </>
        )}
        {step === 2 && (
          <>
            <TextField label="Seu nome" autoComplete="name" maxLength={120} {...field('full_name')} />
            <TextField
              label="Usuário"
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              hint="Letras minúsculas, números, ponto, hífen ou sublinhado."
              {...field('username')}
            />
            <TextField label="Senha" type="password" autoComplete="new-password" {...field('password')} hint={PASSWORD_HINT} />
            <TextField label="Repita a senha" type="password" autoComplete="new-password" {...field('repeat')} />
          </>
        )}
        <div className="mt-2 flex gap-2">
          {step > 0 && (
            <Button icon={ArrowLeft} onClick={() => setStep(step - 1)} disabled={busy}>
              Voltar
            </Button>
          )}
          <Button type="submit" variant="primary" busy={busy} className="flex-1">
            {step === steps.length - 1 ? 'Criar administrador' : 'Continuar'}
          </Button>
        </div>
      </form>
    </EntryLayout>
  )
}
