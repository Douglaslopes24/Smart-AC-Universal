import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, use, useCallback, useEffect, useMemo, type ReactNode } from 'react'
import { api, ApiError, setCsrf } from './api'
import { setTimezone } from './format'
import type { Me } from './types'

export type Access =
  | { state: 'loading' }
  | { state: 'unreachable'; error: Error; retry: () => void }
  | { state: 'setup' }
  | { state: 'anonymous' }
  | { state: 'signed-in'; me: Me }

interface Session {
  access: Access
  /** Guarda a conta devolvida por entrar, configurar ou recarregar. */
  signedIn: (me: Me) => void
  signedOut: () => void
  reload: () => Promise<unknown>
}

const Context = createContext<Session | null>(null)
const KEY = ['session']

type Loaded = { setup: true } | { me: Me | null }

async function load(): Promise<Loaded> {
  try {
    return { me: remember(await api.get<Me>('/auth/me')) }
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 401) throw error
  }
  const { needs_setup } = await api.get<{ needs_setup: boolean }>('/setup/status')
  return needs_setup ? { setup: true } : { me: null }
}

function remember(me: Me): Me {
  setCsrf(me.csrf)
  setTimezone(me.timezone)
  return me
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient()
  const query = useQuery({ queryKey: KEY, queryFn: load, staleTime: Infinity, retry: 2, refetchOnWindowFocus: false })

  const signedIn = useCallback(
    (me: Me) => {
      client.setQueryData<Loaded>(KEY, { me: remember(me) })
    },
    [client],
  )
  const signedOut = useCallback(() => {
    setCsrf('')
    client.removeQueries({ predicate: (q) => q.queryKey[0] !== KEY[0] })
    client.setQueryData<Loaded>(KEY, { me: null })
  }, [client])

  // Qualquer resposta 401 em uma tela aberta significa que a sessão acabou.
  useEffect(() => {
    const expired = (error: unknown) => error instanceof ApiError && error.status === 401
    const stop = client.getQueryCache().subscribe((event) => {
      if (event.type === 'updated' && event.query.queryKey[0] !== KEY[0] && expired(event.query.state.error)) signedOut()
    })
    return stop
  }, [client, signedOut])

  const { data, error, refetch } = query
  const value = useMemo<Session>(() => {
    let access: Access = { state: 'loading' }
    if (data) access = 'setup' in data ? { state: 'setup' } : data.me ? { state: 'signed-in', me: data.me } : { state: 'anonymous' }
    else if (error) access = { state: 'unreachable', error, retry: () => void refetch() }
    return { access, signedIn, signedOut, reload: () => refetch() }
  }, [data, error, refetch, signedIn, signedOut])

  return <Context value={value}>{children}</Context>
}

export function useSession(): Session {
  const value = use(Context)
  if (!value) throw new Error('useSession fora de SessionProvider')
  return value
}

/** Conta de quem está usando. Só pode ser chamado nas telas internas. */
export function useMe(): Me {
  const { access } = useSession()
  if (access.state !== 'signed-in') throw new Error('Tela interna sem sessão')
  return access.me
}

export function useCan(): (permission: string) => boolean {
  const me = useMe()
  return useCallback((permission) => me.permissions.includes(permission), [me])
}
