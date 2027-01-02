import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { findTroubles, type Situation } from '@/lib/health'
import type { AnalysisStatus, Camera, ChannelState, HomeAssistant, Overview, Recipient, RecordingStatuses, Sensor } from '@/lib/types'
import { camera, fake, incident, me, openPanel, reply, tell, usePanelServer } from './painel'

const everything = () => true
const withStatus = (id: string, name: string, status: string, reason: string | null = null) =>
  ({ ...camera, id, name, status: { status, since: null, reason } }) as Camera
const overview = (...stopped: [string, string][]): Overview => ({
  version: '1', metrics: null,
  services: [
    ...stopped.map(([name, label]) => ({ name, label, status: 'offline' as const, since: '', version: null })),
    { name: 'api', label: 'Servidor do painel', status: 'online', since: '', version: null },
  ],
})
const recording = (states: Record<string, string>) =>
  ({
    cameras: Object.fromEntries(Object.entries(states).map(([id, state]) => [id, { state, detail: 'A câmera não mandou imagem.' }])),
    unknown: { state: 'unknown' },
  }) as unknown as RecordingStatuses
const analysis = (engine: object = {}, cameras: Record<string, object> = {}) =>
  ({ engine: { enabled: true, problem: null, environment: { problem: null }, ...engine }, cameras, unknown: {} }) as unknown as AnalysisStatus
const told = (now: Situation, can = everything) => findTroubles(now, can).map(({ key, tone, title }) => `${key} ${tone}: ${title}`)

describe('o que precisa de alguém', () => {
  it('não inventa problema quando está tudo bem, nem quando ainda não leu nada', () => {
    expect(told({})).toEqual([])
    expect(
      told({
        overview: overview(), cameras: [withStatus('a', 'Portão', 'online')], recording: recording({ a: 'recording' }), storage: null, analysis: analysis(),
        pending: 0, channels: [], recipients: [], sensors: [],
      }),
    ).toEqual([])
  })

  it('conta cada problema uma vez só, pela causa', () => {
    const cameras = [withStatus('a', 'Portão', 'offline', 'A senha mudou.'), withStatus('b', 'Quintal', 'online')]
    // Sem imagem não há gravação: repetir isso só aumentaria a lista.
    expect(told({ overview: overview(), cameras, recording: recording({ a: 'waiting', b: 'recording' }) })).toEqual(['cameras critical: Portão está fora do ar'])
    expect(told({ overview: overview(), cameras, recording: recording({ a: 'waiting', b: 'waiting' }) })).toEqual([
      'cameras critical: Portão está fora do ar', 'recording critical: Quintal não está gravando',
    ])
    expect(told({ overview: overview(['recorder', 'Gravador']), cameras: [cameras[1]!], recording: recording({ b: 'waiting' }) })).toEqual([
      'services critical: Serviço parado: Gravador',
    ])
    const home = { enabled: true, status: { state: 'error', detail: 'O endereço não respondeu.' } } as HomeAssistant
    const sensors = [{ name: 'Fumaça da cozinha', enabled: true, live: { state: 'silent' } }] as unknown as Sensor[]
    expect(told({ home, sensors })).toEqual(['home critical: O Home Assistant está sem conexão'])
    expect(told({ sensors })).toEqual(['sensors attention: O sensor “Fumaça da cozinha” parou de responder'])
  })

  it('põe o urgente na frente e resume quando são muitos', () => {
    const cameras = ['Portão', 'Quintal', 'Garagem', 'Loja', 'Rua'].map((name, index) => withStatus(String(index), name, 'offline'))
    const found = findTroubles({ overview: overview(['notifier', 'Alertas no celular'], ['engine', 'Análise de comportamento']), cameras, pending: 3 }, everything)
    expect(found.map(({ key }) => key)).toEqual(['services', 'cameras', 'incidents'])
    expect(found[0]!.title).toBe('2 serviços parados')
    expect(found[1]!.detail).toBe('Portão, Quintal e mais 3')
    expect(told({ overview: { version: '1', metrics: null, services: [] } })).toEqual(['monitor critical: O monitor do sistema não responde'])
  })

  it('avisa da análise desligada, parada ou atrasada', () => {
    const cameras = [withStatus('a', 'Portão', 'online')]
    expect(told({ cameras, analysis: analysis({ enabled: false }) })).toEqual(['analysis attention: A análise de imagens está desligada'])
    expect(told({ cameras, analysis: analysis({ problem: 'O modelo não abriu.' }) })).toEqual(['analysis critical: A análise de imagens parou'])
    expect(told({ cameras, analysis: analysis({}, { a: { state: 'late' } }) })).toEqual([
      'analysis attention: O servidor não dá conta de analisar todas as imagens',
    ])
  })

  it('avisa quando os alertas não chegam a ninguém', () => {
    const online = [{ channel: 'telegram', enabled: true, status: { state: 'online' } }] as unknown as ChannelState[]
    const broken = [{ channel: 'telegram', enabled: true, status: { state: 'error', detail: 'O token foi trocado.' } }] as unknown as ChannelState[]
    const ana = { name: 'Ana', enabled: true, problem: 'Ana bloqueou o robô.' } as Recipient
    expect(told({ channels: online, recipients: [] })).toEqual(['recipients attention: Ninguém está recebendo os alertas'])
    expect(told({ channels: online, recipients: [ana] })).toEqual(['unreached attention: As mensagens não chegam a Ana'])
    expect(told({ channels: broken, recipients: [{ ...ana, problem: null }] })).toEqual(['telegram critical: O Telegram não está funcionando'])
    // Com o aplicativo desligado, não ter ninguém na lista é uma escolha.
    expect(told({ channels: [{ ...online[0]!, enabled: false }], recipients: [] })).toEqual([])
  })

  it('só oferece o atalho a quem pode abrir a página', () => {
    const now: Situation = { storage: { code: 'stopped', level: 'critical' } as Situation['storage'] }
    expect(findTroubles(now, everything)[0]!.to).toBe('/configuracoes/armazenamento')
    expect(findTroubles(now, () => false)[0]!.to).toBeUndefined()
  })
})

describe('painel inicial', () => {
  usePanelServer()
  const allow = (...permissions: string[]) => {
    fake.routes['GET /api/v1/auth/me'] = reply({ ...me, permissions })
  }
  beforeEach(() => {
    allow('live.view', 'system.view')
    fake.routes['GET /api/v1/system/overview'] = reply(overview())
    fake.routes['GET /api/v1/system/metrics/history'] = reply([])
    fake.routes['GET /api/v1/cameras'] = reply([camera])
    fake.routes['GET /api/v1/recordings/status'] = reply(recording({ c1: 'recording' }))
    fake.routes['GET /api/v1/recordings/storage'] = reply(null)
    fake.routes['GET /api/v1/detection/status'] = reply(analysis())
    fake.routes['GET /api/v1/sensors'] = reply([])
    fake.routes['GET /api/v1/tracks/today'] = reply({ kinds: {}, hours: [], since: '2026-01-01T00:00:00Z' })
    fake.routes['GET /api/v1/zones'] = reply([])
    fake.routes['GET /api/v1/notifications/recipients'] = reply([])
    fake.routes['GET /api/v1/notifications/channels'] = reply([])
    fake.routes['GET /api/v1/incidents'] = reply({ items: [], next: null })
  })

  it('diz em uma linha que está tudo bem, e muda na hora quando algo para', async () => {
    await openPanel()
    const calm = await screen.findByRole('region', { name: 'Situação do sistema' })
    expect(calm.textContent).toBe('Tudo funcionando1 câmera no ar, 1 gravando.')
    await waitFor(() => expect(fake.sockets).toHaveLength(1))
    act(() => tell('system.services', { items: overview(['recorder', 'Gravador']).services }))
    const list = await screen.findByRole('region', { name: 'Precisa de você' })
    const link = within(list).getByRole('link', { name: /Serviço parado: Gravador/ })
    expect(link.getAttribute('href')).toBe('/sistema')
    expect(link.textContent).toContain('As câmeras não estão sendo gravadas.')
  })

  it('não diz que está tudo bem quando uma parte não pôde ser lida', async () => {
    fake.routes['GET /api/v1/detection/status'] = reply({ error: { code: 'x', message: 'Falhou.' } }, 403)
    await openPanel()
    expect(await screen.findByText('Parte da situação não pôde ser lida')).toBeTruthy()
    expect(screen.queryByText('Tudo funcionando')).toBeNull()
  })

  it('mostra os primeiros passos a quem administra, até serem feitos ou dispensados', async () => {
    allow('live.view', 'system.view', 'cameras.manage', 'zones.manage', 'alerts.manage')
    const view = await openPanel()
    const steps = within(await screen.findByRole('heading', { name: 'Primeiros passos' }).then((title) => title.closest('section')!))
    // A câmera já existe: o próximo passo é desenhar as zonas dela.
    expect(steps.getByRole('img', { name: 'Feito' })).toBeTruthy()
    expect(steps.getByRole('link', { name: 'Desenhar as zonas' }).getAttribute('href')).toBe('/cameras/c1/zonas')
    expect(steps.queryByRole('link', { name: 'Adicionar as câmeras' })).toBeNull()
    fireEvent.click(steps.getByRole('button', { name: 'Dispensar' }))
    expect(screen.queryByText('Primeiros passos')).toBeNull()
    view.unmount()
    await openPanel()
    await screen.findByText('Tudo funcionando')
    expect(screen.queryByText('Primeiros passos')).toBeNull()
  })
})

describe('mural de câmeras', () => {
  usePanelServer()
  const other = { ...camera, id: 'c2', name: 'Garagem' }
  beforeEach(() => {
    fake.routes['GET /api/v1/auth/me'] = reply({ ...me, permissions: ['live.view', 'incidents.view'] })
    fake.routes['GET /api/v1/cameras'] = reply([camera, other])
    fake.routes['GET /api/v1/environments'] = reply([])
    fake.routes['GET /api/v1/detection/status'] = reply(analysis())
    fake.routes['GET /api/v1/incidents'] = reply({
      items: [
        incident({ id: 'i1', open: true, level: 'attention', title: 'Corrida' }), incident({ id: 'i2', open: true, level: 'critical', title: 'Possível tentativa de invasão' }),
        incident({ id: 'i3', open: true, level: 'critical', camera_ids: ['c2'], review: 'mistaken' }),
      ],
      next: null,
    })
  })

  it('destaca a câmera em que algo acontece e leva direto ao incidente mais sério', async () => {
    const { container } = await openPanel('/cameras')
    const link = await screen.findByRole('link', { name: 'Crítico: Possível tentativa de invasão' })
    expect(link.getAttribute('href')).toBe('/incidentes/i2')
    // O que alguém já disse que foi engano não chama mais atenção.
    expect([...container.querySelectorAll('article')].map((tile) => tile.dataset.happening)).toEqual(['critical', undefined])
    fake.routes['GET /api/v1/incidents'] = reply({ items: [], next: null })
    await waitFor(() => expect(fake.sockets).toHaveLength(1))
    act(() => tell('incident.updated', { news: 'end', incident: incident({ id: 'i2', open: false, level: 'critical' }) }))
    await waitFor(() => expect(container.querySelector('[data-happening=critical]')).toBeNull())
  })

  it('leva os avisos para dentro da tela cheia', async () => {
    Object.defineProperty(document, 'fullscreenEnabled', { configurable: true, value: true })
    let full: Element | null = null
    Object.defineProperty(document, 'fullscreenElement', { configurable: true, get: () => full })
    Object.defineProperty(HTMLElement.prototype, 'requestFullscreen', {
      configurable: true,
      value(this: HTMLElement) {
        full = this
        document.dispatchEvent(new Event('fullscreenchange'))
        return Promise.resolve()
      },
    })
    await openPanel('/cameras')
    fireEvent.click(await screen.findByRole('button', { name: 'Tela cheia' }))
    await screen.findByRole('button', { name: 'Sair da tela cheia' })
    await waitFor(() => expect(fake.sockets).toHaveLength(1))
    expect(full!.querySelector('[data-strip]')).toBeNull()
    act(() => tell('incident.updated', { news: 'new', incident: incident({ id: 'i9', level: 'critical', title: 'Entrada no quintal' }) }))
    await waitFor(() => expect(full!.querySelector('[data-strip]')!.textContent).toContain('Entrada no quintal'))
    Reflect.deleteProperty(document, 'fullscreenElement')
    Reflect.deleteProperty(document, 'fullscreenEnabled')
    Reflect.deleteProperty(HTMLElement.prototype, 'requestFullscreen')
  })
})
