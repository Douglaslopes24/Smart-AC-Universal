import { useState, type FormEvent } from 'react'
import { Button, Checkbox, Notice, TextField } from '@/components/ui'
import { api } from '@/lib/api'
import { useSession } from '@/lib/session'
import type { Me } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { EntryLayout } from './EntryLayout'

export function LoginPage() {
  const { signedIn } = useSession()
  const errors = useFormErrors()
  const [busy, setBusy] = useState(false)

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true)
    errors.clear()
    try {
      signedIn(
        await api.post<Me>('/auth/login', {
          username: form.get('username'),
          password: form.get('password'),
          remember: form.has('remember'),
        }),
      )
    } catch (error) {
      errors.capture(error)
      setBusy(false)
    }
  }

  return (
    <EntryLayout title="Entrar">
      <form onSubmit={submit} className="grid gap-4">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        <TextField label="Usuário" name="username" autoComplete="username" autoCapitalize="none" required autoFocus error={errors.fields.username} />
        <TextField label="Senha" name="password" type="password" autoComplete="current-password" required error={errors.fields.password} />
        <Checkbox label="Continuar conectado neste aparelho" name="remember" />
        <Button type="submit" variant="primary" busy={busy}>
          Entrar
        </Button>
        <p className="text-sm text-soft">
          Esqueceu a senha? Um administrador pode criar uma provisória em Configurações, na aba Usuários.
        </p>
      </form>
    </EntryLayout>
  )
}
