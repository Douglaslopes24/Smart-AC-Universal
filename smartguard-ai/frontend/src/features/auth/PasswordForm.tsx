import { useState, type FormEvent } from 'react'
import { Button, Notice, TextField } from '@/components/ui'
import { api } from '@/lib/api'
import { useFormErrors } from '@/lib/use-form'

export const PASSWORD_HINT = 'Pelo menos 10 caracteres. Uma frase curta funciona bem.'

export function PasswordForm({ onDone, submitLabel = 'Trocar senha' }: { onDone: () => void; submitLabel?: string }) {
  const errors = useFormErrors()
  const [busy, setBusy] = useState(false)

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const node = event.currentTarget
    const form = new FormData(node)
    errors.clear()
    if (form.get('new_password') !== form.get('repeat')) {
      errors.set({ repeat: 'As duas senhas precisam ser iguais.' })
      return
    }
    setBusy(true)
    try {
      await api.post('/auth/password', { current_password: form.get('current_password'), new_password: form.get('new_password') })
      node.reset()
      onDone()
    } catch (error) {
      errors.capture(error)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      {errors.message && <Notice tone="critical" title={errors.message} />}
      <TextField label="Senha atual" name="current_password" type="password" autoComplete="current-password" required error={errors.fields.current_password} />
      <TextField label="Nova senha" name="new_password" type="password" autoComplete="new-password" required hint={PASSWORD_HINT} error={errors.fields.new_password} />
      <TextField label="Repita a nova senha" name="repeat" type="password" autoComplete="new-password" required error={errors.fields.repeat} />
      <div>
        <Button type="submit" variant="primary" busy={busy}>
          {submitLabel}
        </Button>
      </div>
    </form>
  )
}
