import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { dayRows } from '@/features/recordings/DayList'
import { joinEvents } from '@/features/recordings/Timeline'
import { describeAudit } from '@/features/system/audit-text'
import { setTimezone } from '@/lib/format'
import type {
  AuditEntry, BehaviorEvent, BehaviorMark, BehaviorRule, BehaviorSettings, CameraBehavior, ClipMark, Level, RecordingLock, Zone, ZoneTotal,
} from '@/lib/types'
import { newZone } from '@/lib/zones'
import { camera, fake, me, openPanel, reply, tell, usePanelServer } from './painel'

const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString()

const happened = (changes: Partial<BehaviorEvent> = {}): BehaviorEvent => ({
  id: 'e1', camera_id: 'c1', camera_name: 'Quintal', sensor_id: null, sensor_name: null, environment_name: null, is_simulation: false, zone_id: 'z1', zone_name: 'Jardim', zone_kind: 'protected',
  rule: 'intrusion', stage: 'confirmed', level: 'suspect', experimental: false, notify: true, kind: 'person', track_id: 't1',
  started_at: minutesAgo(5), occurred_at: minutesAgo(5), ended_at: minutesAgo(4), active: false, confirmed_at: minutesAgo(5), box: null,
  details: { seconds: 60 }, clip_id: null, title: 'Entrada em área restrita: Jardim', text: 'Uma pessoa entrou na zona Jardim e ficou 1 min.',
  ...changes,
})
const rules: BehaviorRule[] = [
  { key: 'intrusion', label: 'Entrada em área restrita', description: 'Alguém entrou.', experimental: false, by_camera: false, family: 'behavior' },
  { key: 'standing', label: 'Parada por muito tempo', description: 'Alguém parou.', experimental: false, by_camera: true, family: 'behavior' },
  { key: 'pacing', label: 'Vai e vem', description: 'Alguém vai e volta.', experimental: false, by_camera: true, family: 'behavior' },
]
const settings: BehaviorSettings = {
  standing_seconds: 120, pacing_turns: 4, approaches: 3, repeated: 3, repeated_minutes: 30, areas: 3, running_speed: 2.8,
  clip_level: 'attention', history_days: 180,
}
const allow = (...permissions: string[]) => {
  fake.routes['GET /api/v1/auth/me'] = reply({ ...me, permissions })
}

describe('o que o sistema percebeu', () => {
  usePanelServer()
  let events: BehaviorEvent[]
  let asked: URL[]

  beforeEach(() => {
    events = [happened()]
    asked = []
    allow('live.view', 'incidents.view')
    fake.routes['GET /api/v1/cameras'] = reply([camera])
    fake.routes['GET /api/v1/zones'] = reply([])
    fake.routes['GET /api/v1/behavior/rules'] = reply(rules)
    fake.routes['GET /api/v1/behavior/events'] = (_, url) => {
      asked.push(url)
      return [200, { items: events, next: null }]
    }
    fake.routes['GET /api/v1/behavior/events/e1'] = () => [200, events[0]]
  })

  it('mostra a lista, manda os filtros ao servidor e guarda tudo no endereço', async () => {
    await openPanel('/analise/comportamento')
    expect(await screen.findByText('Uma pessoa entrou na zona Jardim e ficou 1 min.')).toBeTruthy()
    // "Hoje" começa à meia-noite do local, e não do aparelho.
    expect(asked[0]!.searchParams.get('since')).toMatch(/T03:00:00\.000Z$/)
    fireEvent.change(screen.getByLabelText('Nível'), { target: { value: 'suspect' } })
    fireEvent.change(await screen.findByLabelText('Tipo'), { target: { value: 'pacing' } })
    fireEvent.click(screen.getByRole('button', { name: 'Tudo' }))
    await waitFor(() => expect(asked.at(-1)!.search).toBe('?limit=24&level=suspect&rule=pacing'))
    expect(location.search).toBe('?nivel=suspect&tipo=pacing&periodo=tudo')
  })

  it('acompanha um acontecimento aberto até ele terminar', async () => {
    events = [happened({ active: true, stage: 'suspicion' })]
    await openPanel('/analise/comportamento')
    fireEvent.click(await screen.findByRole('button', { name: 'Entrada em área restrita: Jardim' }))
    const box = screen.getByRole('dialog')
    expect(within(box).getByText('Em andamento')).toBeTruthy()
    expect(within(box).getByText('Suspeita')).toBeTruthy()
    expect(location.search).toBe('?evento=e1')
    events = [happened({ stage: 'confirmed', text: 'Uma pessoa entrou na zona Jardim e ficou 2 min.' })]
    tell('behavior.event', { news: 'end', event: events[0] })
    expect(await within(box).findByText('Confirmado')).toBeTruthy()
    expect(within(box).getByText('1 min')).toBeTruthy()
    // A linha da lista, atrás da janela, muda junto.
    expect(screen.getAllByText('Uma pessoa entrou na zona Jardim e ficou 2 min.')).toHaveLength(2)
    expect(screen.queryByText('em andamento')).toBeNull()
  })

  it('abre o vídeo perto do acontecimento, mesmo quando ele começou em outro', async () => {
    allow('live.view', 'incidents.view', 'recordings.view')
    events = [happened({ clip_id: 'v1', occurred_at: '2026-05-10T10:01:10Z' })]
    const clip = { id: 'v1', status: 'ready', camera_name: 'Quintal', started_at: '2026-05-10T10:00:00Z', missing_ms: 20_000 }
    const gaps = [{ from: '2026-05-10T10:00:10Z', to: '2026-05-10T10:00:30Z' }]
    fake.routes['GET /api/v1/clips/v1'] = reply({ ...clip, details: { gaps } })
    await openPanel('/analise/comportamento?evento=e1')
    const box = await screen.findByRole('dialog')
    await waitFor(() => expect(box.querySelector('video')).toBeTruthy())
    // 70 s depois do começo, menos os 20 s sem imagem e os 15 s de margem.
    expect(box.querySelector('video')!.getAttribute('src')).toBe('/api/v1/clips/v1/video.mp4#t=35.0')
  })

  it('avisa em qualquer página, junta avisos iguais e leva até o acontecimento', async () => {
    fake.routes['GET /api/v1/behavior/events/e2'] = reply(happened({ id: 'e2' }))
    await openPanel('/cameras')
    await screen.findAllByText('Quintal')
    await waitFor(() => expect(fake.sockets).toHaveLength(1))
    act(() => {
      tell('behavior.event', { news: 'new', event: happened({ id: 'calado', title: 'Passagem comum', notify: false }) })
      tell('behavior.event', { news: 'new', event: happened() })
      tell('behavior.event', { news: 'stage', event: happened() })
      tell('behavior.event', { news: 'new', event: happened({ id: 'e2' }) })
      tell('behavior.event', { news: 'new', event: happened({ id: 'e3', title: 'Vai e vem', level: 'attention' }) })
    })
    const list = screen.getByRole('region', { name: 'Avisos' })
    expect(within(list).getAllByRole('link').map((link) => link.textContent)).toEqual([
      expect.stringMatching(/^Entrada em área restrita: Jardim\d\d:\d\d, Quintal2 vezes$/),
      expect.stringMatching(/^Vai e vem\d\d:\d\d, Quintal$/),
    ])
    // No celular, só o mais grave, e quantos mais esperam.
    expect(screen.getByRole('region', { name: 'Aviso' }).textContent).toBe('Entrada em área restrita: Jardime mais 1')
    expect(document.title).toBe('(2) Câmeras · Sítio Boa Vista')
    fireEvent.click(within(list).getAllByRole('link')[0]!)
    expect(await screen.findByRole('dialog')).toBeTruthy()
    expect(location.pathname + location.search).toBe('/analise/comportamento?evento=e2')
    expect(within(list).getAllByRole('link')).toHaveLength(1)
    fireEvent.click(within(list).getByRole('button', { name: 'Limpar' }))
    expect(screen.queryByRole('region', { name: 'Avisos' })).toBeNull()
    expect(document.title).toBe('Análise · Sítio Boa Vista')
  })

  it('deixa a pessoa comparar as passagens e não afirma que é a mesma', async () => {
    const at = Date.parse('2026-05-10T12:00:00Z')
    events = [happened({
      rule: 'repeated', title: 'Passagens repetidas: Calçada',
      details: { count: 3, limit: 3, seconds: 600, passes: [['a', at], ['b', at + 300_000], ['c', at + 600_000]] },
    })]
    await openPanel('/analise/comportamento?evento=e1')
    const box = await screen.findByRole('dialog')
    expect(await within(box).findByText('09:10:00')).toBeTruthy()
    const photos = [...box.querySelectorAll('ol img')].map((image) => image.getAttribute('src'))
    expect(photos).toEqual([0, 1, 2].map((pass) => `/api/v1/behavior/events/e1/photo.jpg?pass=${pass}`))
    expect(within(box).getByText(/comparou as cores das roupas, e não os rostos/)).toBeTruthy()
  })

  it('identifica o que ainda é experimental e explica o que já foi apagado', async () => {
    events = [happened({ experimental: true, stage: 'suspicion' })]
    await openPanel('/analise/comportamento?evento=e1')
    expect(await screen.findByText('Resultado experimental')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Fechar' }))
    expect(location.search).toBe('')
  })
  it('explica um acontecimento que já passou do prazo', async () => {
    fake.routes['GET /api/v1/behavior/events/e9'] = reply({ error: { code: 'not_found', message: 'Não existe.' } }, 404)
    await openPanel('/analise/comportamento?evento=e9')
    expect(await screen.findByText('Este acontecimento já foi apagado pelo prazo de guarda.')).toBeTruthy()
  })
})

describe('o que cada conta alcança', () => {
  usePanelServer()
  beforeEach(() => {
    fake.routes['GET /api/v1/cameras'] = reply([camera])
    fake.routes['GET /api/v1/zones'] = reply([])
  })
  const tabs = (name: string) => within(screen.getByRole('navigation', { name })).getAllByRole('link').map((link) => link.textContent)

  it('quem cuida só das zonas abre as configurações nelas', async () => {
    allow('live.view', 'zones.manage')
    await openPanel('/configuracoes')
    expect(await screen.findByRole('navigation', { name: 'Seções' })).toBeTruthy()
    expect(tabs('Seções')).toEqual(['Zonas'])
    await waitFor(() => expect(location.pathname).toBe('/configuracoes/zonas'))
  })
  it('quem só acompanha acontecimentos abre a análise neles', async () => {
    allow('live.view', 'incidents.view')
    fake.routes['GET /api/v1/behavior/events'] = reply({ items: [], next: null })
    await openPanel('/analise')
    expect(await screen.findByText('Nada aconteceu hoje')).toBeTruthy()
    expect(location.pathname).toBe('/analise/comportamento')
    expect(screen.queryByText('Movimento')).toBeNull()
  })
  it('não avisa quem não pode ver acontecimentos', async () => {
    allow('live.view')
    await openPanel('/cameras')
    await screen.findAllByText('Quintal')
    await waitFor(() => expect(fake.sockets).toHaveLength(1))
    act(() => tell('behavior.event', { news: 'new', event: happened() }))
    expect(screen.queryByText(/Entrada em área restrita/)).toBeNull()
    expect(document.title).toBe('Câmeras · Sítio Boa Vista')
  })
})

describe('ajustes', () => {
  usePanelServer()
  beforeEach(() => {
    allow('live.view', 'settings.manage', 'cameras.manage', 'zones.manage')
    fake.routes['GET /api/v1/behavior/rules'] = reply(rules)
    fake.routes['GET /api/v1/system/settings/behavior'] = reply(settings)
  })

  it('mostra a velocidade em km/h sem perder precisão a cada gravação', async () => {
    fake.routes['PUT /api/v1/system/settings/behavior'] = (init) => [200, JSON.parse(String(init!.body))]
    await openPanel('/configuracoes/comportamento')
    const speed = await screen.findByLabelText<HTMLInputElement>('Corrida a partir de (km/h)')
    expect(speed.value).toBe('10.1')
    fireEvent.change(screen.getByLabelText('Vai e vem: quantas voltas'), { target: { value: '6' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(await screen.findByText('Configurações salvas')).toBeTruthy()
    expect(fake.sent.at(-1)!.body).toEqual({ ...settings, pacing_turns: 6 })
    fireEvent.change(speed, { target: { value: '12' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }))
    await waitFor(() => expect(fake.sent).toHaveLength(2))
    expect(fake.sent[1]!.body).toEqual({ ...settings, pacing_turns: 6, running_speed: 3.33 })
  })

  it('em uma câmera, um campo em branco segue o padrão do sistema', async () => {
    const own: CameraBehavior = { enabled: true, schedules: [], off: [], standing_seconds: 300, pacing_turns: null, level: 'attention', notify: true }
    fake.routes['GET /api/v1/cameras'] = reply([camera])
    fake.routes['GET /api/v1/cameras/c1/options/behavior'] = reply(own)
    fake.routes['PUT /api/v1/cameras/c1/options/behavior'] = (init) => [200, JSON.parse(String(init!.body))]
    await openPanel('/configuracoes/cameras/c1')
    const standing = await screen.findByLabelText<HTMLInputElement>('Parada no mesmo lugar por')
    expect(standing.value).toBe('5')
    expect(screen.getByLabelText<HTMLInputElement>('Vai e vem: quantas voltas').placeholder).toBe('Padrão: 4')
    // Só aparece o que pode ser desligado aqui. O resto depende de uma zona.
    expect(screen.queryByLabelText(/^Entrada em área restrita/)).toBeNull()
    fireEvent.change(standing, { target: { value: '' } })
    fireEvent.click(screen.getByLabelText(/^Vai e vem ?Alguém/))
    expect(screen.queryByLabelText('Vai e vem: quantas voltas')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Salvar comportamento' }))
    expect(await screen.findByText('Comportamento atualizado')).toBeTruthy()
    expect(fake.sent.at(-1)!.body).toEqual({ ...own, standing_seconds: null, off: ['pacing'] })
  })
})

describe('movimento por zona', () => {
  usePanelServer()
  it('conta entradas nas áreas e sentidos nas linhas, da mais visitada para a menos', async () => {
    const zone = (id: string, name: string, changes: Partial<Zone>) => ({ ...newZone('watch'), id, camera_id: 'c1', name, ...changes }) as Zone
    const total = (zone_id: string, changes: Partial<ZoneTotal>): ZoneTotal => ({ zone_id, camera_id: 'c1', visits: 0, ab: 0, ba: 0, average: 0, longest: 0, ...changes })
    allow('live.view', 'analytics.view', 'incidents.view')
    fake.routes['GET /api/v1/cameras'] = reply([camera])
    fake.routes['GET /api/v1/tracks/activity'] = reply([])
    fake.routes['GET /api/v1/tracks/cameras'] = reply([])
    fake.routes['GET /api/v1/tracks/days'] = reply([])
    fake.routes['GET /api/v1/tracks'] = reply({ items: [], next: null })
    fake.routes['GET /api/v1/zones'] = reply([
      zone('a', 'Jardim', {}), zone('b', 'Muro', { kind: 'line' }), zone('c', 'Rua', { kind: 'ignore' }),
      zone('d', 'Antiga', { enabled: false }), zone('e', 'Fundos', {}),
    ])
    fake.routes['GET /api/v1/behavior/zones'] = reply([
      total('a', { visits: 1, average: 42, longest: 42 }), total('b', { visits: 1200, ab: 1000, ba: 200 }),
    ])
    await openPanel('/analise')
    await waitFor(() => expect(document.querySelector('[data-zone-totals]')).toBeTruthy())
    const rows = [...document.querySelectorAll('[data-zone-totals] li')].map((row) => row.textContent)
    expect(rows).toEqual([
      expect.stringMatching(/Muro.*1\.200 cruzamentosA para B: 1\.000\. B para A: 200/),
      expect.stringMatching(/Jardim.*1 entradaMédia 42 s, a maior 42 s/),
      expect.stringMatching(/Fundos.*Nenhuma entrada/),
    ])
    expect(screen.getByRole('link', { name: 'Muro' }).getAttribute('href')).toContain('/analise/comportamento?camera=c1&zona=b')
  })
})

describe('acontecimentos nas gravações', () => {
  beforeEach(() => setTimezone('America/Sao_Paulo'))
  const mark = (id: string, clock: string, level: Level = 'attention', clip_id: string | null = null): BehaviorMark => ({
    id, occurred_at: `2026-05-10T${clock}Z`, ended_at: `2026-05-10T${clock}Z`, level, title: id, clip_id,
  })
  const clip = (id: string, clock: string) =>
    ({ id, kind: 'event', title: id, started_at: `2026-05-10T${clock}Z`, occurred_at: `2026-05-10T${clock}Z`, ended_at: `2026-05-10T${clock}Z`, status: 'ready' }) as ClipMark

  it('junta marcas vizinhas na mais grave delas', () => {
    const marks = [mark('a', '10:00:00'), mark('b', '10:00:20', 'critical'), mark('c', '10:00:50'), mark('d', '10:02:00', 'info')]
    expect(joinEvents(marks, 60_000)).toEqual([
      { at: Date.parse('2026-05-10T10:00:20Z'), level: 'critical' },
      { at: Date.parse('2026-05-10T10:02:00Z'), level: 'info' },
    ])
    expect(joinEvents(marks, 1000)).toHaveLength(4)
  })
  it('não repete o vídeo de um acontecimento que já está na lista', () => {
    const lock = { id: 'protegido', started_at: '2026-05-10T09:00:00Z', ended_at: '2026-05-10T09:10:00Z' } as RecordingLock
    const rows = dayRows(
      { clips: [clip('v1', '10:00:00'), clip('manual', '11:00:00')], locks: [lock] },
      [mark('a', '10:00:05', 'suspect', 'v1'), mark('b', '12:00:00')],
    )
    expect(rows.map((row) => `${row.kind} ${row.id}`)).toEqual(['event b', 'clip manual', 'event a', 'lock protegido'])
    expect(rows[2]!.kind === 'event' && rows[2]!.clip?.id).toBe('v1')
  })
})

describe('registro de quem mudou o quê', () => {
  it('diz em que câmera a zona foi mudada', () => {
    const entry = (action: string) => ({ action, username: 'dono', details: { name: 'Jardim', camera: 'Quintal' } }) as unknown as AuditEntry
    expect(describeAudit(entry('zone.created'))).toBe('dono criou a zona "Jardim" na câmera "Quintal"')
    expect(describeAudit(entry('zone.deleted'))).toBe('dono excluiu a zona "Jardim" na câmera "Quintal"')
    expect(describeAudit(entry('camera.behavior_updated'))).toBe('dono mudou o que é observado na câmera "Jardim"')
  })
})
