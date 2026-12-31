import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Me } from '@/lib/types'

const me: Me = {
  user: {
    id: 'u1', username: 'dono', full_name: 'Dona Lúcia', role: 'admin', is_active: true,
    must_change_password: false, created_at: '2026-01-01T00:00:00Z', last_login_at: null,
  },
  permissions: ['system.view', 'audit.view', 'settings.manage', 'users.manage'],
  csrf: 'token-de-teste',
  site_name: 'Sítio Boa Vista',
  timezone: 'America/Sao_Paulo',
}

type Handler = (init?: RequestInit) => [number, unknown]
let routes: Record<string, Handler>
let sockets: FakeSocket[]

class FakeSocket {
  static readonly CLOSED = 3
  readyState = 1
  onopen?: () => void
  onmessage?: (event: { data: string }) => void
  onclose?: (event: { code: number }) => void
  constructor(readonly url: string) {
    sockets.push(this)
    queueMicrotask(() => this.onopen?.())
  }
  close() {}
}

beforeEach(() => {
  sockets = []
  routes = {}
  vi.resetModules()
  history.replaceState(null, '', '/')
  vi.stubGlobal('WebSocket', FakeSocket)
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const handler = routes[`${init?.method ?? 'GET'} ${url.split('?')[0]}`]
      const [status, body] = handler ? handler(init) : [404, { error: { code: 'not_found', message: `Sem rota de teste: ${url}` } }]
      return new Response(status === 204 ? null : JSON.stringify(body), { status })
    }),
  )
})

const open = async () => {
  const { App } = await import('@/App')
  render(<App />)
}
const denied: Handler = () => [401, { error: { code: 'unauthenticated', message: 'Entre para continuar.' } }]

describe('entrada', () => {
  it('leva ao primeiro acesso quando não há usuários e volta à etapa do campo recusado', async () => {
    routes['GET /api/v1/auth/me'] = denied
    routes['GET /api/v1/setup/status'] = () => [200, { needs_setup: true }]
    routes['POST /api/v1/setup'] = () => [403, { error: { code: 'wrong_setup_code', message: 'Código incorreto.', fields: { setup_code: 'Código incorreto.' } } }]
    await open()
    fireEvent.change(await screen.findByLabelText('Código de configuração'), { target: { value: 'AAAA' } })
    fireEvent.click(screen.getByText('Continuar'))
    fireEvent.change(screen.getByLabelText('Nome do local'), { target: { value: 'Casa' } })
    fireEvent.click(screen.getByText('Continuar'))
    fireEvent.change(screen.getByLabelText('Seu nome'), { target: { value: 'Ana' } })
    fireEvent.change(screen.getByLabelText('Usuário'), { target: { value: 'ana' } })
    fireEvent.change(screen.getByLabelText('Senha'), { target: { value: 'uma frase longa' } })
    fireEvent.change(screen.getByLabelText('Repita a senha'), { target: { value: 'outra coisa' } })
    fireEvent.click(screen.getByText('Criar administrador'))
    expect(await screen.findByText('As duas senhas precisam ser iguais.')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Repita a senha'), { target: { value: 'uma frase longa' } })
    fireEvent.click(screen.getByText('Criar administrador'))
    expect(await screen.findByText('Código incorreto.')).toBeTruthy()
    expect(screen.getByLabelText('Código de configuração')).toBeTruthy()

    // Com o código certo, a mesma tela dá lugar ao painel.
    routes['POST /api/v1/setup'] = () => [201, me]
    fireEvent.click(screen.getByText('Continuar'))
    fireEvent.click(screen.getByText('Continuar'))
    fireEvent.click(screen.getByText('Criar administrador'))
    expect(await screen.findByRole('heading', { name: 'Painel' })).toBeTruthy()
  })

  it('mostra o erro de senha e envia a sessão por cookie, sem guardar nada no navegador', async () => {
    routes['GET /api/v1/auth/me'] = denied
    routes['GET /api/v1/setup/status'] = () => [200, { needs_setup: false }]
    routes['POST /api/v1/auth/login'] = () => [401, { error: { code: 'wrong_credentials', message: 'Usuário ou senha incorretos.' } }]
    await open()
    fireEvent.change(await screen.findByLabelText('Usuário'), { target: { value: 'dono' } })
    fireEvent.change(screen.getByLabelText('Senha'), { target: { value: 'errada' } })
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))
    expect(await screen.findByText('Usuário ou senha incorretos.')).toBeTruthy()
    expect(JSON.stringify(localStorage)).not.toContain('errada')
  })
})

describe('painel', () => {
  const metrics = (cpu: number) => ({
    ts: new Date().toISOString(),
    cpu: { percent: cpu, cores: 8, load1: 1, temperature: null },
    memory: { total: 16 * 1024 ** 3, used: 8 * 1024 ** 3, percent: 50 },
    disk: { path: '/data', total: 4e12, used: 1e12, free: 3e12, percent: 25 },
    network: null,
    gpus: [],
    uptime_seconds: 7200,
  })
  beforeEach(() => {
    routes['GET /api/v1/auth/me'] = () => [200, me]
    routes['GET /api/v1/system/metrics/history'] = () => [200, []]
    routes['GET /api/v1/system/overview'] = () => [
      200,
      {
        version: '0.1.0',
        metrics: metrics(12),
        services: [{ name: 'go2rtc', label: 'Central de vídeo', status: 'offline', since: new Date().toISOString(), version: null }],
      },
    ]
  })

  it('mostra medições reais, atualiza pelo tempo real e avisa serviço parado', async () => {
    await open()
    expect(await screen.findByText('12%')).toBeTruthy()
    expect(screen.getByText('Não há')).toBeTruthy()
    expect(screen.getByText('1 fora do ar')).toBeTruthy()
    await waitFor(() => expect(sockets).toHaveLength(1))
    sockets[0]!.onmessage?.({ data: JSON.stringify({ type: 'system.metrics', data: metrics(73) }) })
    expect(await screen.findByText('73%')).toBeTruthy()
  })

  it('esconde do visualizador o que ele não pode usar', async () => {
    routes['GET /api/v1/auth/me'] = () => [200, { ...me, permissions: ['live.view', 'incidents.view', 'system.view'] }]
    await open()
    await screen.findByText('12%')
    expect(screen.queryByText('Configurações')).toBeNull()
    expect(screen.queryByText('Sistema')).toBeNull()
  })

  it('envia o código de proteção em toda alteração e volta à entrada quando a sessão expira', async () => {
    let sent: string | null = null
    routes['POST /api/v1/auth/logout'] = (init) => {
      sent = new Headers(init?.headers).get('X-CSRF-Token')
      return [204, null]
    }
    await open()
    fireEvent.click((await screen.findAllByText('Sair'))[0]!)
    expect(await screen.findByRole('button', { name: 'Entrar' })).toBeTruthy()
    expect(sent).toBe('token-de-teste')
  })
})
