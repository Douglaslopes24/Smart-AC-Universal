import { useSession } from '@/lib/session'
import { EntryLayout } from './EntryLayout'
import { PasswordForm } from './PasswordForm'

export function ForcedPasswordPage() {
  const { reload } = useSession()
  return (
    <EntryLayout title="Crie a sua senha" description="Você entrou com uma senha provisória. Escolha uma que só você conheça para continuar.">
      <PasswordForm onDone={() => void reload()} submitLabel="Salvar e continuar" />
    </EntryLayout>
  )
}
