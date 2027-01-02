import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { describeAudit } from '@/features/system/audit-text'
import { sensorStatus } from '@/lib/environment'
import type { AuditEntry, BehaviorEvent, CameraAnalysis, FoundSensor, HomeAssistant, Sensor, SensorLive } from '@/lib/types'
import { camera, fake, incident, me, openPanel, reply, tell, usePanelServer } from './painel'

const allow = (...permissions: string[]) => {
  fake.routes['GET /api/v1/auth/me'] = reply({ ...me, permissions })
}
const now = () => new Date().toISOString()
const live = (changes: Partial<SensorLive> = {}): SensorLive => ({ state: 'off', value: null, changed_at: null, ...changes })
const smoke: Sensor = {
  id: 's1', name: 'Fumaça da cozinha', kind: 'smoke', source: 'home_assistant', external_id: 'binary_sensor.cozinha', environment_id: 'a1',
  camera_id: null, enabled: true, limit: null, unit: null, level: 'critical', notify: true, live: live(),
}
const oven: Sensor = {
  ...smoke, id: 's2', name: 'Forno', kind: 'temperature', external_id: 'sensor.forno', environment_id: null, limit: 60, unit: '°C', level: 'suspect',
  live: live({ value: 31 }),
}
const home = (changes: Partial<HomeAssistant> = {}): HomeAssistant => ({
  enabled: true, address: 'http://192.168.1.10:8123', verify_tls: true, has_token: true,
  status: { state: 'online', detail: null, version: '2026.12.3', since: now() }, ...changes,
})
const nothing: HomeAssistant = {
  enabled: false, address: '', verify_tls: true, has_token: false, status: { state: 'off', detail: null, version: null, since: null },
}
const found: FoundSensor[] = [
  { external_id: 'sensor.forno', name: 'Forno', kind: 'temperature', numeric: true, state: '', value: 31, unit: '°C', sensor_id: 's2' },
  { external_id: 'sensor.porao', name: 'Porão', kind: 'temperature', numeric: true, state: '', value: 22.5, unit: '°C', sensor_id: null },
  { external_id: 'binary_sensor.caseiro', name: 'Caseiro', kind: null, numeric: false, state: 'off', value: null, unit: null, sensor_id: null },
]
const burning = (changes: Partial<BehaviorEvent> = {}): BehaviorEvent => ({
  id: 'e1', camera_id: 'c1', camera_name: 'Quintal', sensor_id: null, sensor_name: null, environment_name: 'Cozinha', is_simulation: false,
  zone_id: null, zone_name: null, zone_kind: null, rule: 'fire', stage: 'suspicion', level: 'critical', experimental: false, notify: true,
  kind: 'fire', track_id: null, started_at: now(), occurred_at: now(), ended_at: now(), active: true, confirmed_at: null,
  box: [0.2, 0.5, 0.1, 0.2], details: { seconds: 6, area: 0.02, box: [0.25, 0.5, 0.1, 0.2] }, clip_id: 'v1', incident_id: 'i1', title: 'Possível fogo',
  text: 'Algo parecido com fogo aparece embaixo e à esquerda há 6 s e ocupa 2 % da imagem.', ...changes,
})
const places = [{ id: 'a1', name: 'Cozinha', position: 0 }]
const analysis = (changes: Partial<CameraAnalysis> = {}): CameraAnalysis => ({
  state: 'active', since: null, detail: null, fps: 5, analysed: 1, ms: 20, counts: {},
  around: { state: 'active', detail: null, peaks: { fire: 0.124, smoke: 0.03 } }, ...changes,
})
const detection = (own: CameraAnalysis) => ({
  engine: {
    enabled: true, problem: null, warning: null, model: 'm', device: 'cpu', library: 'OpenVINO', workers: 2, load: 0.1, at: now(), frigate: null,
    models: [], environment: { model: 'ambiente', title: 'Modelo do ambiente', license: 'Apache-2.0', ready: true, problem: null },
  },
  cameras: { c1: own },
  unknown: { ...own, state: 'unknown', around: null },
})

describe('nomes', () => {
  it('diz o que cada sensor marca, sem confundir silêncio com normal', () => {
    const say = (sensor: Sensor, changes: Partial<SensorLive>) => sensorStatus({ ...sensor, live: live(changes) })
    expect(say(smoke, { state: 'off' })).toEqual({ tone: 'ok', text: 'Normal' })
    expect(say(smoke, { state: 'on' })).toEqual({ tone: 'critical', text: 'Acionado' })
    expect(say(oven, { state: 'on', value: 75.5 })).toEqual({ tone: 'suspect', text: '75,5 °C, acima de 60 °C' })
    expect(say(oven, { state: 'off', value: 31 })).toEqual({ tone: 'ok', text: '31 °C' })
    for (const state of ['silent', 'missing', 'unknown'] as const) expect(say(smoke, { state }).tone).toBe('attention')
    expect(sensorStatus({ ...smoke, enabled: false }).text).toBe('Desativado')
  })

  it('conta na auditoria o que mudou', () => {
    const entry = (action: string, details: Record<string, unknown>) =>
      describeAudit({ action, username: 'dono', entity_id: 'home_assistant', details } as AuditEntry)
    expect(entry('integration.updated', { enabled: true })).toBe('dono configurou a conexão com o Home Assistant')
    expect(entry('integration.updated', { enabled: false })).toBe('dono desligou a conexão com o Home Assistant')
    expect(entry('sensor.created', { name: 'Forno' })).toBe('dono cadastrou o sensor "Forno"')
    expect(entry('camera.environment_updated', { name: 'Quintal' })).toContain('fogo, fumaça e água na câmera "Quintal"')
  })
})

describe('sensores e Home Assistant', () => {
  usePanelServer()
  let connection: HomeAssistant
  let sensors: Sensor[]

  beforeEach(() => {
    connection = home()
    sensors = [smoke, oven]
    allow('live.view', 'settings.manage', 'incidents.view')
    fake.routes['GET /api/v1/cameras'] = reply([{ ...camera, environment_id: 'a1' }])
    fake.routes['GET /api/v1/environments'] = reply(places)
    fake.routes['GET /api/v1/detection/status'] = reply(detection(analysis()))
    fake.routes['GET /api/v1/system/settings/environment'] = reply({ enabled: true, confirm_minutes: 10 })
    fake.routes['GET /api/v1/integrations/home-assistant'] = () => [200, connection]
    fake.routes['GET /api/v1/integrations/home-assistant/sensors'] = reply(found)
    fake.routes['GET /api/v1/sensors'] = () => [200, sensors]
  })

  it('conecta, mostra o que deu errado e nunca recebe o token de volta', async () => {
    connection = nothing
    fake.routes['PUT /api/v1/integrations/home-assistant'] = () => {
      connection = home({ status: { state: 'connecting', detail: null, version: null, since: null } })
      return [200, connection]
    }
    await openPanel('/configuracoes/home-assistant')
    fireEvent.change(await screen.findByLabelText('Endereço'), { target: { value: '192.168.1.10' } })
    fireEvent.change(screen.getByLabelText('Token de acesso'), { target: { value: ' abc ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Conectar' }))
    expect(await screen.findByText('Conectando')).toBeTruthy()
    expect(fake.sent).toEqual([
      { call: 'PUT /api/v1/integrations/home-assistant', body: { enabled: true, address: '192.168.1.10', verify_tls: true, token: 'abc' } },
    ])
    expect(screen.getByLabelText<HTMLInputElement>('Token de acesso').value).toBe('')
    expect(screen.getByLabelText<HTMLInputElement>('Endereço').value).toBe('http://192.168.1.10:8123')

    act(() => tell('integration.status', { key: 'home_assistant', state: 'error', detail: 'O Home Assistant recusou o token.', version: null, since: null }))
    expect(await screen.findByText('O Home Assistant recusou o token.')).toBeTruthy()
    expect(screen.getByText('Sem conexão')).toBeTruthy()
    act(() => tell('integration.status', { key: 'home_assistant', state: 'online', detail: null, version: '2026.12.3', since: now() }))
    expect(await screen.findByText('Conectado')).toBeTruthy()
    expect(await screen.findByText('3 sensores podem ser usados para os alertas do ambiente. 1 está cadastrado.')).toBeTruthy()

    // Sem mexer no token, ele não vai de novo.
    fireEvent.click(screen.getByRole('switch', { name: /Manter conectado/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Salvar conexão' }))
    await waitFor(() => expect(fake.sent).toHaveLength(2))
    expect(fake.sent[1]!.body).toEqual({ enabled: false, address: 'http://192.168.1.10:8123', verify_tls: true, token: null })
  })

  it('cadastra um sensor a partir do que existe no Home Assistant', async () => {
    sensors = []
    fake.routes['POST /api/v1/sensors'] = (init) => [201, { ...oven, ...JSON.parse(String(init!.body)) }]
    await openPanel('/configuracoes/ambiente')
    fireEvent.click(await screen.findByRole('button', { name: 'Adicionar sensor' }))
    const box = screen.getByRole('dialog')
    expect((await within(box).findByRole<HTMLButtonElement>('button', { name: /^Forno ?Temperatura, já cadastrado$/ })).disabled).toBe(true)
    fireEvent.click(within(box).getByRole('button', { name: /^Porão ?Temperatura, 22,5 °C$/ }))
    expect(within(box).getByLabelText<HTMLInputElement>('Nome').value).toBe('Porão')
    // Quem mede um número só pode ser de temperatura, e precisa de um limite.
    expect([...within(box).getByLabelText<HTMLSelectElement>('O que ele detecta').options].map((option) => option.text)).toEqual(['Escolha', 'Temperatura'])
    fireEvent.change(within(box).getByLabelText('Avisar acima de (°C)'), { target: { value: '55.5' } })
    await within(box).findByRole('option', { name: 'Quintal' })
    fireEvent.change(within(box).getByLabelText('Câmera que mostra o lugar'), { target: { value: 'c1' } })
    // A câmera já diz em que ambiente o sensor está.
    expect(within(box).getByLabelText<HTMLSelectElement>('Ambiente').value).toBe('a1')
    expect(within(box).getByLabelText<HTMLSelectElement>('Ambiente').disabled).toBe(true)
    fireEvent.click(within(box).getByRole('button', { name: 'Cadastrar sensor' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(fake.sent).toEqual([
      {
        call: 'POST /api/v1/sensors',
        body: {
          name: 'Porão', kind: 'temperature', external_id: 'sensor.porao', environment_id: 'a1', camera_id: 'c1', enabled: true, limit: 55.5,
          level: 'suspect', notify: true,
        },
      },
    ])
  })

  it('pede o tipo de quem não o informa e leva à conexão quando ela falta', async () => {
    await openPanel('/configuracoes/ambiente')
    fireEvent.click(await screen.findByRole('button', { name: 'Adicionar sensor' }))
    fireEvent.click(await screen.findByRole('button', { name: /^Caseiro ?Tipo não informado, normal$/ }))
    const kind = screen.getByLabelText<HTMLSelectElement>('O que ele detecta')
    expect(kind.value).toBe('')
    expect(kind.required).toBe(true)
    expect([...kind.options].map((option) => option.text)).not.toContain('Temperatura')
    fireEvent.change(kind, { target: { value: 'leak' } })
    expect(screen.getByLabelText<HTMLSelectElement>('Nível de risco').value).toBe('suspect')
    fireEvent.click(screen.getByRole('button', { name: 'Fechar' }))
    // A conexão caiu com a janela fechada.
    connection = home({ status: { state: 'error', detail: 'O Home Assistant não respondeu.', version: null, since: null } })
    fireEvent.click(screen.getByRole('button', { name: 'Adicionar sensor' }))
    const box = screen.getByRole('dialog')
    expect(await within(box).findByText('O Home Assistant não respondeu.')).toBeTruthy()
    expect(within(box).getByRole('link', { name: 'Abrir a conexão' }).getAttribute('href')).toBe('/configuracoes/home-assistant')
  })

  it('edita, exclui e acompanha na hora o que cada sensor diz', async () => {
    fake.routes['PUT /api/v1/sensors/s2'] = (init) => [200, { ...oven, ...JSON.parse(String(init!.body)) }]
    fake.routes['DELETE /api/v1/sensors/s1'] = reply(null, 204)
    await openPanel('/configuracoes/ambiente')
    const row = async (name: string) => (await screen.findByRole('heading', { name })).closest('li')!
    expect(within(await row('Fumaça da cozinha')).getByText('Normal')).toBeTruthy()
    expect(within(await row('Fumaça da cozinha')).getByText('Fumaça, Cozinha')).toBeTruthy()
    await waitFor(() => expect(fake.sockets).toHaveLength(1))
    act(() => tell('sensor.state', { id: 's1', state: 'on', value: null, changed_at: now() }))
    expect(await within(await row('Fumaça da cozinha')).findByText('Acionado')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Editar Forno' }))
    fireEvent.change(screen.getByLabelText('Avisar acima de (°C)'), { target: { value: '70' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar sensor' }))
    await waitFor(() => expect(fake.sent).toHaveLength(1))
    expect(fake.sent[0]!.body).toMatchObject({ name: 'Forno', limit: 70, external_id: 'sensor.forno' })
    expect(Object.keys(fake.sent[0]!.body as object)).not.toContain('live')

    fireEvent.click(screen.getByRole('button', { name: 'Excluir Fumaça da cozinha' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Excluir sensor' }))
    await waitFor(() => expect(fake.sent[1]?.call).toBe('DELETE /api/v1/sensors/s1'))
  })

  it('no painel, separa os acionados dos que não respondem', async () => {
    allow('live.view')
    sensors = [
      { ...smoke, live: live({ state: 'silent' }) },
      { ...oven, live: live({ state: 'on', value: 80 }) },
      { ...smoke, id: 's3', name: 'Garagem' },
      { ...smoke, id: 's4', name: 'Desligado', enabled: false },
    ]
    await openPanel('/')
    const panel = (await screen.findByRole('heading', { name: 'Sensores' })).closest('section')!
    expect(within(panel).getAllByRole('definition').map((item) => item.textContent)).toEqual(['1', '1', '1'])
    expect(within(panel).getAllByRole('listitem').map((item) => item.textContent)).toEqual(['Forno80 °C, acima de 60 °C', 'Fumaça da cozinhaNão responde'])
    expect(within(panel).queryByRole('link')).toBeNull()
  })
})

describe('fogo, fumaça e água', () => {
  usePanelServer()
  let events: BehaviorEvent[]

  beforeEach(() => {
    events = [burning()]
    allow('live.view', 'incidents.view', 'cameras.manage', 'zones.manage', 'settings.manage')
    fake.routes['GET /api/v1/cameras'] = reply([camera])
    fake.routes['GET /api/v1/environments'] = reply(places)
    fake.routes['GET /api/v1/zones'] = reply([])
    fake.routes['GET /api/v1/detection/status'] = reply(detection(analysis()))
    fake.routes['GET /api/v1/behavior/rules'] = reply([
      { key: 'intrusion', label: 'Entrada em área restrita', description: '', experimental: false, by_camera: false, family: 'behavior' },
      { key: 'fire', label: 'Possível fogo', description: '', experimental: false, by_camera: false, family: 'environment' },
    ])
    fake.routes['GET /api/v1/behavior/events'] = () => [200, { items: events, next: null }]
    fake.routes['GET /api/v1/behavior/events/e1'] = () => [200, events[0]]
    fake.routes['GET /api/v1/behavior/events/e1/scene'] = () => [200, { box: events[0]!.box }]
  })

  it('não aponta nada em uma foto que é de outro instante', async () => {
    fake.routes['GET /api/v1/behavior/events/e1/scene'] = reply({ box: null })
    await openPanel('/analise/comportamento?evento=e1')
    const box = await screen.findByRole('dialog')
    fireEvent.load(await within(box).findByRole('img', { name: 'Imagem da câmera Quintal' }))
    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([address]) => String(address).endsWith('/events/e1/scene'))).toBe(true))
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(box.querySelector('[data-region]')).toBeNull()
  })

  it('explica que só a câmera viu e, depois, que um sensor confirmou', async () => {
    await openPanel('/analise/comportamento?evento=e1')
    const box = await screen.findByRole('dialog')
    expect(await within(box).findByText('Não confirmado')).toBeTruthy()
    expect(within(box).getByText('Só a câmera viu. Nenhum sensor do mesmo lugar acionou.')).toBeTruthy()
    expect(within(box).getByRole('alert').textContent).toContain('193')
    expect(within(box).getByText(/não substitui um detector certificado/)).toBeTruthy()
    // A imagem inteira, com um contorno no fogo.
    const picture = within(box).getByRole('img', { name: 'Imagem da câmera Quintal' })
    expect(picture.getAttribute('src')).toBe('/api/v1/behavior/events/e1/photo.jpg')
    fireEvent.load(picture)
    await waitFor(() => expect(box.querySelector<HTMLElement>('[data-region]')!.style.left).toBe('20%'))

    events = [burning({ stage: 'confirmed', active: false, title: 'Fogo confirmado', confirmed_at: now() })]
    act(() => tell('behavior.event', { news: 'stage', event: events[0] }))
    expect(await within(box).findByText('Um sensor físico acionou.')).toBeTruthy()
    expect(within(box).queryByRole('alert')).toBeNull()
  })

  it('espera a foto de quem acabou de acontecer', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    try {
      await openPanel('/analise/comportamento?evento=e1')
      const box = await screen.findByRole('dialog')
      const photo = () => within(box).getByRole('img', { name: 'Imagem da câmera Quintal' })
      await waitFor(() => expect(photo()).toBeTruthy())
      fireEvent.error(photo())
      expect(within(box).getByText('A foto do momento aparece aqui em instantes.')).toBeTruthy()
      act(() => void vi.advanceTimersByTime(2100))
      expect(photo().getAttribute('src')).toBe('/api/v1/behavior/events/e1/photo.jpg?de-novo=1')
      fireEvent.load(photo())
      expect(within(box).queryByText('A foto do momento aparece aqui em instantes.')).toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })

  it('não insiste na foto de um acontecimento antigo', async () => {
    events = [burning({ active: false, started_at: '2026-12-01T10:00:00Z', occurred_at: '2026-12-01T10:00:00Z', ended_at: '2026-12-01T10:01:00Z' })]
    await openPanel('/analise/comportamento?evento=e1')
    const box = await screen.findByRole('dialog')
    fireEvent.error(await within(box).findByRole('img', { name: 'Imagem da câmera Quintal' }))
    expect(within(box).queryByRole('img', { name: 'Imagem da câmera Quintal' })).toBeNull()
  })

  it('mostra um sensor sem câmera por perto, e leva até ele', async () => {
    events = [burning({
      id: 'e1', rule: 'smoke_sensor', kind: 'sensor', camera_id: null, camera_name: null, sensor_id: 's1', sensor_name: 'Porão', box: null, clip_id: null,
      stage: 'confirmed', title: 'Sensor de fumaça acionado', text: 'O sensor “Porão” está acionado há 6 s.', details: {},
    })]
    await openPanel('/analise/comportamento')
    const row = (await screen.findByRole('button', { name: 'Sensor de fumaça acionado' })).closest('li')!
    expect(within(row).getByText('Cozinha')).toBeTruthy()
    fireEvent.click(within(row).getByRole('button'))
    const box = screen.getByRole('dialog')
    expect(within(box).getByText(/^Porão, /)).toBeTruthy()
    expect(within(box).queryByText('Situação')).toBeNull()
    expect(within(box).queryByRole('link', { name: 'Ver na gravação' })).toBeNull()
    expect(within(box).getByRole('link', { name: 'Ver os sensores' }).getAttribute('href')).toBe('/configuracoes/ambiente')
    // Dois sensores com o mesmo aviso são dois avisos.
    fireEvent.click(within(box).getByRole('button', { name: 'Fechar' }))
    act(() => {
      for (const [id, name] of [['i1', 'Porão'], ['i2', 'Sótão']] as const)
        tell('incident.updated', { news: 'new', incident: incident({ id, title: 'Sensor de fumaça acionado', sources: [{ kind: 'sensor', id, name }] }) })
    })
    const notices = within(screen.getByRole('region', { name: 'Avisos' })).getAllByRole('link')
    expect(notices.map((link) => link.textContent!.replace(/\d\d:\d\d/, ''))).toEqual(['Sensor de fumaça acionado, Sótão', 'Sensor de fumaça acionado, Porão'])
  })

  it('separa o filtro por comportamento e ambiente', async () => {
    await openPanel('/analise/comportamento')
    const filter = await screen.findByLabelText<HTMLSelectElement>('Tipo')
    await waitFor(() => expect(filter.options).toHaveLength(3))
    expect([...filter.querySelectorAll('optgroup')].map((group) => [group.label, group.children.length])).toEqual([['Comportamento', 1], ['Ambiente', 1]])
  })

  it('marca o fogo sobre o vídeo ao vivo e diz quando a câmera não está sendo vigiada', async () => {
    await openPanel('/cameras/c1')
    await waitFor(() => expect(document.querySelector('[data-hazards]')).toBeTruthy())
    const mark = document.querySelector<HTMLElement>('[data-hazards] > div')!
    // Onde está agora, e não onde começou.
    expect(mark.style.left).toBe('25%')
    expect(mark.textContent).toBe('Possível fogo')
    expect(await screen.findByText('Também procura fogo e fumaça.')).toBeTruthy()
    await waitFor(() => expect(fake.sockets).toHaveLength(1))
    act(() => tell('track.status', { id: 'c1', around: { state: 'error', detail: 'O modelo não abriu.', peaks: {} } }))
    expect(await screen.findByText('Sem procurar fogo e fumaça')).toBeTruthy()
    expect(screen.getByText('O modelo não abriu.')).toBeTruthy()
  })

  it('escolhe em cada câmera o que procurar e mostra a semelhança de agora', async () => {
    const own = { fire: 'normal', smoke: 'normal', water: 'off', notify: true }
    fake.routes['GET /api/v1/cameras/c1/options/environment'] = reply(own)
    fake.routes['PUT /api/v1/cameras/c1/options/environment'] = (init) => [200, JSON.parse(String(init!.body))]
    await openPanel('/configuracoes/cameras/c1')
    const panel = (await screen.findByRole('heading', { name: 'Fogo, fumaça e água' })).closest('section')!
    expect((await within(panel).findByRole('meter', { name: 'Fogo, semelhança agora' })).getAttribute('aria-valuenow')).toBe('12')
    expect(within(panel).queryByRole('meter', { name: 'Água no chão, semelhança agora' })).toBeNull()
    fireEvent.change(within(panel).getByLabelText('Água no chão'), { target: { value: 'high' } })
    fireEvent.change(within(panel).getByLabelText('Fumaça'), { target: { value: 'off' } })
    fireEvent.click(within(panel).getByRole('button', { name: 'Salvar' }))
    await waitFor(() => expect(fake.sent).toHaveLength(1))
    expect(fake.sent[0]!.body).toEqual({ fire: 'normal', smoke: 'off', water: 'high', notify: true })
  })
})
