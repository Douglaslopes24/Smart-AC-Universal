import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { signed } from '@/features/incidents/Explanation'
import { incidentPeriod } from '@/features/incidents/incident-look'
import { describeAudit } from '@/features/system/audit-text'
import { setTimezone } from '@/lib/format'
import { sourcesText } from '@/lib/incidents'
import type { AuditEntry, BehaviorEvent, BehaviorRule, Incident, IncidentDetail, RiskNow, RiskSettings } from '@/lib/types'
import { camera, fake, incident, me, openPanel, reply, tell, usePanelServer } from './painel'

const allow = (...permissions: string[]) => {
  fake.routes['GET /api/v1/auth/me'] = reply({ ...me, permissions })
}
const event = (changes: Partial<BehaviorEvent> = {}): BehaviorEvent => ({
  id: 'e1', camera_id: 'c1', camera_name: 'Quintal', sensor_id: null, sensor_name: null, environment_name: null, is_simulation: false, zone_id: 'z1',
  zone_name: 'Jardim', zone_kind: 'protected', rule: 'intrusion', stage: 'confirmed', level: 'suspect', experimental: false, notify: true, kind: 'person',
  track_id: 't1', started_at: '2026-05-10T05:34:10Z', occurred_at: '2026-05-10T05:34:10Z', ended_at: '2026-05-10T05:35:00Z', active: false,
  confirmed_at: null, box: null, details: {}, clip_id: 'v1', incident_id: 'i1', title: 'Entrada em área restrita: Jardim',
  text: 'Uma pessoa entrou em “Jardim” e ficou 50 s.', ...changes,
})
const running = event({
  id: 'e2', rule: 'running', title: 'Corrida em área restrita', text: 'Uma pessoa correu a 14 km/h.', occurred_at: '2026-05-10T05:34:40Z', clip_id: 'v2',
  camera_name: 'Garagem', camera_id: 'c2',
})
const rules: BehaviorRule[] = [
  { key: 'intrusion', label: 'Entrada em área restrita', description: '', experimental: false, by_camera: false, family: 'behavior', points: 35, theme: 'people' },
  { key: 'climbing', label: 'Escalada', description: '', experimental: true, by_camera: true, family: 'behavior', points: 40, theme: 'people' },
  { key: 'smoke_sensor', label: 'Sensor de fumaça', description: '', experimental: false, by_camera: false, family: 'environment', points: 80, theme: 'fire' },
  { key: 'leak_sensor', label: 'Sensor de vazamento', description: '', experimental: false, by_camera: false, family: 'environment', points: 50, theme: 'water' },
]
const now = (changes: Partial<RiskNow> = {}): RiskNow => ({
  score: 0, level: 'info', incident_id: null, open: 0, critical_today: 0, pending: 0, ...changes,
})
const detail = (changes: Partial<IncidentDetail> = {}): IncidentDetail => ({
  ...incident({ started_at: '2026-05-10T05:34:10Z', ended_at: '2026-05-10T05:36:05Z', lead: event() }),
  timeline: [event()], history: [{ at: '2026-05-10T05:34:10Z', score: 50, level: 'suspect', cause: 'intrusion', text: 'Entrada em área restrita' }], ...changes,
})

describe('nomes', () => {
  beforeEach(() => setTimezone('America/Sao_Paulo'))
  const from = (...names: string[]) => sourcesText({ sources: names.map((name) => ({ kind: 'camera', id: name, name })) })

  it('resume os lugares quando são muitos', () => {
    expect([from('Portão'), from('Portão', 'Quintal'), from('Portão', 'Quintal', 'Rua'), from('Portão', 'Quintal', 'Rua', 'Loja')]).toEqual([
      'Portão', 'Portão e Quintal', 'Portão, Quintal e Rua', 'Portão, Quintal e mais 2',
    ])
  })
  it('escreve os pontos com sinal e o período sem repetir a data', () => {
    expect([signed(35), signed(-10), signed(0)]).toEqual(['+35', '−10', '0'])
    const period = { started_at: '2026-05-10T05:34:10Z', ended_at: '2026-05-10T05:36:05Z', open: false }
    const today = Date.parse('2026-05-10T12:00:00Z')
    expect(incidentPeriod(period, today)).toBe('Hoje, das 02:34:10 às 02:36:05 (1 min 55 s)')
    expect(incidentPeriod({ ...period, open: true }, today)).toBe('Hoje, às 02:34:10')
    // Passou da meia-noite do local, que não é a do servidor.
    expect(incidentPeriod({ ...period, started_at: '2026-05-10T02:59:00Z', ended_at: '2026-05-10T03:01:00Z' }, today)).toBe(
      '09/05/2026, das 23:59:00 às 10/05/2026 00:01:00 (2 min)',
    )
  })
  it('conta na auditoria o que alguém concluiu', () => {
    const entry = (review: string) => describeAudit({ action: 'incident.reviewed', username: 'dono', details: { name: 'Vai e vem', review } } as unknown as AuditEntry)
    expect(entry('harmless')).toBe('dono marcou o incidente "Vai e vem" como sem risco')
    expect(entry('pending')).toBe('dono deixou o incidente "Vai e vem" para conferir depois')
  })
})

describe('incidentes', () => {
  usePanelServer()
  let list: Incident[]
  let asked: URL[]

  beforeEach(() => {
    list = [incident()]
    asked = []
    allow('live.view', 'incidents.view', 'incidents.review', 'recordings.view')
    fake.routes['GET /api/v1/cameras'] = reply([camera])
    fake.routes['GET /api/v1/behavior/rules'] = reply(rules)
    fake.routes['GET /api/v1/incidents/now'] = reply(now({ pending: 2 }))
    fake.routes['GET /api/v1/incidents'] = (_, url) => {
      asked.push(url)
      return [200, { items: list, next: null }]
    }
    fake.routes['GET /api/v1/clips/v1'] = reply({ id: 'v1', status: 'ready', camera_name: 'Quintal', started_at: '2026-05-10T05:33:55Z', missing_ms: 0, details: {} })
    fake.routes['GET /api/v1/clips/v2'] = reply({ id: 'v2', status: 'ready', camera_name: 'Garagem', started_at: '2026-05-10T05:34:20Z', missing_ms: 0, details: {} })
  })

  it('lista com a nota, manda os filtros ao servidor e guarda tudo no endereço', async () => {
    list = [incident({ events: 3, open: true }), incident({ id: 'i2', title: 'Sensor de fumaça acionado', score: 80, level: 'critical', review: 'mistaken' })]
    await openPanel('/incidentes')
    const row = (await screen.findByRole('link', { name: 'Entrada em área restrita: Jardim' })).closest('li')!
    expect(row.textContent).toMatch(/Risco 50 de 100/)
    expect(row.textContent).toMatch(/Suspeito\d\d:\d\dQuintal3 acontecimentosem andamento/)
    expect(screen.getByRole('link', { name: 'Sensor de fumaça acionado' }).closest('li')!.textContent).toContain('Alarme falso')
    const filter = screen.getByLabelText<HTMLSelectElement>('Tipo')
    await waitFor(() => expect(filter.options).toHaveLength(8))
    fireEvent.change(filter, { target: { value: 'smoke_sensor' } })
    fireEvent.change(screen.getByLabelText('Situação'), { target: { value: 'aberto' } })
    fireEvent.change(screen.getByLabelText('Nível'), { target: { value: 'critical' } })
    fireEvent.click(screen.getByRole('button', { name: 'Tudo' }))
    await waitFor(() => expect(asked.at(-1)!.search).toBe('?limit=20&level=critical&rule=smoke_sensor&open=true'))
    expect(location.search).toBe('?tipo=smoke_sensor&situacao=aberto&nivel=critical&periodo=tudo')
    fireEvent.change(filter, { target: { value: 'tudo:fire' } })
    fireEvent.change(screen.getByLabelText('Situação'), { target: { value: 'pending' } })
    await waitFor(() => expect(asked.at(-1)!.search).toBe('?limit=20&level=critical&theme=fire&review=pending'))
  })

  it('explica a nota, e a soma das linhas é ela', async () => {
    const reasons = [
      { key: 'intrusion', points: 35, text: 'Entrada em área restrita em “Jardim”' },
      { key: 'level', points: 40, text: 'Completa o mínimo do nível Crítico, escolhido para “Jardim”' },
      { key: 'period', points: 15, text: 'Horário “Madrugada”, das 22:00 às 06:00' },
      { key: 'camera', points: -10, text: 'Ajuste da câmera “Quintal”' },
      { key: 'others', points: 0, text: 'Mais 1 acontecimento, de outra pessoa, não soma pontos' },
    ]
    fake.routes['GET /api/v1/incidents/i1'] = reply(detail({ score: 80, level: 'critical', reasons }))
    await openPanel('/incidentes/i1')
    await screen.findByRole('heading', { name: 'De onde vêm os pontos' })
    const lines = [...document.querySelectorAll('[data-reasons] li')].map((line) => line.textContent)
    expect(lines).toEqual([
      '+35Entrada em área restrita em “Jardim”', '+40Completa o mínimo do nível Crítico, escolhido para “Jardim”',
      '+15Horário “Madrugada”, das 22:00 às 06:00', '−10Ajuste da câmera “Quintal”', 'Mais 1 acontecimento, de outra pessoa, não soma pontos',
    ])
    // Com um acontecimento só e uma nota que não mudou, não há o que contar.
    expect(screen.queryByText('Como a nota mudou')).toBeNull()
    expect(document.querySelector('[data-timeline]')).toBeNull()
    expect(document.title).toBe('Incidentes · Sítio Boa Vista')
  })

  it('acompanha o que muda, e só troca de vídeo quando alguém escolhe', async () => {
    let current = detail({ open: true })
    fake.routes['GET /api/v1/incidents/i1'] = () => [200, current]
    await openPanel('/incidentes/i1')
    const source = () => document.querySelector('video')?.getAttribute('src')
    await waitFor(() => expect(source()).toBe('/api/v1/clips/v1/video.mp4'))
    await waitFor(() => expect(fake.sockets).toHaveLength(1))
    current = detail({
      open: true, title: 'Possível tentativa de invasão', score: 90, level: 'critical', events: 2, timeline: [event(), running], lead: running,
      history: [...current.history, { at: '2026-05-10T05:34:40Z', score: 90, level: 'critical', cause: 'running', text: 'Corrida em área restrita' }],
    })
    const { timeline, history, ...summary } = current
    act(() => tell('incident.updated', { news: 'score', incident: summary }))
    expect(await screen.findByRole('heading', { name: 'Possível tentativa de invasão' })).toBeTruthy()
    expect((await screen.findByRole('alert')).textContent).toContain('190')
    await waitFor(() => expect(document.querySelectorAll('[data-changes] li')).toHaveLength(2))
    expect(source()).toBe('/api/v1/clips/v1/video.mp4')
    fireEvent.click(await screen.findByRole('button', { name: 'Corrida em área restrita' }))
    await waitFor(() => expect(source()).toBe('/api/v1/clips/v2/video.mp4#t=5.0'))
    expect(screen.getByRole('link', { name: 'Ver ao vivo' }).getAttribute('href')).toBe('/cameras/c2')
    // O acontecimento terminou: a linha dele muda sem esperar a próxima busca.
    act(() => tell('behavior.event', { news: 'end', event: { ...running, text: 'Uma pessoa correu a 20 km/h.' } }))
    expect(await screen.findByText('Uma pessoa correu a 20 km/h.')).toBeTruthy()
  })

  it('com fogo ou fumaça, pede para conferir enquanto dura', async () => {
    const alarm = event({
      rule: 'smoke_sensor', kind: 'sensor', level: 'critical', title: 'Sensor de fumaça acionado', text: 'O sensor está acionado há 6 s.', active: true,
      camera_id: null, camera_name: null, sensor_id: 's1', sensor_name: 'Porão', clip_id: null, track_id: null, zone_id: null, zone_name: null,
    })
    let current = detail({ theme: 'fire', open: true, level: 'critical', score: 80, title: alarm.title, lead: alarm, timeline: [alarm] })
    fake.routes['GET /api/v1/incidents/i1'] = () => [200, current]
    await openPanel('/incidentes/i1')
    expect((await screen.findByRole('alert')).textContent).toContain('193')
    await waitFor(() => expect(fake.sockets).toHaveLength(1))
    // O sensor normalizou. O incidente ainda espera alguns minutos antes de ser dado por encerrado.
    const over = { ...alarm, active: false, text: 'O sensor ficou acionado por 20 s.' }
    current = { ...current, lead: over, timeline: [over] }
    act(() => tell('behavior.event', { news: 'end', event: over }))
    expect(await screen.findByText('O sensor ficou acionado por 20 s.')).toBeTruthy()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('guarda o que alguém concluiu com um toque, e deixa mudar', async () => {
    let current = detail()
    fake.routes['GET /api/v1/incidents/i1'] = () => [200, current]
    fake.routes['PUT /api/v1/incidents/i1/review'] = (init) => {
      const body = JSON.parse(String(init!.body)) as Pick<Incident, 'review' | 'note'>
      current = { ...current, ...body, ...(body.review === 'pending' ? { reviewer: null, reviewed_at: null } : { reviewer: 'Dona Lúcia', reviewed_at: '2026-05-10T12:00:00Z' }) }
      const { timeline, history, ...summary } = current
      return [200, summary]
    }
    await openPanel('/incidentes/i1')
    fireEvent.change(await screen.findByLabelText('Observação (opcional)'), { target: { value: ' Era o jardineiro. ' } })
    fireEvent.click(screen.getByRole('button', { name: /^Era algo normal/ }))
    expect(await screen.findByText('Marcado como sem risco')).toBeTruthy()
    expect(fake.sent.at(-1)!.body).toEqual({ review: 'harmless', note: 'Era o jardineiro.' })
    const panel = screen.getByRole('heading', { name: 'Conferência' }).closest('section')!
    expect(panel.textContent).toContain('Era o jardineiro.')
    expect(panel.textContent).toContain('Dona Lúcia, 10/05/2026, 09:00')
    fireEvent.click(within(panel).getByRole('button', { name: 'Mudar' }))
    expect(screen.getByLabelText<HTMLTextAreaElement>('Observação (opcional)').value).toBe('Era o jardineiro.')
    fireEvent.click(screen.getByRole('button', { name: 'Conferir depois' }))
    expect(await screen.findByText('O incidente voltou para a lista de conferir')).toBeTruthy()
    expect(fake.sent.at(-1)!.body).toEqual({ review: 'pending', note: 'Era o jardineiro.' })
    expect(await screen.findByRole('heading', { name: 'O que foi isso?' })).toBeTruthy()
  })

  it('quem só acompanha vê a conclusão, mas não responde', async () => {
    allow('incidents.view')
    fake.routes['GET /api/v1/incidents/i1'] = reply(detail())
    await openPanel('/incidentes/i1')
    expect(await screen.findByText('Ninguém conferiu este incidente ainda.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /^Era algo normal/ })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Ver na gravação' })).toBeNull()
    expect(document.querySelector('video')).toBeNull()
    // Sem poder responder, também não há número cobrando.
    expect(screen.queryByText('para conferir', { exact: false })).toBeNull()
  })

  it('de uma câmera apagada fica só o nome, sem ligação para lugar nenhum', async () => {
    const sources: Incident['sources'] = [{ kind: 'camera', id: 'c1', name: 'Quintal' }, { kind: 'camera', id: 'apagada', name: 'Fundos' }]
    fake.routes['GET /api/v1/incidents/i1'] = reply(detail({ sources }))
    await openPanel('/incidentes/i1')
    const place = (await screen.findByRole('heading', { name: 'Onde foi' })).closest('section')!
    expect(await within(place).findByRole('link', { name: 'Ver Quintal ao vivo' })).toBeTruthy()
    expect(within(place).getByText('Fundos')).toBeTruthy()
    expect(within(place).getAllByRole('link')).toHaveLength(1)
  })

  it('explica o que já foi apagado', async () => {
    fake.routes['GET /api/v1/incidents/velho'] = reply({ error: { code: 'not_found', message: 'Incidente não encontrado.' } }, 404)
    await openPanel('/incidentes/velho')
    expect(await screen.findByText('Este incidente não existe mais')).toBeTruthy()
  })

  it('leva do acontecimento ao incidente dele', async () => {
    fake.routes['GET /api/v1/behavior/events'] = reply({ items: [event()], next: null })
    fake.routes['GET /api/v1/behavior/events/e1'] = reply(event())
    await openPanel('/analise/comportamento?evento=e1')
    const box = await screen.findByRole('dialog')
    expect((await within(box).findByRole('link', { name: 'Ver o incidente' })).getAttribute('href')).toBe('/incidentes/i1')
  })
})

describe('avisos', () => {
  usePanelServer()
  beforeEach(() => {
    allow('live.view', 'incidents.view', 'incidents.review')
    fake.routes['GET /api/v1/cameras'] = reply([camera])
    fake.routes['GET /api/v1/incidents/now'] = reply(now({ pending: 120 }))
    fake.routes['GET /api/v1/incidents/i2'] = reply(detail({ id: 'i2' }))
  })
  const say = (news: string, changes: Partial<Incident>) => tell('incident.updated', { news, incident: incident(changes) })
  const shown = () => screen.queryAllByRole('region', { name: 'Avisos' }).flatMap((list) => within(list).getAllByRole('link').map((link) => link.textContent!.replace(/\d\d:\d\d/, '|')))

  it('é um por incidente, por mais coisas que aconteçam nele', async () => {
    await openPanel('/cameras')
    await screen.findAllByText('Quintal')
    await waitFor(() => expect(fake.sockets).toHaveLength(1))
    act(() => {
      say('new', { id: 'calado', title: 'Passagem comum', notify: false })
      say('new', {})
      say('update', { events: 2 })
      say('score', { events: 3, score: 60 })
      // Outro igual, no mesmo lugar, mais tarde.
      say('new', { id: 'i2' })
      say('new', { id: 'i3', title: 'Vai e vem', level: 'attention' })
    })
    expect(shown()).toEqual(['Entrada em área restrita: Jardim|, Quintal2 vezes', 'Vai e vem|, Quintal'])
    // No celular e em tela cheia, só o mais grave, o lugar dele, e quantos mais esperam.
    expect(screen.getByRole('region', { name: 'Aviso' }).textContent).toBe('Entrada em área restrita: JardimQuintale mais 1')
    expect(document.title).toBe('(2) Câmeras · Sítio Boa Vista')
    fireEvent.click(within(screen.getByRole('region', { name: 'Avisos' })).getAllByRole('link')[0]!)
    await waitFor(() => expect(location.pathname).toBe('/incidentes/i2'))
    expect(shown()).toEqual(['Vai e vem|, Quintal'])
    fireEvent.click(screen.getByRole('button', { name: 'Limpar' }))
    expect(shown()).toEqual([])
    expect(document.title).toBe('Incidentes · Sítio Boa Vista')
  })

  it('volta a avisar quem já viu só quando piora, e some quando alguém descarta', async () => {
    await openPanel('/cameras')
    await screen.findAllByText('Quintal')
    await waitFor(() => expect(fake.sockets).toHaveLength(1))
    act(() => say('new', { level: 'attention' }))
    fireEvent.click(screen.getByRole('button', { name: 'Limpar' }))
    act(() => say('score', { level: 'attention', score: 45, events: 2 }))
    expect(shown()).toEqual([])
    act(() => say('score', { level: 'critical', score: 90, events: 3, title: 'Possível tentativa de invasão' }))
    expect(shown()).toEqual(['Possível tentativa de invasão|, Quintal'])
    act(() => say('review', { level: 'critical', score: 90, review: 'harmless' }))
    expect(shown()).toEqual([])
  })

  it('conta ao lado do menu os que esperam por alguém', async () => {
    await openPanel('/cameras')
    const menu = (await screen.findAllByRole('navigation', { name: 'Principal' }))[0]!
    await waitFor(() => expect(within(menu).getByRole('link', { name: /^Incidentes/ }).textContent).toBe('Incidentes99+ para conferir'))
  })
})

describe('painel inicial', () => {
  usePanelServer()
  it('mostra o risco de agora e leva a cada lista já filtrada', async () => {
    allow('incidents.view')
    let current = now()
    fake.routes['GET /api/v1/incidents/now'] = () => [200, current]
    fake.routes['GET /api/v1/incidents'] = reply({ items: [incident()], next: null })
    fake.routes['GET /api/v1/behavior/today'] = reply({ since: '', total: 0, levels: { info: 0, attention: 0, suspect: 0, critical: 0 }, rules: {}, cameras: {} })
    await openPanel('/')
    expect(await screen.findByText('Nenhum incidente em andamento')).toBeTruthy()
    await waitFor(() => expect(fake.sockets).toHaveLength(1))
    current = now({ score: 91, level: 'critical', incident_id: 'i1', open: 2, critical_today: 1, pending: 3 })
    act(() => tell('incident.updated', { news: 'new', incident: incident() }))
    await waitFor(() => expect(document.querySelector('[data-risk-now]')?.getAttribute('data-risk-now')).toBe('91'))
    expect(screen.getByRole('link', { name: 'Para conferir: 3' }).getAttribute('href')).toBe('/incidentes?situacao=pending&nivel=suspect&periodo=30')
    // O número de incidentes por conferir não vai para o menu de quem só acompanha.
    const menu = screen.getAllByRole('navigation', { name: 'Principal' })[0]!
    expect(within(menu).getByRole('link', { name: /^Incidentes/ }).textContent).toBe('Incidentes')
    expect(screen.getByRole('link', { name: 'Entrada em área restrita: Jardim' }).getAttribute('href')).toBe('/incidentes/i1')
  })
})

describe('ajustes da nota', () => {
  usePanelServer()
  const saved: RiskSettings = {
    weights: { intrusion: 60 }, cameras: 10, people: 10, gap_minutes: 5, keep_level: 'critical', keep_days: 365,
    periods: [{ name: 'Madrugada', points: 15, days: [0, 1, 2, 3, 4, 5, 6], start: '22:00', end: '06:00' }],
  }
  beforeEach(() => {
    allow('live.view', 'incidents.view', 'settings.manage', 'cameras.manage')
    fake.routes['GET /api/v1/behavior/rules'] = reply(rules)
    fake.routes['GET /api/v1/system/settings/risk'] = reply(saved)
    fake.routes['PUT /api/v1/system/settings/risk'] = (init) => [200, JSON.parse(String(init!.body))]
  })

  it('muda os pontos, os horários e volta aos iniciais', async () => {
    await openPanel('/configuracoes/risco')
    const weight = await screen.findByLabelText<HTMLInputElement>(/^Entrada em área restrita/)
    expect(weight.value).toBe('60')
    expect(screen.getByText('Inicial: 35')).toBeTruthy()
    fireEvent.change(screen.getByLabelText(/^Sensor de vazamento/), { target: { value: '0' } })
    fireEvent.click(screen.getByRole('button', { name: 'Voltar aos iniciais' }))
    expect(weight.value).toBe('35')
    fireEvent.change(weight, { target: { value: '45' } })
    fireEvent.click(screen.getByRole('button', { name: 'Acrescentar um horário' }))
    fireEvent.change(screen.getAllByLabelText('Nome')[1]!, { target: { value: 'Loja aberta' } })
    fireEvent.change(screen.getAllByLabelText('Pontos')[1]!, { target: { value: '-20' } })
    fireEvent.change(screen.getByLabelText('Começo do horário 2'), { target: { value: '08:00' } })
    fireEvent.change(screen.getByLabelText('Fim do horário 2'), { target: { value: '18:00' } })
    fireEvent.click(screen.getByRole('button', { name: 'Tirar o horário 1' }))
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }))
    expect(await screen.findByText('Nota de risco salva')).toBeTruthy()
    expect(fake.sent.at(-1)!.body).toEqual({
      ...saved, weights: { intrusion: 45, climbing: 40, smoke_sensor: 80, leak_sensor: 50 },
      periods: [{ name: 'Loja aberta', points: -20, days: [0, 1, 2, 3, 4, 5, 6], start: '08:00', end: '18:00' }],
    })
  })

  it('mostra no campo certo o que o servidor recusou', async () => {
    fake.routes['PUT /api/v1/system/settings/risk'] = reply(
      { error: { code: 'invalid', message: 'Confira os campos.', fields: { 'weights.intrusion': 'Deve ser no máximo 100.', 'periods.0.name': 'Dê um nome.' } } }, 422,
    )
    await openPanel('/configuracoes/risco')
    fireEvent.click(await screen.findByRole('button', { name: 'Salvar' }))
    expect(await screen.findByText('Deve ser no máximo 100.')).toBeTruthy()
    expect(screen.getByText('Dê um nome.')).toBeTruthy()
  })

  it('cada câmera tem o próprio ajuste', async () => {
    fake.routes['GET /api/v1/cameras'] = reply([camera])
    fake.routes['GET /api/v1/cameras/c1/options/risk'] = reply({ points: 0 })
    fake.routes['PUT /api/v1/cameras/c1/options/risk'] = (init) => [200, JSON.parse(String(init!.body))]
    await openPanel('/configuracoes/cameras/c1')
    fireEvent.change(await screen.findByLabelText('Pontos a mais ou a menos'), { target: { value: '-25' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar nota de risco' }))
    expect(await screen.findByText('Nota de risco atualizada')).toBeTruthy()
    expect(fake.sent.at(-1)).toEqual({ call: 'PUT /api/v1/cameras/c1/options/risk', body: { points: -25 } })
  })
})
