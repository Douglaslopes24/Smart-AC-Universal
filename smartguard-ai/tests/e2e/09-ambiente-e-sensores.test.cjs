/**
 * Sensores físicos pelo Home Assistant, do cadastro ao aviso. Funciona com a casa de testes de mentira
 * ("python -m tests.fakes.home_assistant") e com o Home Assistant de verdade, usando "tests/home-assistant/configuration.yaml".
 *   HOME_ASSISTANT        endereço visto pelo servidor, como http://casa.local:8123
 *   HOME_ASSISTANT_TOKEN  token que o SmartGuard usa
 *   HOUSE                 endereço visto por este teste, para mexer nos interruptores virtuais
 *   HOUSE_TOKEN           token de quem pode mexer neles. Sem ele, vale o mesmo
 */
const { test, before, after } = require('node:test')
const { assert, URL_BASE, openBrowser, openAs, login, until, assertFits, shot, call, timeline, addCamera } = require('./base.cjs')

const { HOME_ASSISTANT: HOME, HOME_ASSISTANT_TOKEN: TOKEN, HOUSE, HOUSE_TOKEN = TOKEN } = process.env
const skip = !HOME && 'sem HOME_ASSISTANT: falta a casa de testes'
const PLACE = 'Cozinha de testes'
const NAME = 'Câmera da cozinha'
let camera
let place

/** Mexe em um interruptor virtual, pela mesma conexão que os aplicativos do Home Assistant usam. */
function house(service, entity_id, service_data = {}) {
  const [domain, name] = service.split('.')
  return new Promise((resolve, reject) => {
    const socket = new WebSocket(`${HOUSE.replace(/^http/, 'ws')}/api/websocket`)
    const fail = (why) => reject(new Error(`a casa de testes não obedeceu: ${why}`))
    const clock = setTimeout(() => fail('sem resposta'), 10_000)
    socket.onerror = () => fail('sem conexão')
    socket.onmessage = ({ data }) => {
      const answer = JSON.parse(data)
      if (answer.type === 'auth_required') socket.send(JSON.stringify({ type: 'auth', access_token: HOUSE_TOKEN }))
      else if (answer.type === 'auth_ok') socket.send(JSON.stringify({ id: 1, type: 'call_service', domain, service: name, service_data, target: { entity_id } }))
      else if (answer.type === 'result' || answer.type === 'auth_invalid') {
        clearTimeout(clock)
        socket.close()
        if (answer.success) resolve()
        else fail(data)
      }
    }
  })
}
const turn = (name, on) => house(`input_boolean.turn_${on ? 'on' : 'off'}`, `input_boolean.${name}`)
const events = async (page, query = '') => (await call(page, 'GET', `/behavior/events?${query}`)).items
const sensorRow = (page, name) => page.locator(`[data-sensor="${name}"]`)

before(async () => {
  if (skip) return
  for (const name of ['fumaca_cozinha', 'agua_lavanderia', 'gas_cozinha', 'pilha_cozinha']) await turn(name, false)
  const { browser, page } = await openBrowser()
  try {
    await login(page)
    for (const sensor of await call(page, 'GET', '/sensors')) await call(page, 'DELETE', `/sensors/${sensor.id}`)
    await call(page, 'DELETE', '/integrations/home-assistant')
    place = (await call(page, 'POST', '/environments', { name: PLACE })).id
    camera = await addCamera(page, NAME)
    await call(page, 'PATCH', `/cameras/${camera}`, { environment_id: place })
  } finally {
    await browser.close()
  }
})

after(async () => {
  if (skip) return
  await turn('fumaca_cozinha', false)
  await turn('pilha_cozinha', false)
})

test('conecta o Home Assistant e explica o que deu errado', { skip }, async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/configuracoes/home-assistant`)
    await page.getByLabel('Endereço').fill('http://localhost:8123')
    await page.getByLabel('Token de acesso').fill('token-errado')
    await page.getByRole('button', { name: 'Conectar' }).click()
    await page.getByText('Este endereço é do próprio servidor', { exact: false }).waitFor()
    await page.getByLabel('Endereço').fill(HOME)
    await page.getByRole('button', { name: 'Conectar' }).click()
    await page.getByText('O Home Assistant recusou o token.', { exact: false }).waitFor()
    await shot(page, 'home-assistant-recusado-computador')

    await page.getByLabel('Token de acesso').fill(TOKEN)
    await page.getByRole('button', { name: 'Salvar conexão' }).click()
    await page.getByText('Conectado', { exact: true }).waitFor()
    await page.getByText('4 sensores podem ser usados', { exact: false }).waitFor()
    await shot(page, 'home-assistant-computador')
    // O token não volta para o navegador, nem na página nem nas respostas.
    const answer = JSON.stringify(await call(page, 'GET', '/integrations/home-assistant'))
    assert.ok(!answer.includes(TOKEN) && !(await page.content()).includes(TOKEN), 'o token voltou para o navegador')
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('cadastra os sensores e acompanha cada um na hora', { skip }, async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/configuracoes/ambiente`)
    await page.getByRole('button', { name: 'Adicionar sensor' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByRole('button', { name: /^Fumaça da cozinha/ }).waitFor()
    await shot(page, 'sensor-escolha-computador')
    await dialog.getByRole('button', { name: /^Fumaça da cozinha/ }).click()
    await dialog.getByLabel('Câmera que mostra o lugar').selectOption({ label: NAME })
    assert.equal(await dialog.getByLabel('Ambiente').inputValue(), place)
    await shot(page, 'sensor-novo-computador')
    await dialog.getByRole('button', { name: 'Cadastrar sensor' }).click()
    await sensorRow(page, 'Fumaça da cozinha').getByText('Normal', { exact: true }).waitFor()

    await page.getByRole('button', { name: 'Adicionar sensor' }).click()
    await dialog.getByRole('button', { name: /^Fumaça da cozinha.*já cadastrado$/, disabled: true }).waitFor()
    await dialog.getByRole('button', { name: /^Temperatura do forno/ }).click()
    await dialog.getByLabel(/^Avisar acima de/).fill('60')
    await dialog.getByLabel('Ambiente').selectOption({ label: PLACE })
    await dialog.getByRole('button', { name: 'Cadastrar sensor' }).click()
    const oven = sensorRow(page, 'Temperatura do forno')
    await oven.getByText('28 °C', { exact: true }).waitFor()
    await house('input_number.set_value', 'input_number.temperatura_forno', { value: 74.5 })
    await oven.getByText('74,5 °C, acima de 60 °C').waitFor()
    await house('input_number.set_value', 'input_number.temperatura_forno', { value: 28 })
    await oven.getByText('28 °C', { exact: true }).waitFor()

    // Sem pilha, o sensor não responde. Isso não pode parecer normal.
    await turn('pilha_cozinha', true)
    await sensorRow(page, 'Fumaça da cozinha').getByText('Não responde').waitFor()
    await shot(page, 'sensores-computador')
    await page.goto(URL_BASE)
    await page.getByRole('heading', { name: 'Sensores' }).waitFor()
    await page.getByText('Não responde').waitFor()
    await turn('pilha_cozinha', false)
    await page.getByText('Não responde').waitFor({ state: 'detached' })
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('um sensor acionado avisa na hora, guarda o vídeo da câmera do lugar e termina quando ele normaliza', { skip }, async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    // Com 20 s gravados, o vídeo do alerta tem de onde tirar o começo.
    await until('gravação', 90, async () => {
      const [first] = (await timeline(page, camera)).spans
      return first && Date.parse(first.ended_at) - Date.parse(first.started_at) > 20_000
    })
    const start = Date.now()
    await turn('fumaca_cozinha', true)
    const notice = page.getByRole('region', { name: 'Avisos' }).getByRole('link', { name: /Sensor de fumaça acionado/ })
    await notice.waitFor({ timeout: 8_000 })
    console.log(`# aviso na tela em ${((Date.now() - start) / 1000).toFixed(1)} s`)
    await notice.click()
    await page.getByRole('heading', { level: 1, name: 'Sensor de fumaça acionado' }).waitFor()
    await page.getByText('193', { exact: false }).waitFor()
    await page.getByText(/^O sensor “Fumaça da cozinha” (acabou de acionar|está acionado)/).waitFor()
    // A foto existe antes do vídeo.
    await until('foto', 20, () => page.locator('main img').first().evaluate((img) => img.naturalWidth > 20))
    await shot(page, 'sensor-acionado-computador')

    const [event] = await events(page, 'rule=smoke_sensor&limit=1')
    assert.deepEqual([event.stage, event.level, event.camera_id, event.environment_name], ['confirmed', 'critical', camera, PLACE])
    await turn('fumaca_cozinha', false)
    const ended = await until('fim do acontecimento', 30, async () => {
      const [now] = await events(page, 'rule=smoke_sensor&limit=1')
      return !now.active && now
    })
    assert.match(ended.text, /ficou acionado por \d+ s/)
    await page.getByText('193', { exact: false }).waitFor({ state: 'detached' })
    await until('vídeo', 120, async () => {
      const clip = await call(page, 'GET', `/clips/${event.clip_id}`)
      assert.notEqual(clip.status, 'failed', clip.error)
      return clip.status === 'ready'
    })
    const video = page.locator('main video')
    await until('tocar o vídeo', 15, () => video.evaluate((v) => v.played.length > 0 && v.currentTime > v.played.start(0) + 1))
    // Um incidente só, crítico, e por isso guardado por mais tempo.
    const incident = await call(page, 'GET', `/incidents/${new URL(page.url()).pathname.split('/').pop()}`)
    assert.deepEqual([incident.theme, incident.level, incident.environment_name], ['fire', 'critical', PLACE])
    assert.ok(incident.score >= 80 && Date.parse(incident.keep_until) > Date.now() + 300 * 86_400_000, JSON.stringify(incident.reasons))
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('escolhe o que procurar na câmera, e cada perfil vê o que pode', { skip }, async () => {
  const { browser, page, problems } = await openBrowser('celular')
  try {
    await login(page)
    await page.goto(`${URL_BASE}/configuracoes/cameras/${camera}`)
    const panel = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Fogo, fumaça e água' }) })
    await panel.getByLabel('Água no chão').selectOption('high')
    await panel.getByRole('button', { name: 'Salvar' }).click()
    await page.getByText('Fogo, fumaça e água atualizados').waitFor()
    await page.reload()
    await until('a escolha guardada', 10, async () => (await panel.getByLabel('Água no chão').inputValue()) === 'high')
    await panel.scrollIntoViewIfNeeded()
    await shot(page, 'camera-ambiente-celular')
    for (const path of ['/configuracoes/ambiente', '/configuracoes/home-assistant', `/configuracoes/cameras/${camera}`, '/analise/comportamento']) {
      await page.goto(`${URL_BASE}${path}`)
      await page.waitForLoadState('networkidle')
      await assertFits(page, path)
    }
    await page.goto(`${URL_BASE}/configuracoes/ambiente`)
    await sensorRow(page, 'Fumaça da cozinha').waitFor()
    await shot(page, 'sensores-celular')

    const guest = await openAs(page, 'viewer')
    try {
      await guest.page.getByRole('heading', { name: 'Sensores' }).waitFor()
      const refused = await guest.page.evaluate(() =>
        Promise.all(['/api/v1/integrations/home-assistant', '/api/v1/integrations/home-assistant/sensors'].map((url) => fetch(url).then((r) => r.status))))
      assert.deepEqual(refused, [403, 403])
      assert.deepEqual(guest.problems, [])
    } finally {
      await guest.close()
    }
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('desligar e apagar a conexão deixa os sensores sem informação, e não como normais', { skip }, async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/configuracoes/home-assistant`)
    await page.getByRole('button', { name: 'Apagar conexão' }).click()
    await page.getByRole('dialog').getByRole('button', { name: 'Apagar conexão' }).click()
    await page.getByText('Conexão apagada').waitFor()
    assert.equal(await page.getByLabel('Endereço').inputValue(), '')
    await page.goto(`${URL_BASE}/configuracoes/ambiente`)
    await sensorRow(page, 'Fumaça da cozinha').getByText('Sem informação').waitFor()
    for (const name of ['Fumaça da cozinha', 'Temperatura do forno']) {
      await page.getByRole('button', { name: `Excluir ${name}` }).click()
      await page.getByRole('dialog').getByRole('button', { name: 'Excluir sensor' }).click()
      await sensorRow(page, name).waitFor({ state: 'detached' })
    }
    await page.getByText('Nenhum sensor cadastrado').waitFor()
    // O que aconteceu continua no histórico.
    assert.ok((await events(page, 'rule=smoke_sensor&limit=1')).length === 1)
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})
