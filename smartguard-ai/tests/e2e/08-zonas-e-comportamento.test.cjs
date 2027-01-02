/** Zonas desenhadas de verdade sobre a imagem, e o que o sistema percebe nelas. Usa uma câmera com vídeo simulado. */
const { test, before } = require('node:test')
const {
  assert, URL_BASE, openBrowser, openAs, login, until, assertFits, shot, request, call, timeline, clock, replayState, addCamera,
} = require('./base.cjs')

const NAME = 'Jardim das zonas'
let camera
let path
/** Uma entrada na zona depois de haver 15 s de gravação: antes disso o vídeo não teria de onde tirar o começo. */
let entrance

/** Ponto da imagem da câmera, entre 0 e 1, em pixels da página. */
const at = async (page, [x, y]) => {
  const box = await page.locator('[data-canvas]').boundingBox()
  return [box.x + x * box.width, box.y + y * box.height]
}
const openEditor = async (page, query = '') => {
  await page.goto(`${URL_BASE}/cameras/${camera}/zonas${query}`)
  await page.waitForFunction(() => document.querySelector('[data-canvas] img')?.naturalWidth > 0, null, { timeout: 20_000 })
}
const pick = async (page, kind) => {
  await page.getByRole('button', { name: 'Nova zona' }).click()
  await page.getByRole('button', { name: new RegExp(`^${kind}`) }).click()
}
const save = async (page, name) => {
  await page.getByRole('button', { name: 'Salvar zona' }).click()
  await page.getByText(`Zona “${name}” salva`).waitFor()
}
const saved = async (page, name) => (await call(page, 'GET', `/zones?camera_id=${camera}`)).find((zone) => zone.name === name)
const assertNear = (points, wanted, what) =>
  assert.ok(points.length === wanted.length && points.every(([x, y], i) => Math.hypot(x - wanted[i][0], y - wanted[i][1]) < 0.015), `${what}: ${JSON.stringify(points)}`)
const happened = async (page, query = '') => (await call(page, 'GET', `/behavior/events?camera_id=${camera}${query}`)).items

before(async () => {
  const { browser, page } = await openBrowser()
  try {
    await login(page)
    camera = await addCamera(page, NAME)
    // O caminho por onde as pessoas do vídeo passam.
    path = await call(page, 'POST', `/cameras/${camera}/zones`, {
      name: 'Caminho', kind: 'protected', level: 'suspect', points: [[0, 0.34], [0.3, 0.34], [1, 0.6], [1, 0.8], [0, 0.45]],
    })
    await until('análise', 60, async () => (await call(page, 'GET', '/detection/status')).cameras[camera]?.state === 'active')
    entrance = await until('alguém entrar na zona', 90, async () => {
      const [first] = (await timeline(page, camera)).spans
      const late = first && Date.parse(first.started_at) + 17_000
      return late && (await happened(page, '&rule=intrusion&limit=50')).findLast((event) => event.clip_id && Date.parse(event.occurred_at) > late)
    })
  } finally {
    await browser.close()
  }
})

test('desenha com o mouse, guarda, muda, desativa e exclui', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/cameras/${camera}`)
    await page.getByRole('link', { name: 'Editar', exact: true }).click()
    await openEditor(page)

    const corners = [[0.6, 0.2], [0.9, 0.25], [0.85, 0.45], [0.62, 0.4]]
    await pick(page, 'Zona de acesso')
    for (const corner of [...corners, corners[0]]) await page.mouse.click(...(await at(page, corner)))
    await page.getByLabel('Nome').fill('Portão da garagem')
    await shot(page, 'zona-nova-computador')
    await save(page, 'Portão da garagem')
    const gate = await saved(page, 'Portão da garagem')
    assertNear(gate.points, corners, 'os cantos tocados')
    assert.equal(gate.max_seconds, 30)

    await pick(page, 'Linha virtual')
    await page.getByRole('button', { name: 'Usar uma forma pronta' }).click()
    await page.getByLabel('Nome').fill('Muro')
    await page.getByRole('radio', { name: /^De A para B/ }).check()
    await save(page, 'Muro')
    assert.equal((await saved(page, 'Muro')).side, 'ab')

    // Depois de recarregar, tudo continua lá, e um ponto pode ser arrastado.
    await openEditor(page)
    const list = page.locator('[data-zone-list] li')
    await until('três zonas na lista', 10, async () => (await list.count()) === 3)
    await list.filter({ hasText: 'Portão da garagem' }).getByRole('button').first().click()
    const moved = [0.55, 0.12]
    await page.mouse.move(...(await at(page, corners[0])))
    await page.mouse.down()
    await page.mouse.move(...(await at(page, moved)), { steps: 6 })
    await page.mouse.up()
    await shot(page, 'zona-ajuste-computador')
    await save(page, 'Portão da garagem')
    assertNear((await saved(page, 'Portão da garagem')).points, [moved, ...corners.slice(1)], 'o canto arrastado')

    await list.filter({ hasText: 'Muro' }).getByRole('switch').click()
    await until('desativar', 10, async () => (await saved(page, 'Muro')).enabled === false)
    await shot(page, 'zonas-computador')

    // Sair com uma mudança pela metade pede confirmação.
    await list.filter({ hasText: 'Muro' }).getByRole('button').first().click()
    await page.getByLabel('Nome').fill('Muro dos fundos')
    await page.getByRole('link', { name: `Voltar para ${NAME}` }).click()
    await page.getByText('Sair sem salvar a zona?').waitFor()
    await page.getByRole('dialog').getByRole('button', { name: 'Cancelar' }).click()
    await page.getByRole('button', { name: 'Excluir', exact: true }).click()
    await page.getByRole('button', { name: 'Excluir zona' }).click()
    await page.getByText('Zona excluída').waitFor()
    await until('duas zonas na lista', 10, async () => (await list.count()) === 2)

    // Sobre o vídeo ao vivo, e escondidas quando a pessoa quiser.
    await page.goto(`${URL_BASE}/cameras/${camera}`)
    await until('zonas sobre o vídeo', 30, async () => (await page.locator('[data-zones="2"]').count()) === 1)
    await page.getByRole('button', { name: 'Zonas' }).click()
    assert.equal(await page.locator('[data-zones]').count(), 0)
    await call(page, 'DELETE', `/zones/${gate.id}`)
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('um acontecimento guarda foto e vídeo, com 15 s antes e 45 s depois, e abre no lugar certo da gravação', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    const event = entrance
    const clip = await until('vídeo do acontecimento', 140, async () => {
      const now = await call(page, 'GET', `/clips/${event.clip_id}`)
      assert.notEqual(now.status, 'failed', now.error)
      return now.status === 'ready' && now
    })
    const occurred = Date.parse(event.occurred_at)
    const [before, after] = [occurred - Date.parse(clip.started_at), Date.parse(clip.ended_at) - occurred]
    // Acontecimentos próximos dividem o mesmo vídeo. Ele começa antes do primeiro e termina depois do último.
    assert.ok(before >= 14_500 && before < 60_000, `o vídeo começa ${before / 1000} s antes`)
    assert.ok(after >= 45_000, `o vídeo termina ${after / 1000} s depois`)
    // A câmera tinha acabado de começar a gravar. Só pode faltar o que seria de antes disso.
    assert.deepEqual(clip.details.gaps.filter((gap) => Date.parse(gap.to) > Date.parse(clip.started_at)), [])

    await page.goto(`${URL_BASE}/analise/comportamento?camera=${camera}`)
    await page.locator('[data-events] li').first().waitFor()
    await page.getByText(/Uma pessoa entrou em “Caminho”/).first().waitFor()
    await shot(page, 'comportamento-computador')
    await page.goto(`${URL_BASE}/analise/comportamento?evento=${event.id}`)
    const dialog = page.getByRole('dialog')
    const video = dialog.locator('video')
    await until('tocar o vídeo', 15, () => video.evaluate((v) => v.played.length > 0 && v.currentTime > v.played.start(0) + 1 && v.videoWidth === 768))
    const [seconds, began] = await video.evaluate((v) => [v.duration, v.played.start(0)])
    assert.ok(Math.abs(seconds - (before + after) / 1000) < 3, `o vídeo tem ${seconds} s`)
    assert.ok(Math.abs(began - Math.max(0, before / 1000 - 15)) < 1.5, `o vídeo abriu aos ${began} s`)
    await until('foto', 10, () => dialog.locator('img').first().evaluate((img) => img.naturalWidth > 20))
    for (const text of ['Confirmado', 'Suspeito', 'Zona protegida']) await dialog.getByText(text, { exact: true }).first().waitFor()
    await shot(page, 'acontecimento-computador')

    await dialog.getByRole('link', { name: 'Ver na gravação' }).click()
    await replayState(page, 'ready')
    const opened = await clock(page)
    assert.ok(opened < occurred && opened > occurred - 12_000, `abriu ${(opened - occurred) / 1000} s depois do acontecimento`)
    await page.locator('[data-event=suspect]').first().waitFor()
    await shot(page, 'acontecimentos-na-linha-do-tempo')
    const time = await page.evaluate((iso) => new Date(iso).toLocaleTimeString('pt-BR', { timeZone: 'America/Sao_Paulo' }), event.occurred_at)
    const row = page.locator('[data-day-list] li').filter({ hasText: time }).first()
    await row.getByRole('button', { name: /^Entrada em área restrita/ }).click()
    await dialog.getByRole('button', { name: 'Ver na gravação' }).click()
    await dialog.waitFor({ state: 'hidden' })
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('avisa na hora em qualquer página e leva ao incidente, filtra e conta por zona', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.getByRole('link', { name: 'Sistema' }).first().click()
    await page.waitForURL('**/sistema')
    // O incidente em andamento já deu o aviso dele. Conferido como normal, a próxima pessoa começa outro, que avisa.
    for (const { id } of (await call(page, 'GET', `/incidents?camera_id=${camera}&open=true`)).items) {
      await call(page, 'PUT', `/incidents/${id}/review`, { review: 'harmless' })
    }
    // O vídeo simulado repete: alguém entra na zona várias vezes por minuto.
    const notice = page.getByRole('region', { name: 'Avisos' }).getByRole('link', { name: new RegExp(NAME) }).first()
    await notice.waitFor({ timeout: 90_000 })
    assert.match(await page.title(), /^\(\d+\) Sistema/)
    await shot(page, 'aviso-computador')
    await notice.click()
    await page.waitForURL('**/incidentes/*')
    await page.getByRole('heading', { name: 'De onde vêm os pontos' }).waitFor()

    // Do acontecimento também se chega ao incidente dele.
    await page.goto(`${URL_BASE}/analise/comportamento?evento=${entrance.id}`)
    await page.getByRole('dialog').getByRole('link', { name: 'Ver o incidente' }).waitFor()
    await page.keyboard.press('Escape')
    await page.getByLabel('Câmera', { exact: true }).selectOption({ label: NAME })
    await page.getByLabel('Zona', { exact: true }).selectOption({ label: 'Caminho' })
    await page.getByLabel('Nível').selectOption({ label: 'Suspeito ou mais' })
    await page.getByLabel('Tipo', { exact: true }).selectOption({ label: 'Entrada em área restrita' })
    await until('só o que foi pedido', 15, async () => {
      const rules = await page.locator('[data-events] li').evaluateAll((all) => all.map((row) => row.dataset.event))
      return rules.length > 0 && rules.every((rule) => rule === 'intrusion')
    })
    await page.getByLabel('Nível').selectOption({ label: 'Só crítico' })
    await page.getByText('Nada com esses filtros').waitFor()

    await page.goto(`${URL_BASE}/analise?camera=${camera}`)
    const totals = page.locator('[data-zone-totals] li').filter({ hasText: 'Caminho' })
    await until('entradas na zona', 30, async () => /\d+ entradas?Média/.test((await totals.textContent()) ?? ''))

    await page.goto(URL_BASE)
    const today = page.getByRole('link', { name: /^Suspeito: \d+ hoje$/ })
    await until('contagem do dia', 15, async () => Number(await today.textContent()) > 0)
    await shot(page, 'acontecimentos-no-painel')
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('os ajustes gerais e os da câmera são guardados', async () => {
  const { browser, page, problems } = await openBrowser()
  const before = { general: null }
  try {
    await login(page)
    before.general = await call(page, 'GET', '/system/settings/behavior')
    await page.goto(`${URL_BASE}/configuracoes/comportamento`)
    await page.getByLabel('Aproximações da mesma zona').fill('7')
    await page.getByRole('button', { name: 'Salvar', exact: true }).click()
    await page.getByText('Configurações salvas').waitFor()
    assert.deepEqual(await call(page, 'GET', '/system/settings/behavior'), { ...before.general, approaches: 7 })
    await page.getByText(/^O que o sistema procura: \d+ comportamentos$/).waitFor()
    await shot(page, 'ajustes-comportamento-computador')

    await page.goto(`${URL_BASE}/configuracoes/cameras/${camera}`)
    const panel = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Comportamento', exact: true }) })
    await panel.getByLabel('Parada no mesmo lugar por', { exact: true }).fill('5')
    await panel.getByRole('checkbox', { name: /^Movimento fora do comum/ }).uncheck()
    await panel.getByRole('button', { name: 'Salvar comportamento' }).click()
    await page.getByText('Comportamento atualizado').waitFor()
    const own = await call(page, 'GET', `/cameras/${camera}/options/behavior`)
    assert.deepEqual([own.standing_seconds, own.off], [300, ['unusual']])

    await page.goto(`${URL_BASE}/configuracoes/zonas`)
    const card = page.getByRole('link', { name: new RegExp(NAME) })
    await card.getByText('1 zona').waitFor()
    await shot(page, 'ajustes-zonas-computador')
    await card.click()
    await page.getByRole('heading', { name: `Zonas de ${NAME}` }).waitFor()
    assert.deepEqual(problems, [])
  } finally {
    if (before.general) await call(page, 'PUT', '/system/settings/behavior', before.general).catch(() => {})
    await browser.close()
  }
})

test('cada perfil alcança só o que pode', async () => {
  const admin = await openBrowser()
  const sessions = []
  try {
    await login(admin.page)
    const event = entrance
    const status = async (page, method, address, body) => (await request(page, method, address, body)).status
    const photo = (page) => page.evaluate((id) => fetch(`/api/v1/behavior/events/${id}/photo.jpg`).then((r) => r.status), event.id)

    const viewer = await openAs(admin.page, 'viewer', 'celular')
    sessions.push(viewer)
    await viewer.page.goto(`${URL_BASE}/cameras/${camera}`)
    await until('zonas para quem só assiste', 40, async () => (await viewer.page.locator('[data-zones="1"]').count()) === 1)
    assert.equal(await viewer.page.getByRole('link', { name: 'Editar', exact: true }).count(), 0)
    await assertFits(viewer.page, 'Câmera com zonas')
    await viewer.page.locator('[data-events] button').first().tap()
    await viewer.page.getByRole('dialog').getByText('Situação', { exact: true }).waitFor()
    assert.equal(await viewer.page.getByText('Ver na gravação').count(), 0, 'sem acesso às gravações, o botão não aparece')
    await viewer.page.goto(`${URL_BASE}/cameras/${camera}/zonas`)
    await viewer.page.getByText('Sua conta não pode mudar zonas').waitFor()
    assert.equal(await photo(viewer.page), 200)
    for (const [method, address, body, wanted] of [
      ['GET', '/behavior/events', undefined, 200],
      ['GET', `/clips/${event.clip_id}`, undefined, 403],
      ['POST', `/cameras/${camera}/zones`, { ...path, id: undefined, camera_id: undefined }, 403],
      ['PUT', `/zones/${path.id}`, { ...path, id: undefined, camera_id: undefined }, 403],
      ['DELETE', `/zones/${path.id}`, undefined, 403],
      ['GET', `/cameras/${camera}/options/behavior`, undefined, 403],
    ])
      assert.equal(await status(viewer.page, method, address, body), wanted, `${method} ${address}`)

    const operator = await openAs(admin.page, 'operator', 'tablet')
    sessions.push(operator)
    await operator.page.goto(`${URL_BASE}/configuracoes`)
    await operator.page.getByRole('link', { name: new RegExp(NAME) }).click()
    await operator.page.waitForFunction(() => document.querySelector('[data-canvas] img')?.naturalWidth > 0, null, { timeout: 20_000 })
    await assertFits(operator.page, 'Editor de zonas')
    await shot(operator.page, 'zonas-tablet')
    assert.equal(await status(operator.page, 'PUT', '/system/settings/behavior', {}), 403)
    assert.equal(await status(operator.page, 'PUT', `/cameras/${camera}/options/behavior`, {}), 403)
    assert.deepEqual([...viewer.problems, ...operator.problems], [])
  } finally {
    for (const session of sessions) await session.close()
    await admin.browser.close()
  }
})

test('no celular: desenha com o dedo e tudo cabe na tela', async () => {
  const { browser, context, page, problems } = await openBrowser('celular')
  try {
    await login(page)
    await openEditor(page)
    const corners = [[0.15, 0.55], [0.6, 0.6], [0.5, 0.92], [0.1, 0.9]]
    await pick(page, 'Zona de observação')
    for (const corner of [...corners, corners[0]]) await page.touchscreen.tap(...(await at(page, corner)))
    await page.getByLabel('Nome').fill('Canteiro')
    await page.getByRole('radio', { name: 'Em horários marcados' }).check()
    await page.getByText('Termina no dia seguinte.').waitFor()
    await assertFits(page, 'Zona nova')

    // Arrasta o terceiro canto com o dedo.
    const [from, to] = [await at(page, corners[2]), await at(page, [0.7, 0.85])]
    const touch = await context.newCDPSession(page)
    const send = (type, [x, y] = []) => touch.send('Input.dispatchTouchEvent', { type, touchPoints: x === undefined ? [] : [{ x, y }] })
    await send('touchStart', from)
    for (let step = 1; step <= 6; step++) await send('touchMove', [0, 1].map((axis) => from[axis] + ((to[axis] - from[axis]) * step) / 6))
    await shot(page, 'zona-com-o-dedo-celular')
    await send('touchEnd')
    await save(page, 'Canteiro')
    const zone = await saved(page, 'Canteiro')
    assertNear(zone.points, [corners[0], corners[1], [0.7, 0.85], corners[3]], 'os cantos tocados')
    assert.deepEqual(zone.schedules, [{ days: [0, 1, 2, 3, 4, 5, 6], start: '22:00', end: '06:00' }])
    await call(page, 'DELETE', `/zones/${zone.id}`)

    for (const [address, ready] of [
      [`/cameras/${camera}`, page.locator('[data-events] li')],
      ['/analise/comportamento', page.locator('[data-events] li')],
      [`/analise/comportamento?evento=${entrance.id}`, page.getByRole('dialog').getByText('Situação', { exact: true })],
      ['/configuracoes/zonas', page.getByRole('link', { name: new RegExp(NAME) })],
      ['/configuracoes/comportamento', page.getByText(/^O que o sistema procura/)],
      [`/configuracoes/cameras/${camera}`, page.getByRole('button', { name: 'Salvar comportamento' })],
      [`/gravacoes?camera=${camera}`, page.locator('[data-day-list] li')],
    ]) {
      await page.goto(URL_BASE + address)
      await ready.first().waitFor()
      await assertFits(page, address)
      if (/evento=|comportamento$/.test(address)) await shot(page, `${address.includes('evento') ? 'acontecimento' : address.slice(1).replace('/', '-')}-celular`)
    }
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})
