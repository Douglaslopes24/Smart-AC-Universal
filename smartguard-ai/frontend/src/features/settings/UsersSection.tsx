import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { KeyRound, Pencil, Trash2, UserPlus } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import {
  Button,
  Dialog,
  DialogActions,
  IconButton,
  LoadError,
  Loading,
  Notice,
  Panel,
  SelectField,
  Status,
  Switch,
  TextField,
  useConfirm,
  useToast,
} from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import { dateTime } from '@/lib/format'
import { useMe } from '@/lib/session'
import type { Role, User } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { PASSWORD_HINT } from '../auth/PasswordForm'

const roles: { value: Role; label: string; hint: string }[] = [
  { value: 'admin', label: 'Administrador', hint: 'Acesso completo, inclusive usuários e configurações.' },
  { value: 'operator', label: 'Operador', hint: 'Vê câmeras e gravações, trata incidentes e ajusta zonas.' },
  { value: 'viewer', label: 'Visualizador', hint: 'Só acompanha câmeras ao vivo e incidentes.' },
]
const roleLabel = (role: Role) => roles.find((item) => item.value === role)?.label ?? role

function UserDialog({ user, onClose }: { user: User | 'new' | null; onClose: () => void }) {
  const client = useQueryClient()
  const toast = useToast()
  const errors = useFormErrors()
  const editing = user && user !== 'new' ? user : null
  const [role, setRole] = useState<Role>(editing?.role ?? 'viewer')
  const [active, setActive] = useState(editing?.is_active ?? true)
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      editing ? api.patch<User>(`/users/${editing.id}`, body) : api.post<User>('/users', body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['users'] })
      toast(editing ? 'Usuário atualizado' : 'Usuário criado')
      onClose()
    },
    onError: errors.capture,
  })
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    errors.clear()
    const form = new FormData(event.currentTarget)
    save.mutate(
      editing
        ? { full_name: form.get('full_name'), role, is_active: active }
        : { full_name: form.get('full_name'), username: form.get('username'), password: form.get('password'), role },
    )
  }
  return (
    <Dialog open={user !== null} onClose={onClose} title={editing ? 'Editar usuário' : 'Novo usuário'}>
      <form onSubmit={submit} className="grid gap-4">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        <TextField label="Nome" name="full_name" defaultValue={editing?.full_name} required maxLength={120} error={errors.fields.full_name} />
        {!editing && (
          <>
            <TextField label="Usuário" name="username" autoComplete="off" autoCapitalize="none" required hint="Usado para entrar no painel." error={errors.fields.username} />
            <TextField
              label="Senha provisória"
              name="password"
              type="text"
              autoComplete="off"
              required
              hint={`${PASSWORD_HINT} Será trocada no primeiro acesso.`}
              error={errors.fields.password}
            />
          </>
        )}
        <SelectField
          label="Perfil"
          value={role}
          hint={roles.find((item) => item.value === role)?.hint}
          error={errors.fields.role}
          onChange={(event) => setRole(event.target.value as Role)}
        >
          {roles.map((item) => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </SelectField>
        {editing && <Switch label="Pode entrar no sistema" checked={active} onChange={setActive} />}
        <DialogActions>
          <Button onClick={onClose}>Cancelar</Button>
          <Button type="submit" variant="primary" busy={save.isPending}>
            {editing ? 'Salvar' : 'Criar usuário'}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}

export function UsersSection() {
  const me = useMe()
  const client = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const [editing, setEditing] = useState<User | 'new' | null>(null)
  const [temporary, setTemporary] = useState<{ user: User; password: string } | null>(null)
  const { data, error, refetch } = useQuery({ queryKey: ['users'], queryFn: () => api.get<User[]>('/users') })

  const act = async (work: () => Promise<void>) => {
    try {
      await work()
    } catch (problem) {
      toast(errorMessage(problem), 'critical')
    }
  }
  const remove = (user: User) =>
    act(async () => {
      const yes = await confirm({
        title: `Excluir ${user.full_name}?`,
        body: 'A pessoa perde o acesso na hora. O que ela fez continua registrado na auditoria.',
        confirm: 'Excluir',
        danger: true,
      })
      if (!yes) return
      await api.delete(`/users/${user.id}`)
      void client.invalidateQueries({ queryKey: ['users'] })
      toast('Usuário excluído')
    })
  const reset = (user: User) =>
    act(async () => {
      const yes = await confirm({
        title: `Criar senha provisória para ${user.full_name}?`,
        body: 'A senha atual deixa de funcionar e as sessões abertas são encerradas.',
        confirm: 'Criar senha',
      })
      if (!yes) return
      const { password } = await api.post<{ password: string }>(`/users/${user.id}/reset-password`)
      setTemporary({ user, password })
    })

  return (
    <Panel
      title="Usuários"
      description="Cada pessoa com a sua conta. Assim a auditoria mostra quem fez o quê."
      actions={
        <Button variant="primary" icon={UserPlus} onClick={() => setEditing('new')}>
          Novo usuário
        </Button>
      }
    >
      {error && <LoadError error={error} retry={() => void refetch()} />}
      {!data && !error && <Loading />}
      <ul className="divide-y divide-line">
        {data?.map((user) => (
          <li key={user.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3">
            <div className="min-w-0 flex-1 basis-52">
              <p className="font-medium">
                {user.full_name}
                {user.id === me.user.id && <span className="text-soft"> (você)</span>}
              </p>
              <p className="text-sm text-soft">
                {user.username}, {roleLabel(user.role).toLowerCase()}
              </p>
            </div>
            <div className="basis-48 text-sm">
              {user.is_active ? <Status tone="ok">Ativo</Status> : <Status tone="neutral">Bloqueado</Status>}
              <p className="text-soft">{user.last_login_at ? `Entrou em ${dateTime(user.last_login_at)}` : 'Nunca entrou'}</p>
            </div>
            <div className="-mr-2 ml-auto flex">
              <IconButton label={`Editar ${user.full_name}`} icon={Pencil} onClick={() => setEditing(user)} />
              {user.id !== me.user.id && (
                <>
                  <IconButton label={`Criar senha provisória para ${user.full_name}`} icon={KeyRound} onClick={() => void reset(user)} />
                  <IconButton label={`Excluir ${user.full_name}`} icon={Trash2} onClick={() => void remove(user)} />
                </>
              )}
            </div>
          </li>
        ))}
      </ul>
      <UserDialog key={editing === 'new' ? 'new' : editing?.id} user={editing} onClose={() => setEditing(null)} />
      <Dialog
        open={temporary !== null}
        onClose={() => setTemporary(null)}
        title="Senha provisória criada"
        description={`Entregue a ${temporary?.user.full_name}. Ela não será mostrada de novo.`}
      >
        <p className="rounded-field bg-deep p-4 text-center text-xl font-semibold tracking-wide break-all select-all">{temporary?.password}</p>
        <DialogActions>
          <Button variant="primary" onClick={() => setTemporary(null)}>
            Já anotei
          </Button>
        </DialogActions>
      </Dialog>
    </Panel>
  )
}
