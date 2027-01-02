/**
 * Alertas no celular, do robô conectado ao botão tocado. Os celulares são os de mentira ("tests/fakes/phones.py"), e quem
 * recebe responde pela página deles, tocando nos mesmos botões que o Telegram mostraria.
 *   PHONES  endereço dessa página, como http://127.0.0.1:8090. O SmartGuard precisa estar usando os mesmos celulares
 */
const { test, before, after } = require('node:test')
const { assert, URL_BASE, openBrowser, openAs, login, until, assertFits, shot, request, call, addCamera } = require('./base.cjs')

const { PHONES } = process.env
const skip = !PHONES && 'sem PHONES: faltam os celulares de mentira'
const TOKEN = '123456789:AAE-token-de-teste-do-smartguard_123'
const BUSINESS = { phone: '106540352242922', account: '102290129340398', token: 'EAAG-token-de-teste-do-smartguard-0123456789' }
const [ANA, FAMILY] = [70_001, -70_002]
const GATE = 'Portão dos alertas'
const HALL = 'Corredor dos alertas'
let gate
let hall
let general

const act = async (action, body = {}) => {
  const response = await fetch(`${PHONES}/do/${action}`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) })
  assert.ok(response.ok, `os celulares recusaram "${action}"`)
}
const phones = () => fetch(`${PHONES}/state`).then((response) => response.json())
const arrived = async (chat) => (await phones()).telegram.chats.find(({ id }) => id === chat)?.messages ?? []
const row = (page, name) => page.locator(`[data-recipient="${name}"]`)
const channel = (page, name) => page.locator(`[data-channel="${name}"]`)
const section = (page, name) => page.locator('section').filter({ has: page.getByRole('heading', { name, exact: true }) })

before(async () => {
  if (skip) return
  await act('reset')
  const { browser, page } = await openBrowser()
  try {
    await login(page)
    general = await call(page, 'GET', '/system/settings/alerts')
    for (const { id } of await call(page, 'GET', '/notifications/recipients')) await call(page, 'DELETE', `/notifications/recipients/${id}`)
    for (const name of ['telegram', 'whatsapp']) await request(page, 'DELETE', `/integrations/${name}`)
    gate = await addCamera(page, GATE)
    hall = await addCamera(page, HALL)
  } finally {
    await browser.close()
  }
})

after(async () => {
  if (skip) return
  const { browser, page } = await openBrowser()
  try {
    await login(page)
    if (general) await call(page, 'PUT', '/system/settings/alerts', general)
  } finally {
    await browser.close()
  }
})

test('conecta o robô, explica o token errado e diz que é um ambiente de testes', { skip }, async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/configuracoes/alertas`)
    await page.getByText('Ninguém recebe alertas no celular').waitFor()
    await channel(page, 'telegram').getByRole('link', { name: 'Conectar o Telegram' }).click()
    const token = page.getByLabel('Token', { exact: true })
    await token.fill('123')
    await page.getByRole('button', { name: 'Conectar', exact: true }).click()
    await page.getByText(/Copie inteiro|token não parece/i).first().waitFor()
    await token.fill(`${TOKEN}x`)
    await page.getByRole('button', { name: 'Conectar', exact: true }).click()
    await page.getByText(/O Telegram recusou o token/).waitFor()
    await shot(page, 'telegram-token-errado-computador')
    await token.fill(TOKEN)
    await page.getByRole('button', { name: 'Salvar conexão' }).click()
    await page.getByText('@casa_de_teste_bot').waitFor()
    await page.getByText('Ambiente de testes').waitFor()
    await shot(page, 'telegram-conectado-computador')
    // O token só vai, nunca volta.
    for (const address of ['/integrations/telegram', '/notifications/channels', '/system/audit?limit=20'])
      assert.ok(!JSON.stringify(await call(page, 'GET', address)).includes('AAE-token'), address)
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('cadastra pelo código, e o teste chega ao celular', { skip }, async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/configuracoes/alertas`)
    await page.getByRole('button', { name: 'Acrescentar' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByRole('img', { name: /Código que abre o robô/ }).waitFor()
    // O celular lê o código, abre o robô e a pessoa toca em Iniciar.
    const address = new URL(await dialog.getByRole('link', { name: 'Abrir o robô neste aparelho' }).getAttribute('href'))
    assert.equal(address.origin + address.pathname, 'https://t.me/casa_de_teste_bot')
    await act('write', { chat: ANA, text: `/start ${address.searchParams.get('start')}`, name: 'Ana de Testes', username: 'ana_testes' })
    await dialog.locator('[data-chats]').getByRole('radio', { name: /Ana de Testes/, checked: true }).waitFor()
    assert.equal(await dialog.getByLabel('Nome', { exact: true }).inputValue(), 'Ana de Testes')
    await dialog.getByLabel('Só as escolhidas').check()
    for (const name of [GATE, HALL]) await dialog.getByRole('checkbox', { name }).check()
    await shot(page, 'cadastro-alertas-computador')
    await dialog.getByRole('button', { name: 'Cadastrar' }).click()
    await row(page, 'Ana de Testes').getByText('Recebendo').waitFor()
    await page.getByRole('button', { name: 'Enviar um teste para Ana de Testes' }).click()
    await row(page, 'Ana de Testes').getByText('Teste: enviada').waitFor()
    const test = await until('o teste no celular', 10, async () => (await arrived(ANA)).find(({ text }) => text.includes('Funcionou')))
    assert.match(test.text, /TESTE SMARTGUARD AI/)

    // Num grupo, qualquer um poderia tocar nos botões: eles só aparecem se alguém ligar.
    await page.getByRole('button', { name: 'Acrescentar' }).click()
    const group = new URL(await dialog.getByRole('link', { name: 'Pôr o robô em um grupo' }).getAttribute('href'))
    await act('write', { chat: FAMILY, text: `/start ${group.searchParams.get('startgroup')}`, name: 'Ana de Testes', group: 'Família de Testes' })
    await dialog.locator('[data-chats]').getByRole('radio', { name: /Família de Testes/, checked: true }).waitFor()
    assert.equal(await dialog.getByLabel(/Pode responder pelo Telegram/).isChecked(), false)
    await dialog.getByLabel('Só as escolhidas').check()
    await dialog.getByRole('checkbox', { name: GATE }).check()
    await dialog.getByRole('button', { name: 'Cadastrar' }).click()
    await row(page, 'Família de Testes').getByText('Recebendo').waitFor()

    // O atalho das mensagens, e uma câmera que cai: o aviso dela vem no próximo teste.
    await page.getByLabel('Endereço do painel').fill(URL_BASE.replace('localhost', '127.0.0.1'))
    await page.getByLabel('Câmera sem imagem por (minutos)').fill('1')
    await section(page, 'Regras para todos').getByRole('button', { name: 'Salvar' }).click()
    await page.getByText('Configurações salvas').waitFor()
    await call(page, 'PATCH', `/cameras/${hall}`, { main_url: 'rtsp://simulador:8554/video/nao-existe.mp4' })
    await call(page, 'POST', `/cameras/${gate}/zones`, {
      name: 'Entrada dos alertas', kind: 'protected', level: 'suspect', points: [[0, 0.34], [0.3, 0.34], [1, 0.6], [1, 0.8], [0, 0.45]],
    })
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('o alerta chega com foto e vídeo, e um toque no celular confere o incidente', { skip }, async () => {
  const { browser, page, problems } = await openBrowser()
  const street = await openBrowser()
  try {
    await login(page)
    const alert = await until('o alerta no celular', 120, async () => (await arrived(ANA)).find(({ text }) => /Risco: \d+\/100/.test(text)))
    assert.match(alert.text, new RegExp(`ALERTA SMARTGUARD AI[^]*Câmera: ${GATE}[^]*Horário: [^]*Evento: [^]*Entrada dos alertas`))
    assert.equal(alert.media?.kind, 'photo')
    const video = await until('o vídeo no celular', 150, async () => (await arrived(ANA)).find(({ media, reply_to }) => media?.kind === 'video' && reply_to === alert.number))
    assert.ok(video.silent, 'o vídeo não precisa tocar de novo')
    const [family] = (await arrived(FAMILY)).filter(({ text }) => text.includes('Risco: '))
    assert.deepEqual(family.buttons.flat().map(({ text }) => text), ['Abrir no painel'])

    // No celular: a foto abre, o vídeo toca e o atalho leva ao incidente.
    await street.page.goto(PHONES)
    const phone = street.page.locator('section').filter({ has: street.page.getByRole('heading', { name: 'Ana de Testes', exact: true }) })
    const bubble = phone.locator('.bubble').filter({ hasText: 'Risco: ' }).first()
    await until('a foto abrir', 10, () => bubble.locator('img').evaluate((img) => img.naturalWidth >= 640))
    await until('o vídeo abrir', 10, () => phone.locator('video').first().evaluate((v) => v.videoWidth >= 640 && v.duration > 5))
    await shot(street.page, 'celular-de-mentira')
    const link = await bubble.getByRole('link', { name: 'Abrir no painel' }).getAttribute('href')
    const id = link.split('/').at(-1)
    await page.goto(`${URL_BASE}/incidentes/${id}`)
    await section(page, 'Alertas enviados').locator('[data-message=video]').first().waitFor()
    await shot(page, 'incidente-com-alertas-computador')

    await bubble.getByRole('button', { name: 'Era algo normal' }).click()
    await section(page, 'Conferência').getByText(/Ana de Testes \(Telegram\)/).waitFor()
    assert.equal((await call(page, 'GET', `/incidents/${id}`)).review, 'harmless')
    // A resposta aparece para todos os que receberam, e não resta botão para responder de novo.
    await until('a resposta nos dois celulares', 40, async () => {
      const [mine, theirs] = [(await arrived(ANA)).find(({ number }) => number === alert.number), (await arrived(FAMILY)).find(({ number }) => number === family.number)]
      return /Ana de Testes/.test(mine.text) && /Ana de Testes/.test(theirs.text) && !mine.buttons.flat().some(({ text }) => text === 'Era algo normal')
    })
    const reviewed = (await call(page, 'GET', '/system/audit?limit=50')).items.find(({ action, entity_id }) => action === 'incident.reviewed' && entity_id === id)
    assert.equal(reviewed.username, 'Ana de Testes (Telegram)')

    // Quem abre o atalho sem ter entrado passa pela senha e cai no incidente.
    await street.page.goto(link)
    await street.page.getByLabel('Usuário').fill('dono')
    await street.page.getByLabel('Senha').fill('senha errada')
    await street.page.getByRole('button', { name: 'Entrar' }).click()
    await street.page.getByText(/incorretos/).waitFor()
    assert.ok(street.page.url().endsWith(`/incidentes/${id}`))
    assert.deepEqual(problems, [])
  } finally {
    await street.browser.close()
    await browser.close()
  }
})

test('avisa da câmera sem imagem e da volta dela', { skip }, async () => {
  const { browser, page } = await openBrowser()
  try {
    await login(page)
    const off = await until('o aviso da queda', 120, async () => (await arrived(ANA)).find(({ text }) => text.includes('sem imagem')))
    assert.match(off.text, new RegExp(HALL))
    assert.ok(!(await arrived(FAMILY)).some(({ text }) => text.includes(HALL)), 'o grupo não escolheu esta câmera')
    await call(page, 'PATCH', `/cameras/${hall}`, { main_url: 'rtsp://simulador:8554/video/pessoas.mp4' })
    await until('o aviso da volta', 90, async () => (await arrived(ANA)).find(({ text }) => text.includes('voltou') && text.includes(HALL)))
  } finally {
    await browser.close()
  }
})

test('quem bloqueia o robô aparece como não recebendo, e volta sozinho', { skip }, async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/configuracoes/alertas`)
    await page.getByRole('button', { name: 'Silenciar Ana de Testes por 1 hora' }).click()
    await row(page, 'Ana de Testes').getByText(/Silenciado até/).waitFor()
    await page.getByRole('button', { name: 'Voltar a avisar Ana de Testes' }).click()
    await row(page, 'Ana de Testes').getByText('Recebendo').waitFor()
    await act('block', { chat: ANA })
    await row(page, 'Ana de Testes').getByText('Não está recebendo').waitFor()
    await row(page, 'Ana de Testes').getByText(/bloqueou o robô/).waitFor()
    await shot(page, 'alertas-bloqueado-computador')
    await act('block', { chat: ANA, unblock: true })
    await row(page, 'Ana de Testes').getByText('Recebendo').waitFor()
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('o WhatsApp pede a aprovação dos modelos e passa a usá-los sozinho', { skip }, async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/configuracoes/whatsapp`)
    await page.getByLabel('Identificação do número').fill(BUSINESS.phone)
    await page.getByLabel('Identificação da conta').fill(BUSINESS.account)
    await page.getByLabel('Token', { exact: true }).fill(BUSINESS.token)
    await page.getByRole('button', { name: 'Conectar', exact: true }).click()
    await page.getByText('+55 11 5555-0100').first().waitFor()
    await page.getByRole('button', { name: 'Pedir a aprovação' }).click()
    const templates = page.locator('[data-template]')
    await until('os três em análise', 15, async () => (await templates.getByText('Em análise').count()) === 3)
    await act('approve')
    await until('os três aprovados', 90, async () => (await templates.getByText('Aprovado').count()) === 3)
    await shot(page, 'whatsapp-computador')

    await page.goto(`${URL_BASE}/configuracoes/alertas`)
    await page.getByRole('button', { name: 'Acrescentar' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByRole('radio', { name: /WhatsApp/ }).check()
    await dialog.getByLabel('Número do WhatsApp').fill('(11) 99999-0000')
    await dialog.getByLabel('Nome', { exact: true }).fill('Rui de Testes')
    await dialog.getByLabel('Só as escolhidas').check()
    await dialog.getByRole('checkbox', { name: GATE }).check()
    await dialog.getByRole('button', { name: 'Cadastrar' }).click()
    await dialog.getByText(/código do país/).last().waitFor()
    await dialog.getByLabel('Número do WhatsApp').fill('+55 (11) 99999-0000')
    await dialog.getByRole('button', { name: 'Cadastrar' }).click()
    await page.getByRole('button', { name: 'Enviar um teste para Rui de Testes' }).click()
    // "Entregue" não aparece: a Meta só conta isso a servidores abertos na internet.
    await row(page, 'Rui de Testes').getByText('Teste: aceita pelo WhatsApp').waitFor()
    const message = await until('o teste no WhatsApp', 10, async () => (await phones()).whatsapp.messages.find(({ to }) => to === '5511999990000'))
    assert.ok(message.template?.startsWith('smartguard_') && message.delivered, JSON.stringify(message))
    await shot(page, 'alertas-computador')
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('só quem administra alcança os alertas, e no celular tudo cabe na tela', { skip }, async () => {
  const admin = await openBrowser('celular')
  const sessions = []
  try {
    const { page, problems } = admin
    await login(page)
    for (const [address, ready, name] of [
      ['/configuracoes/alertas', row(page, 'Ana de Testes'), 'alertas'],
      ['/configuracoes/telegram', page.getByText('@casa_de_teste_bot'), 'telegram'],
      ['/configuracoes/whatsapp', page.locator('[data-template]'), 'whatsapp'],
    ]) {
      await page.goto(URL_BASE + address)
      await ready.first().waitFor()
      await assertFits(page, address)
      await shot(page, `${name}-celular`)
    }
    await page.goto(`${URL_BASE}/configuracoes/alertas`)
    await page.getByRole('button', { name: 'Acrescentar' }).tap()
    await page.getByRole('dialog').getByRole('button', { name: 'Cadastrar' }).waitFor()
    await assertFits(page, 'Cadastro de quem recebe')
    for (const role of ['operator', 'viewer']) {
      const person = await openAs(page, role, 'celular')
      sessions.push(person)
      for (const address of ['/notifications/channels', '/notifications/recipients', '/notifications', '/integrations/telegram', '/integrations/whatsapp'])
        assert.equal((await request(person.page, 'GET', address)).status, 403, `${role} ${address}`)
      await person.page.goto(`${URL_BASE}/configuracoes/alertas`)
      await person.page.getByText(/não tem acesso|não tem permissão/i).first().waitFor()
    }
    assert.deepEqual(problems, [])
  } finally {
    for (const session of sessions) await session.close()
    await admin.browser.close()
  }
})
