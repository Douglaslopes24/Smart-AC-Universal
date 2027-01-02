import { useQuery, useQueryClient } from '@tanstack/react-query'
import { MonitorSmartphone } from 'lucide-react'
import { Button, LoadError, Loading, PageHeader, Panel, Status, useToast } from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import { dateTime } from '@/lib/format'
import { useMe } from '@/lib/session'
import type { LoginSession } from '@/lib/types'
import { PasswordForm } from '../auth/PasswordForm'
import { describeDevice } from './device'

export function AccountPage() {
  const { user } = useMe()
  const toast = useToast()
  const client = useQueryClient()
  const { data, error, refetch } = useQuery({
    queryKey: ['account', 'sessions'],
    queryFn: () => api.get<LoginSession[]>('/auth/sessions'),
  })
  const end = async (session: LoginSession) => {
    try {
      await api.delete(`/auth/sessions/${session.id}`)
      toast('Sessão encerrada')
    } catch (problem) {
      toast(errorMessage(problem), 'critical')
    }
    void client.invalidateQueries({ queryKey: ['account', 'sessions'] })
  }
  return (
    <>
      <PageHeader title="Minha conta" description={`${user.full_name}, usuário ${user.username}`} />
      <div className="grid items-start gap-5 xl:grid-cols-2">
        <Panel title="Trocar senha" description="As sessões abertas em outros aparelhos são encerradas.">
          <PasswordForm
            onDone={() => {
              toast('Senha trocada')
              void client.invalidateQueries({ queryKey: ['account', 'sessions'] })
            }}
          />
        </Panel>
        <Panel title="Onde você está conectado">
          {error && <LoadError error={error} retry={() => void refetch()} />}
          {!data && !error && <Loading />}
          <ul className="divide-y divide-line">
            {data?.map((session) => (
              <li key={session.id} className="flex items-center gap-3 py-3">
                <MonitorSmartphone aria-hidden className="size-5 shrink-0 text-faint" />
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{describeDevice(session.user_agent)}</p>
                  <p className="text-sm text-soft">
                    {session.ip ?? 'endereço desconhecido'}, visto em {dateTime(session.last_seen_at)}
                  </p>
                </div>
                {session.current ? (
                  <Status tone="ok">Este aparelho</Status>
                ) : (
                  <Button small onClick={() => void end(session)}>
                    Encerrar
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </Panel>
      </div>
    </>
  )
}
