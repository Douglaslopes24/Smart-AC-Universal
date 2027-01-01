import { useQueryClient } from '@tanstack/react-query'
import { createContext, use, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useSession } from './session'

export type Connection = 'connecting' | 'open' | 'lost'
type Listener = (data: any) => void

interface Realtime {
  connection: Connection
  /** Recebe um tipo de aviso ("system.metrics") ou uma família inteira ("camera."). */
  subscribe: (type: string, listener: Listener) => () => void
  /** Pede as posições de quem está em cena em uma câmera. São muitas por segundo: só vêm para quem está olhando. */
  watch: (cameraId: string) => () => void
}

const Context = createContext<Realtime | null>(null)
const CLOSED_BY_SESSION = 4401

export function RealtimeProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient()
  const { reload } = useSession()
  const [connection, setConnection] = useState<Connection>('connecting')
  const listeners = useRef(new Map<string, Set<Listener>>())
  const watched = useRef(new Map<string, number>())
  const sendWatched = useRef(() => {})

  useEffect(() => {
    let socket: WebSocket | undefined
    sendWatched.current = () => {
      if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ watch: [...watched.current.keys()] }))
    }
    let timer: ReturnType<typeof setTimeout> | undefined
    let attempts = 0
    let stopped = false
    let everOpened = false

    const open = () => {
      const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
      socket = new WebSocket(`${scheme}://${location.host}/api/v1/ws`)
      socket.onopen = () => {
        attempts = 0
        setConnection('open')
        // Avisos perdidos durante a queda são recuperados lendo tudo de novo.
        if (everOpened) void client.invalidateQueries({ predicate: (q) => q.queryKey[0] !== 'session' })
        everOpened = true
        if (watched.current.size) sendWatched.current()
      }
      socket.onmessage = (event) => {
        const message = JSON.parse(event.data)
        if (message.type === 'resync') {
          void client.invalidateQueries({ predicate: (q) => q.queryKey[0] !== 'session' })
          return
        }
        for (const [type, group] of listeners.current)
          if (message.type === type || (type.endsWith('.') && message.type.startsWith(type)))
            for (const listener of group) listener(message.data)
      }
      socket.onclose = (event) => {
        if (stopped) return
        setConnection('lost')
        if (event.code === CLOSED_BY_SESSION) void reload()
        const wait = Math.min(15_000, 500 * 2 ** attempts++) * (0.7 + Math.random() * 0.6)
        timer = setTimeout(open, wait)
      }
    }
    open()
    const resume = () => {
      if (document.visibilityState === 'visible' && socket?.readyState === WebSocket.CLOSED) {
        clearTimeout(timer)
        attempts = 0
        open()
      }
    }
    document.addEventListener('visibilitychange', resume)
    window.addEventListener('online', resume)
    return () => {
      stopped = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', resume)
      window.removeEventListener('online', resume)
      socket?.close()
    }
  }, [client, reload])

  const value = useMemo<Realtime>(
    () => ({
      connection,
      subscribe(type, listener) {
        const group = listeners.current.get(type) ?? new Set()
        group.add(listener)
        listeners.current.set(type, group)
        return () => {
          group.delete(listener)
          if (!group.size) listeners.current.delete(type)
        }
      },
      watch(cameraId) {
        const list = watched.current
        list.set(cameraId, (list.get(cameraId) ?? 0) + 1)
        if (list.get(cameraId) === 1) sendWatched.current()
        return () => {
          const left = (list.get(cameraId) ?? 1) - 1
          if (left) list.set(cameraId, left)
          else {
            list.delete(cameraId)
            sendWatched.current()
          }
        }
      },
    }),
    [connection],
  )
  return <Context value={value}>{children}</Context>
}

export function useRealtime(): Realtime {
  const value = use(Context)
  if (!value) throw new Error('useRealtime fora de RealtimeProvider')
  return value
}

/** Chama ``listener`` a cada aviso do tipo pedido, sempre com a versão atual da função. */
export function useLive<T>(type: string, listener: (data: T) => void): void {
  const { subscribe } = useRealtime()
  const latest = useRef(listener)
  useEffect(() => {
    latest.current = listener
  })
  useEffect(() => subscribe(type, (data) => latest.current(data)), [subscribe, type])
}
