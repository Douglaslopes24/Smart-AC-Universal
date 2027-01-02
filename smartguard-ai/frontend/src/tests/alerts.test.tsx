import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { describeAudit } from '@/features/system/audit-text'
import { identity, messageStatus } from '@/lib/alerts'
import { setTimezone } from '@/lib/format'
import type {
  AlertSettings, AuditEntry, BehaviorRule, ChannelState, MessageTemplate, Recipient, SentMessage, TelegramChat, WhatsAppChannel,
} from '@/lib/types'
import { camera, fake, incident, me, openPanel, reply, tell, usePanelServer } from './painel'

const allow = (...permissions: string[]) => {
  fake.routes['GET /api/v1/auth/me'] = reply({ ...me, permissions })
}
const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString()

const telegram = (changes: Partial<ChannelState> = {}): ChannelState => ({
  channel: 'telegram', label: 'Telegram', enabled: true, has_token: true,
  status: { state: 'online', detail: null, since: minutesAgo(90), simulation: false, info: { name: 'Alarme de casa', username: 'casa_bot' } }, ...changes,
})
const whatsapp = (changes: Partial<WhatsAppChannel> = {}): WhatsAppChannel => ({
  channel: 'whatsapp', label: 'WhatsApp', enabled: false, has_token: false, phone_id: '', account_id: '',
  status: { state: 'off', detail: null, since: null, simulation: false, info: {} }, ...changes,
})
const ana: Recipient = {
  id: 'r1', name: 'Ana', channel: 'telegram', address: '7001', enabled: true, min_level: 'suspect', off: [], camera_ids: [], schedules: [],
  always_critical: true, system: ['cameras', 'storage', 'server'], photo: true, video: true, can_answer: true, paused_until: null, problem: null,
  last_sent_at: null,
}
const message = (changes: Partial<SentMessage> = {}): SentMessage => ({
  id: 'm1', recipient_id: 'r1', recipient_name: 'Ana', channel: 'telegram', kind: 'incident', level: 'suspect', title: 'Entrada em área restrita: Jardim',
  body: 'SUSPEITO\nEntrada em área restrita: Jardim', happened_at: minutesAgo(6), incident_id: 'i1', status: 'sent', attempts: 1, next_at: minutesAgo(6),
  error: null, created_at: minutesAgo(6), sent_at: minutesAgo(6), media: 'photo', is_simulation: false, ...changes,
})
const bia: TelegramChat = { id: '7002', name: 'Bia Souza', group: false, username: 'bia', invited_at: minutesAgo(0), at: minutesAgo(0), recipient_id: null }
const rules: BehaviorRule[] = [
  { key: 'intrusion', label: 'Entrada em área restrita', description: '', experimental: false, by_camera: false, family: 'behavior', points: 35, theme: 'people' },
  { key: 'vehicle', label: 'Aproximação de veículo', description: '', experimental: false, by_camera: true, family: 'behavior', points: 10, theme: 'people' },
  { key: 'fire', label: 'Possível fogo', description: '', experimental: false, by_camera: true, family: 'environment', points: 75, theme: 'fire' },
]
const general: AlertSettings = { panel_url: '', repeat_minutes: 10, offline_minutes: 2, most_per_hour: 30, history_days: 90 }

describe('nomes', () => {
  beforeEach(() => setTimezone('America/Sao_Paulo'))

  it('diz até onde a mensagem chegou, sem prometer que foi entregue', () => {
    const say = (changes: Partial<SentMessage>) => messageStatus(message(changes))
    expect(say({})).toEqual({ tone: 'ok', text: 'Enviada' })
    expect(say({ channel: 'whatsapp' })).toEqual({ tone: 'ok', text: 'Aceita pelo WhatsApp' })
    expect(say({ status: 'waiting', attempts: 0 }).text).toBe('Na fila')
    expect(say({ status: 'waiting', attempts: 2, next_at: '2099-01-01T05:10:00Z' })).toEqual({ tone: 'attention', text: 'Nova tentativa às 02:10' })
    expect(say({ status: 'failed' })).toEqual({ tone: 'critical', text: 'Não saiu' })
    expect(say({ status: 'canceled' }).text).toBe('Não foi enviada')
  })
  it('mostra quem é o robô ou o número', () => {
    const number = { ...whatsapp().status, info: { phone: '+55 11 90000-0000', name: 'Casa' } }
    expect([identity(telegram().status), identity(number), identity(whatsapp().status)]).toEqual(['@casa_bot', '+55 11 90000-0000, Casa', ''])
  })
  it('conta na auditoria o que mudou', () => {
    const entry = (action: string, details: Record<string, unknown> = {}, entity_id = 'r1') =>
      describeAudit({ action, username: 'dono', entity_id, details } as AuditEntry)
    expect(entry('integration.updated', { enabled: true }, 'telegram')).toBe('dono configurou a conexão com o Telegram')
    expect(entry('integration.deleted', {}, 'whatsapp')).toBe('dono apagou a conexão com o WhatsApp')
    expect(entry('integration.templates', {}, 'whatsapp')).toBe('dono pediu à Meta a aprovação dos modelos de mensagem')
    expect(entry('recipient.created', { name: 'Ana' })).toBe('dono cadastrou "Ana" para receber alertas')
    expect(entry('recipient.paused', { name: 'Ana', until: '2026-05-10T05:34:10Z' })).toBe('dono silenciou os alertas de "Ana"')
    expect(entry('recipient.paused', { name: 'Ana', until: null })).toBe('dono voltou a enviar alertas para "Ana"')
  })
})

describe('alertas', () => {
  usePanelServer()
  let states: ChannelState[]
  let people: Recipient[]
  let messages: SentMessage[]
  let chats: TelegramChat[]
  let asked: URL[]

  beforeEach(() => {
    states = [telegram(), whatsapp()]
    people = [ana]
    messages = []
    chats = []
    asked = []
    allow('alerts.manage', 'settings.manage', 'live.view', 'incidents.view')
    fake.routes['GET /api/v1/cameras'] = reply([camera, { ...camera, id: 'c2', name: 'Garagem' }])
    fake.routes['GET /api/v1/behavior/rules'] = reply(rules)
    fake.routes['GET /api/v1/notifications/channels'] = () => [200, states]
    fake.routes['GET /api/v1/notifications/recipients'] = () => [200, people]
    fake.routes['GET /api/v1/notifications'] = (_, url) => {
      asked.push(url)
      return [200, { items: messages, next: null }]
    }
    fake.routes['GET /api/v1/system/settings/alerts'] = reply(general)
    fake.routes['PUT /api/v1/system/settings/alerts'] = (init) => [200, JSON.parse(String(init!.body))]
    fake.routes['GET /api/v1/integrations/telegram/chats'] = () => [200, chats]
    fake.routes['POST /api/v1/integrations/telegram/invite'] = reply({ person: 'https://t.me/casa_bot?start=abc', group: 'https://t.me/casa_bot?startgroup=abc' })
    fake.routes['POST /api/v1/notifications/recipients'] = (init) => {
      const saved = { ...ana, ...JSON.parse(String(init!.body)), id: 'r2' }
      people = [...people, saved]
      return [201, saved]
    }
  })
  const row = (name = 'Ana') => screen.findByRole('heading', { level: 3, name }).then((title) => title.closest('li')!)
  const sent = (call: string) => fake.sent.filter((item) => item.call === call).map((item) => item.body)
  const openForm = async () => {
    fireEvent.click(await screen.findByRole('button', { name: 'Acrescentar' }))
    return screen.findByRole('dialog')
  }

  it('sem nenhum aplicativo ligado, mostra por onde começar', async () => {
    states = [telegram({ enabled: false, has_token: false, status: whatsapp().status }), whatsapp()]
    people = []
    await openPanel('/configuracoes/alertas')
    expect(await screen.findByText('Ninguém recebe alertas no celular')).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Conectar o Telegram' }).getAttribute('href')).toBe('/configuracoes/telegram')
    expect(screen.queryByRole('button', { name: 'Acrescentar' })).toBeNull()
    expect(await screen.findByText('Nenhuma mensagem foi enviada ainda.')).toBeTruthy()
  })

  it('cadastra quem acabou de abrir o robô pelo código, sem digitar número nenhum', async () => {
    chats = [{ id: '7001', name: 'Ana', group: false, username: null, invited_at: minutesAgo(50), at: minutesAgo(50), recipient_id: 'r1' }]
    await openPanel('/configuracoes/alertas')
    const box = await openForm()
    expect(await within(box).findByRole('img', { name: 'Código que abre o robô no celular' })).toBeTruthy()
    expect(within(box).getByRole('link', { name: 'Abrir o robô neste aparelho' }).getAttribute('href')).toBe('https://t.me/casa_bot?start=abc')
    // Quem já está no cadastro não pode ser escolhido de novo.
    expect((await within(box).findByRole<HTMLInputElement>('radio', { name: /^Ana ?já está no cadastro$/ })).disabled).toBe(true)

    chats = [bia, ...chats]
    act(() => tell('notification.chat', { id: '7002' }))
    const choice = await within(box).findByRole<HTMLInputElement>('radio', { name: /^Bia Souza/ })
    await waitFor(() => expect(choice.checked).toBe(true))
    expect(within(box).getByLabelText<HTMLInputElement>('Nome').value).toBe('Bia Souza')

    fireEvent.change(within(box).getByLabelText('Incidentes a partir de'), { target: { value: 'critical' } })
    fireEvent.click(within(box).getByRole('checkbox', { name: 'Aproximação de veículo' }))
    fireEvent.click(within(box).getByRole('checkbox', { name: /^Falha no servidor/ }))
    fireEvent.click(within(box).getByRole('button', { name: 'Cadastrar' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(sent('POST /api/v1/notifications/recipients')).toEqual([
      {
        name: 'Bia Souza', channel: 'telegram', address: '7002', enabled: true, min_level: 'critical', off: ['vehicle'], camera_ids: [], schedules: [],
        always_critical: true, system: ['cameras', 'storage'], photo: true, video: true, can_answer: true,
      },
    ])
    expect(within(await row('Bia Souza')).getByText('Só o que é crítico, menos 1 tipo, em todas as câmeras, a qualquer hora')).toBeTruthy()
  })

  it('escolhe também quem já tinha aberto o robô antes, mas não quem só escreveu de novo', async () => {
    const before = { ...bia, invited_at: minutesAgo(90), at: minutesAgo(90) }
    chats = [before]
    await openPanel('/configuracoes/alertas')
    const box = await openForm()
    const choice = () => within(box).getByRole<HTMLInputElement>('radio', { name: /^Bia Souza/ })
    await within(box).findByText(/^@bia, escreveu há 1 h/)
    chats = [{ ...before, at: minutesAgo(5) }]
    act(() => tell('notification.chat', { id: '7002' }))
    await within(box).findByText(/^@bia, escreveu há [45] min/)
    expect(choice().checked).toBe(false)
    chats = [bia]
    act(() => tell('notification.chat', { id: '7002' }))
    await waitFor(() => expect(choice().checked).toBe(true))
  })

  it('em um grupo, os botões de resposta começam desligados', async () => {
    chats = [{ ...bia, id: '-100200', name: 'Família', group: true, username: null, invited_at: null }]
    await openPanel('/configuracoes/alertas')
    const box = await openForm()
    const answers = () => within(box).getByRole('switch', { name: /^Pode responder pelo Telegram/ }).getAttribute('aria-checked')
    expect(answers()).toBe('true')
    fireEvent.click(await within(box).findByRole('radio', { name: /^Família ?grupo, escreveu/ }))
    expect(answers()).toBe('false')
    expect(within(box).getByLabelText<HTMLInputElement>('Nome').value).toBe('Família')
  })

  it('pede a conversa e pelo menos uma câmera antes de salvar', async () => {
    await openPanel('/configuracoes/alertas')
    const box = await openForm()
    fireEvent.change(within(box).getByLabelText('Nome'), { target: { value: 'Caio' } })
    fireEvent.click(within(box).getByRole('radio', { name: 'Só as escolhidas' }))
    fireEvent.submit(box.querySelector('form')!)
    expect(await within(box).findByText('Escolha a conversa que vai receber.')).toBeTruthy()
    expect(within(box).getByText('Escolha pelo menos uma câmera.')).toBeTruthy()
    expect(fake.sent.filter(({ call }) => call.endsWith('/recipients'))).toEqual([])

    fireEvent.click(within(box).getByRole('button', { name: 'Digitar o número da conversa' }))
    fireEvent.change(within(box).getByLabelText('Número da conversa'), { target: { value: '7009' } })
    fireEvent.click(within(box).getByRole('checkbox', { name: 'Garagem' }))
    fireEvent.submit(box.querySelector('form')!)
    await waitFor(() => expect(sent('POST /api/v1/notifications/recipients')).toMatchObject([{ name: 'Caio', address: '7009', camera_ids: ['c2'] }]))
    expect(await screen.findByText('A partir de suspeito, em Garagem, a qualquer hora')).toBeTruthy()
  })

  it('no WhatsApp, mostra no campo o que o servidor recusou', async () => {
    states = [telegram(), whatsapp({ enabled: true, has_token: true, status: { ...telegram().status, info: { phone: '+55 11 90000-0000' } } })]
    fake.routes['POST /api/v1/notifications/recipients'] = reply(
      { error: { code: 'invalid', message: 'Confira os campos.', fields: { address: 'Inclua o código do país.' } } }, 422,
    )
    await openPanel('/configuracoes/alertas')
    const box = await openForm()
    fireEvent.click(within(box).getByRole('radio', { name: /^WhatsApp ?Conectado$/ }))
    expect(within(box).queryByRole('switch', { name: /^Pode responder/ })).toBeNull()
    expect(within(box).getByText('As fotos e os vídeos saem da sua rede e passam pelos servidores do WhatsApp.')).toBeTruthy()
    fireEvent.change(within(box).getByLabelText('Nome'), { target: { value: 'Caio' } })
    fireEvent.change(within(box).getByLabelText('Número do WhatsApp'), { target: { value: '99999-0000' } })
    fireEvent.submit(box.querySelector('form')!)
    expect(await within(box).findByText('Inclua o código do país.')).toBeTruthy()
    expect(within(box).getByLabelText('Número do WhatsApp').getAttribute('aria-invalid')).toBe('true')
  })

  it('edita sem perder o que a pessoa já tinha escolhido', async () => {
    people = [{ ...ana, off: ['fire'], camera_ids: ['c1'], schedules: [{ days: [0, 1], start: '22:00', end: '06:00' }], always_critical: false }]
    fake.routes['PUT /api/v1/notifications/recipients/r1'] = (init) => [200, { ...ana, ...JSON.parse(String(init!.body)) }]
    await openPanel('/configuracoes/alertas')
    expect(await within(await row()).findByText('A partir de suspeito, menos 1 tipo, em Quintal, em horários marcados')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Editar Ana' }))
    const box = await screen.findByRole('dialog')
    expect(within(box).getByText(/^Conversa de Ana/).textContent).toBe('Conversa de Ana (7001)')
    fireEvent.click(within(box).getByRole('switch', { name: /^Mandar o vídeo/ }))
    fireEvent.click(within(box).getByRole('button', { name: 'Salvar' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    const { id: _, paused_until: __, problem: ___, last_sent_at: ____, ...before } = people[0]!
    expect(sent('PUT /api/v1/notifications/recipients/r1')).toEqual([{ ...before, video: false }])
  })

  it('envia um teste e conta o que aconteceu com ele', async () => {
    const test = message({ id: 'm9', kind: 'test', title: 'Mensagem de teste', incident_id: null, status: 'waiting', attempts: 0, sent_at: null, media: null })
    fake.routes['POST /api/v1/notifications/recipients/r1/test'] = () => {
      messages = [test]
      return [202, test]
    }
    await openPanel('/configuracoes/alertas')
    const person = await row()
    fireEvent.click(within(person).getByRole('button', { name: 'Enviar um teste para Ana' }))
    await waitFor(() => expect(within(person).getByRole('status').textContent).toBe('Teste: na fila'))
    messages = [{ ...test, status: 'failed', error: 'A pessoa bloqueou o robô.' }]
    act(() => tell('notification.updated', { id: 'm9', recipient_id: 'r1', status: 'failed' }))
    await waitFor(() => expect(within(person).getByRole('status').textContent).toBe('Teste: não saiuA pessoa bloqueou o robô.'))
  })

  it('silencia por uma hora e volta a avisar', async () => {
    fake.routes['PUT /api/v1/notifications/recipients/r1/pause'] = (init) => {
      const { minutes } = JSON.parse(String(init!.body)) as { minutes: number }
      people = [{ ...ana, paused_until: minutes ? new Date(Date.now() + minutes * 60_000).toISOString() : null }]
      return [200, people[0]]
    }
    await openPanel('/configuracoes/alertas')
    const person = await row()
    expect(within(person).getByText('Recebendo')).toBeTruthy()
    fireEvent.click(within(person).getByRole('button', { name: 'Silenciar Ana por 1 hora' }))
    expect(await within(person).findByText(/^Silenciado até \d\d:\d\d$/)).toBeTruthy()
    fireEvent.click(within(person).getByRole('button', { name: 'Voltar a avisar Ana' }))
    expect(await within(person).findByText('Recebendo')).toBeTruthy()
    expect(sent('PUT /api/v1/notifications/recipients/r1/pause')).toEqual([{ minutes: 60 }, { minutes: 0 }])
  })

  it('explica por que alguém não está recebendo', async () => {
    people = [
      { ...ana, problem: 'A pessoa bloqueou o robô.' }, { ...ana, id: 'r2', name: 'Bia', enabled: false },
      { ...ana, id: 'r3', name: 'Caio', channel: 'whatsapp', address: '5511999990000' },
    ]
    await openPanel('/configuracoes/alertas')
    const blocked = await row()
    expect(within(blocked).getByText('Não está recebendo')).toBeTruthy()
    expect(within(blocked).getByText('A pessoa bloqueou o robô.')).toBeTruthy()
    expect(within(await row('Bia')).getByText('Desligado')).toBeTruthy()
    expect(within(await row('Caio')).getByText('O WhatsApp está desligado')).toBeTruthy()
    // Testar só faz sentido com um caminho aberto.
    expect(screen.getAllByRole('button', { name: /^Enviar um teste/ }).map((button) => button.getAttribute('aria-label'))).toEqual(['Enviar um teste para Ana'])
  })

  it('exclui só depois de confirmar', async () => {
    fake.routes['DELETE /api/v1/notifications/recipients/r1'] = () => {
      people = []
      return [204, null]
    }
    await openPanel('/configuracoes/alertas')
    await row()
    fireEvent.click(screen.getByRole('button', { name: 'Excluir Ana' }))
    const box = await screen.findByRole('dialog', { name: 'Excluir Ana?' })
    expect(sent('DELETE /api/v1/notifications/recipients/r1')).toEqual([])
    fireEvent.click(within(box).getByRole('button', { name: 'Excluir' }))
    expect(await screen.findByText('Ninguém recebe alertas no celular')).toBeTruthy()
  })

  it('lista os envios, filtra e tenta de novo o que não saiu', async () => {
    messages = [
      message({ id: 'm2', status: 'failed', error: 'O Telegram recusou o endereço.', sent_at: null, body: null, title: 'Possível fogo' }),
      message({ is_simulation: true }),
    ]
    fake.routes['POST /api/v1/notifications/m2/retry'] = () => {
      messages = [{ ...messages[0]!, status: 'waiting', attempts: 0, error: null }, messages[1]!]
      return [202, messages[0]]
    }
    await openPanel('/configuracoes/alertas')
    const failed = (await screen.findByRole('heading', { name: 'Possível fogo' })).closest('li')!
    expect(within(failed).getByText('O Telegram recusou o endereço.')).toBeTruthy()
    const good = screen.getByRole('heading', { name: 'Entrada em área restrita: Jardim' }).closest('li')!
    expect(good.textContent).toMatch(/Para Ana, pelo Telegram, \d\d:\d\d, com foto/)
    expect(within(good).getByText('Simulação')).toBeTruthy()
    expect(within(good).getByText(/^SUSPEITO/).textContent).toContain('Entrada em área restrita: Jardim')
    expect(within(good).queryByRole('button', { name: 'Tentar de novo' })).toBeNull()
    fireEvent.click(within(failed).getByRole('button', { name: 'Tentar de novo' }))
    expect(await within(failed).findByText('Na fila')).toBeTruthy()

    fireEvent.change(screen.getByLabelText('Mostrar'), { target: { value: 'failed' } })
    fireEvent.change(screen.getByLabelText('Para'), { target: { value: 'r1' } })
    await waitFor(() => expect(asked.at(-1)!.search).toContain('recipient_id=r1'))
    expect(asked.at(-1)!.searchParams.get('status')).toBe('failed')
  })

  it('guarda o endereço do painel que aparece nas mensagens', async () => {
    await openPanel('/configuracoes/alertas')
    fireEvent.click(await screen.findByRole('button', { name: /^Usar o endereço desta página/ }))
    fireEvent.change(screen.getByLabelText('Câmera sem imagem por (minutos)'), { target: { value: '5' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar' }))
    await waitFor(() => expect(sent('PUT /api/v1/system/settings/alerts')).toEqual([{ ...general, panel_url: location.origin, offline_minutes: 5 }]))
    expect(screen.queryByRole('button', { name: /^Usar o endereço desta página/ })).toBeNull()
  })

  it('quem cuida só dos alertas não vê os segredos nem os ajustes do servidor', async () => {
    allow('alerts.manage')
    await openPanel('/configuracoes')
    await row()
    expect(screen.queryByRole('link', { name: 'Ajustar o Telegram' })).toBeNull()
    expect(screen.queryByText('Regras para todos')).toBeNull()
    const menu = screen.getAllByRole('link').map((link) => link.getAttribute('href'))
    expect(menu).toContain('/configuracoes/alertas')
    expect(menu).not.toContain('/configuracoes/telegram')
  })

  it('avisa quando as mensagens vão para um servidor de testes', async () => {
    states = [telegram({ status: { ...telegram().status, simulation: true } }), whatsapp()]
    await openPanel('/configuracoes/alertas')
    expect(await screen.findByText('Ambiente de testes')).toBeTruthy()
    // A conexão cai e a tela conta na hora.
    act(() => tell('integration.status', { key: 'telegram', ...telegram().status, state: 'error', detail: 'O Telegram recusou o token.' }))
    expect(await screen.findByText('O Telegram recusou o token.')).toBeTruthy()
    expect(screen.queryByText('Ambiente de testes')).toBeNull()
  })

  it('mostra no incidente quem foi avisado', async () => {
    messages = [message()]
    allow('alerts.manage', 'incidents.view')
    fake.routes['GET /api/v1/incidents/i1'] = reply({ ...incident(), timeline: [], history: [] })
    await openPanel('/incidentes/i1')
    const panel = (await screen.findByRole('heading', { name: 'Alertas enviados' })).closest('section')!
    expect(await within(panel).findByText('Enviada')).toBeTruthy()
    expect(asked.at(-1)!.searchParams.get('incident_id')).toBe('i1')
  })

  it('não mostra no incidente quem foi avisado a quem não cuida dos alertas', async () => {
    allow('incidents.view')
    fake.routes['GET /api/v1/incidents/i1'] = reply({ ...incident(), timeline: [], history: [] })
    await openPanel('/incidentes/i1')
    expect(await screen.findByRole('heading', { name: 'Entrada em área restrita: Jardim' })).toBeTruthy()
    expect(screen.queryByText('Alertas enviados')).toBeNull()
    expect(asked).toEqual([])
  })
})

describe('Telegram e WhatsApp', () => {
  usePanelServer()
  let robot: ChannelState
  let number: WhatsAppChannel
  let templates: MessageTemplate[]

  beforeEach(() => {
    robot = telegram({ enabled: false, has_token: false, status: whatsapp().status })
    number = whatsapp()
    templates = [
      { kind: 'photo', name: 'smartguard_alerta_foto_v1', label: 'Alerta com foto', language: 'pt_BR', header: 'IMAGE', body: 'Alerta do SmartGuard em {{1}}.', example: ['Casa'], status: null, reason: null },
      { kind: 'text', name: 'smartguard_aviso_v1', label: 'Aviso sem imagem', language: 'pt_BR', header: null, body: 'Aviso em {{1}}.', example: ['Casa'], status: 'REJECTED', reason: 'O texto parece propaganda.' },
    ]
    allow('settings.manage')
    fake.routes['GET /api/v1/integrations/telegram'] = () => [200, robot]
    fake.routes['GET /api/v1/integrations/whatsapp'] = () => [200, number]
    fake.routes['GET /api/v1/integrations/whatsapp/templates'] = () => [200, templates]
  })

  it('conecta o robô e não mostra mais o token', async () => {
    fake.routes['PUT /api/v1/integrations/telegram'] = () => {
      robot = telegram({ status: { ...whatsapp().status, state: 'connecting' } })
      return [200, robot]
    }
    await openPanel('/configuracoes/telegram')
    const field = await screen.findByLabelText<HTMLInputElement>('Token')
    expect([field.type, field.required]).toEqual(['password', true])
    fireEvent.change(field, { target: { value: ' 123456:segredo-do-robo ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Conectar' }))
    expect(await screen.findByText('Conectando')).toBeTruthy()
    await waitFor(() => expect(field.value).toBe(''))
    expect(fake.sent).toEqual([{ call: 'PUT /api/v1/integrations/telegram', body: { enabled: true, token: '123456:segredo-do-robo' } }])
    expect([field.value, field.required, field.placeholder]).toEqual(['', false, 'Guardado'])
    expect(document.body.innerHTML).not.toContain('segredo-do-robo')

    act(() => tell('integration.status', { key: 'telegram', ...telegram().status }))
    expect((await screen.findByText('@casa_bot')).closest('p')!.textContent).toMatch(/^@casa_bot, conectado há 1 h/)
    expect(screen.getByRole('link', { name: 'Escolher quem recebe' })).toBeTruthy()
  })

  it('mostra que conectou mesmo quando o aviso chega antes da resposta', async () => {
    fake.routes['PUT /api/v1/integrations/telegram'] = () => {
      // O serviço conectou em milissegundos. A resposta do botão ainda traz a situação de antes.
      robot = telegram()
      tell('integration.status', { key: 'telegram', ...robot.status })
      return [200, telegram({ status: { ...whatsapp().status, state: 'connecting' } })]
    }
    await openPanel('/configuracoes/telegram')
    fireEvent.change(await screen.findByLabelText('Token'), { target: { value: '123456:segredo-do-robo' } })
    fireEvent.click(screen.getByRole('button', { name: 'Conectar' }))
    expect(await screen.findByText('Conectado')).toBeTruthy()
    expect(screen.getByText('@casa_bot')).toBeTruthy()
  })

  it('no celular, troca de seção pela lista', async () => {
    await openPanel('/configuracoes/telegram')
    const list = await screen.findByLabelText<HTMLSelectElement>('Seção')
    expect(list.value).toBe('telegram')
    expect([...list.options].map((option) => option.text)).toContain('Armazenamento')
    fireEvent.change(list, { target: { value: 'whatsapp' } })
    expect(await screen.findByRole('heading', { name: 'Modelos de mensagem' })).toBeTruthy()
    expect(list.value).toBe('whatsapp')
  })

  it('mostra por que o token não foi aceito', async () => {
    robot = telegram({ status: { ...telegram().status, state: 'error', detail: 'O Telegram recusou o token. Confira se ele foi copiado inteiro.', info: {} } })
    fake.routes['PUT /api/v1/integrations/telegram'] = reply(
      { error: { code: 'invalid', message: 'Confira os campos.', fields: { token: 'Isto não parece um token do BotFather.' } } }, 422,
    )
    await openPanel('/configuracoes/telegram')
    expect(await screen.findByText('O Telegram recusou o token. Confira se ele foi copiado inteiro.')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Token'), { target: { value: 'abc' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar conexão' }))
    expect(await screen.findByText('Isto não parece um token do BotFather.')).toBeTruthy()
  })

  it('no WhatsApp, guarda os números e pede a aprovação dos modelos', async () => {
    fake.routes['PUT /api/v1/integrations/whatsapp'] = (init) => {
      const { phone_id, account_id } = JSON.parse(String(init!.body)) as WhatsAppChannel
      number = whatsapp({ enabled: true, has_token: true, phone_id, account_id, status: { ...telegram().status, info: { phone: '+55 11 90000-0000', name: 'Casa' } } })
      return [200, number]
    }
    fake.routes['POST /api/v1/integrations/whatsapp/templates'] = () => {
      templates = templates.map((item) => (item.status ? item : { ...item, status: 'PENDING' }))
      return [202, null]
    }
    await openPanel('/configuracoes/whatsapp')
    fireEvent.change(await screen.findByLabelText('Identificação do número'), { target: { value: '1099 2233 4455' } })
    fireEvent.change(screen.getByLabelText('Identificação da conta'), { target: { value: '220011009988' } })
    fireEvent.change(screen.getByLabelText('Token'), { target: { value: 'EAAB-segredo' } })
    expect(screen.queryByRole('button', { name: 'Pedir a aprovação' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Conectar' }))
    expect(await screen.findByText('+55 11 90000-0000, Casa')).toBeTruthy()
    expect(fake.sent[0]!.body).toEqual({ enabled: true, phone_id: '109922334455', account_id: '220011009988', token: 'EAAB-segredo' })

    const refused = screen.getByRole('heading', { name: 'Aviso sem imagem' }).closest('li')!
    expect(refused.textContent).toContain('RecusadoO texto parece propaganda.')
    fireEvent.click(screen.getByRole('button', { name: 'Pedir a aprovação' }))
    expect(await screen.findByText('Em análise')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Pedir a aprovação' })).toBeNull()
  })

  it('apaga a conexão depois de confirmar', async () => {
    robot = telegram()
    fake.routes['DELETE /api/v1/integrations/telegram'] = () => {
      robot = telegram({ enabled: false, has_token: false, status: whatsapp().status })
      return [204, null]
    }
    await openPanel('/configuracoes/telegram')
    fireEvent.click(await screen.findByRole('button', { name: 'Apagar conexão' }))
    const box = await screen.findByRole('dialog', { name: 'Apagar a conexão com o Telegram?' })
    fireEvent.click(within(box).getByRole('button', { name: 'Apagar conexão' }))
    expect(await screen.findByRole('button', { name: 'Conectar' })).toBeTruthy()
    expect(vi.mocked(fetch).mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(true)
  })
})
