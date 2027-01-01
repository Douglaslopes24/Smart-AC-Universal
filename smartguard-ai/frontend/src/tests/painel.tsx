/** O painel inteiro diante de um servidor de mentira, para os testes de tela. */

import { render } from '@testing-library/react'
import { beforeEach, vi } from 'vitest'
import type { Camera, Incident, Me } from '@/lib/types'

export const me: Me = {
  user: {
    id: 'u1', username: 'dono', full_name: 'Dona Lúcia', role: 'admin', is_active: true,
    must_change_password: false, created_at: '2026-01-01T00:00:00Z', last_login_at: null,
  },
  permissions: ['system.view', 'audit.view', 'settings.manage', 'users.manage'],
  csrf: 'token-de-teste',
  site_name: 'Sítio Boa Vista',
  timezone: 'America/Sao_Paulo',
}

export const camera = {
  id: 'c1', name: 'Quintal', environment_id: null, enabled: true, is_simulation: false, has_sub: false, channel: null,
  manufacturer: null, model: null, streams: { main: { codec: 'h264', width: 1000, height: 500, fps: 10, kbps: 900, audio: false, reorder: false } },
  status: { status: 'online', since: '2026-01-01T00:00:00Z', reason: null },
} as unknown as Camera

/** Um incidente de alguns minutos atrás, com a conta fechada. */
export const incident = (changes: Partial<Incident> = {}): Incident => {
  const at = new Date(Date.now() - 5 * 60_000).toISOString()
  return {
    id: 'i1', theme: 'people', title: 'Entrada em área restrita: Jardim', started_at: at, ended_at: at, open: false, score: 50, level: 'suspect',
    stage: 'confirmed', notify: true, events: 1, camera_ids: ['c1'], sources: [{ kind: 'camera', id: 'c1', name: 'Quintal' }], environment_name: null,
    is_simulation: false, keep_until: null, review: 'pending', note: null, reviewer: null, reviewed_at: null, lead: null,
    reasons: [
      { key: 'intrusion', points: 35, text: 'Entrada em área restrita em “Jardim”' },
      { key: 'level', points: 15, text: 'Completa o mínimo do nível Suspeito, escolhido para “Jardim”' },
    ],
    ...changes,
  }
}

type Answer = [number, unknown]
/** Resposta a uma chamada. Recebe o que foi enviado e o endereço com os filtros. */
export type Handler = (init: RequestInit | undefined, url: URL) => Answer

export class FakeSocket {
  static readonly CLOSED = 3
  readyState = 1
  onopen?: () => void
  onmessage?: (event: { data: string }) => void
  onclose?: (event: { code: number }) => void
  constructor(readonly url: string) {
    fake.sockets.push(this)
    queueMicrotask(() => this.onopen?.())
  }
  send() {}
  close() {}
}

export const fake = {
  routes: {} as Record<string, Handler>,
  sockets: [] as FakeSocket[],
  /** Tudo o que o painel mandou mudar, na ordem. */
  sent: [] as { call: string; body: unknown }[],
}

/** Resposta pronta, sempre a mesma. */
export const reply = (body: unknown, status = 200): Handler => () => [status, body]

/** Liga o servidor de mentira antes de cada teste do arquivo. */
export function usePanelServer() {
  beforeEach(() => {
    fake.routes = {}
    fake.sockets = []
    fake.sent = []
    localStorage.clear()
    vi.resetModules()
    history.replaceState(null, '', '/')
    vi.stubGlobal('WebSocket', FakeSocket)
    vi.stubGlobal(
      'fetch',
      vi.fn(async (address: string, init?: RequestInit) => {
        const url = new URL(address, 'http://painel')
        const call = `${init?.method ?? 'GET'} ${url.pathname}`
        if (init?.method && init.method !== 'GET') fake.sent.push({ call, body: init.body ? JSON.parse(String(init.body)) : undefined })
        const handler = fake.routes[call]
        const [status, body] = handler ? handler(init, url) : [404, { error: { code: 'not_found', message: `Sem rota de teste: ${call}` } }]
        return new Response(status === 204 ? null : JSON.stringify(body), { status })
      }),
    )
  })
}

/** Abre o painel de verdade em um endereço. */
export async function openPanel(path = '/') {
  history.replaceState(null, '', path)
  const { App } = await import('@/App')
  return render(<App />)
}

/** O que o servidor avisa na hora a todos os painéis abertos. */
export function tell(type: string, data: unknown) {
  for (const socket of fake.sockets) socket.onmessage?.({ data: JSON.stringify({ type, data }) })
}
