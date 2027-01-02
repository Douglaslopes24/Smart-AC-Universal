/** Reconhecimento e rastreamento: caixas ao vivo, quem passou, ajustes e permissões. Usa uma câmera com vídeo simulado. */
const { test, before } = require('node:test')
const {
  assert, URL_BASE, openBrowser, openAs, login, until, assertFits, shot, request, call, assertPlaying, clock, replayState, addCamera,
} = require('./base.cjs')

const NAME = 'Portão da análise'
let camera

const boxes = (page) => page.locator('canvas[data-overlay]').getAttribute('data-tracks').then(Number)
const stateOf = async (page) => (await call(page, 'GET', '/detection/status')).cameras[camera]?.state

before(async () => {
  const { browser, page } = await openBrowser()
  try {
    await login(page)
    camera = await addCamera(page, NAME)
    await until('análise', 60, async () => (await stateOf(page)) === 'active')
    // Precisa haver passagens terminadas, com foto, e gravação do mesmo período.
    await until('passagens', 90, async () => {
      const { items } = await call(page, 'GET', `/tracks?camera_id=${camera}&group=person`)
      return items.filter((item) => !item.active && item.photo).length >= 3
    })
  } finally {
    await browser.close()
  }
})

test('ao vivo: caixas sobre o vídeo, a mesma lista em palavras, e a escolha de esconder', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/cameras/${camera}`)
    await assertPlaying(page)
    await until('caixas', 20, async () => (await boxes(page)) > 0)
    const list = page.locator('[data-scene] li')
    await list.first().waitFor()
    assert.match(await list.first().textContent(), /^(Pessoa|Carro|Caminhão|Ônibus|Moto|Bicicleta) \d+ à vista há .*(cerca de|Parad|Quase)/)
    await page.getByText(/imagens por segundo, .* analisadas pela IA em \d+ ms cada/).waitFor()
    await shot(page, 'analise-ao-vivo-computador')

    const toggle = page.getByRole('button', { name: 'Detecções' })
    await toggle.click()
    assert.equal(await page.locator('canvas[data-overlay]').count(), 0)
    await page.reload()
    await toggle.waitFor()
    assert.equal(await toggle.getAttribute('aria-pressed'), 'false')
    await toggle.click()
    await until('caixas de volta', 25, async () => (await boxes(page)) > 0)
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('quem passou: gráfico, filtro por hora, caminho, gravação e de pessoa em pessoa', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/analise?camera=${camera}`)
    const column = page.locator('button[data-value]').filter({ visible: true }).last()
    await until('coluna da hora atual', 60, async () => Number(await column.getAttribute('data-value')) >= 3)
    const cards = page.locator('[data-passages] article')
    await cards.first().waitFor()
    await column.click()
    await until('filtro por hora', 10, async () => new URL(page.url()).searchParams.has('hora'))
    await page.getByRole('button', { name: 'Ver o dia todo' }).waitFor()
    await shot(page, 'analise-computador')

    // Uma passagem terminada, com trajeto e foto.
    const { items } = await call(page, 'GET', `/tracks?camera_id=${camera}&group=person&limit=50`)
    const wanted = items.filter((item) => !item.active && item.photo && item.distance > 2).at(-1)
    assert.ok(wanted, 'nenhuma passagem com mais de 2 metros')
    const at = await page.evaluate((iso) => new Date(iso).toLocaleTimeString('pt-BR', { timeZone: 'America/Sao_Paulo' }), wanted.started_at)
    const card = page.getByRole('button', { name: new RegExp(`^Pessoa, ${NAME}, ${at}`) }).first()
    await until('achar a passagem na lista', 30, async () => {
      if (await card.count()) return true
      const more = page.getByRole('button', { name: 'Carregar mais' })
      if (await more.count()) await more.click()
      return false
    })
    await card.click()
    const dialog = page.getByRole('dialog')
    for (const label of ['Quando', 'À vista por', 'Distância percorrida', 'Certeza da IA']) await dialog.getByText(label, { exact: true }).waitFor()
    await dialog.getByText(/^Caminho percorrido/).waitFor()
    await until('imagens da passagem', 10, () =>
      dialog.locator('img').evaluateAll((all) => all.length === 2 && all.every((img) => img.complete && img.naturalWidth > 0)),
    )
    await shot(page, 'passagem-computador')
    await dialog.getByRole('link', { name: 'Ver na gravação' }).click()
    await replayState(page, 'ready')
    const begin = Date.parse(wanted.started_at)
    const opened = await clock(page)
    assert.ok(opened < begin + 3000 && opened > begin - 12_000, `abriu ${(opened - begin) / 1000} s depois da passagem`)

    // As pessoas aparecem na linha do tempo, e o botão anda de uma em uma.
    await until('marcas na linha do tempo', 15, async () => (await page.locator('[data-mark=person]').count()) > 0)
    const next = page.getByRole('button', { name: 'Próxima pessoa' })
    if (await next.isEnabled()) {
      const from = await clock(page)
      await next.click()
      await until('ir para a próxima pessoa', 15, async () => (await clock(page)) > from)
      await replayState(page, 'ready')
    }
    await page.getByRole('button', { name: 'Pessoa anterior' }).waitFor()
    await shot(page, 'pessoas-na-linha-do-tempo')
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('os ajustes da câmera e os gerais valem na hora', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/configuracoes/cameras/${camera}`)
    const save = page.getByRole('button', { name: 'Salvar análise' })
    await save.waitFor()
    for (const box of await page.getByRole('group', { name: 'O que procurar' }).getByRole('checkbox').all()) await box.uncheck()
    await page.getByText('Escolha pelo menos um item').waitFor()
    await page.getByRole('checkbox', { name: /^Pessoas/ }).check()
    await page.getByLabel('Imagens analisadas por segundo').fill('4')
    await save.click()
    await page.getByText('Análise atualizada').waitFor()
    assert.deepEqual((await call(page, 'GET', `/cameras/${camera}/options/detection`)).objects, ['person'])
    await until('só pessoas em cena', 30, async () => {
      const own = (await call(page, 'GET', '/detection/status')).cameras[camera]
      return own.state === 'active' && Object.keys(own.counts).length > 0 && Object.keys(own.counts).every((kind) => kind === 'person')
    })

    await page.getByRole('switch', { name: /^Analisar esta câmera/ }).click()
    await save.click()
    await until('desligar', 15, async () => (await stateOf(page)) === 'off')
    await page.goto(`${URL_BASE}/cameras/${camera}`)
    await page.getByText('Nesta câmera, pessoas e veículos não são reconhecidos.').waitFor()
    assert.equal(await page.locator('canvas[data-overlay]').count(), 0)
    await call(page, 'PUT', `/cameras/${camera}/options/detection`, {})
    await until('religar', 30, async () => (await stateOf(page)) === 'active')

    await page.goto(`${URL_BASE}/configuracoes/ia`)
    await page.getByText('YOLO26 nano', { exact: true }).first().waitFor()
    await page.getByText('Licença AGPL-3.0').waitFor()
    await page.getByRole('row', { name: new RegExp(NAME) }).getByText('Analisando').waitFor()
    await shot(page, 'inteligencia-artificial-computador')
    const all = page.getByRole('switch', { name: /^Analisar as imagens/ })
    await all.click()
    await page.getByRole('button', { name: 'Salvar', exact: true }).click()
    await page.getByText('A análise está desligada em todas as câmeras').waitFor({ timeout: 15_000 })
    await page.goto(URL_BASE)
    await page.getByText('A análise de imagens está desligada').waitFor()
    const settings = await call(page, 'GET', '/system/settings/detection')
    await call(page, 'PUT', '/system/settings/detection', { ...settings, enabled: true })
    await until('religar tudo', 30, async () => (await stateOf(page)) === 'active')
    await page.getByText('A análise de imagens está desligada').waitFor({ state: 'detached' })
    assert.deepEqual(problems, [])
  } finally {
    // Nada pode ficar desligado para os outros testes, mesmo se este falhar no meio.
    const settings = await call(page, 'GET', '/system/settings/detection').catch(() => null)
    if (settings && !settings.enabled) await call(page, 'PUT', '/system/settings/detection', { ...settings, enabled: true })
    await browser.close()
  }
})

test('cada perfil vê só o que pode', async () => {
  const admin = await openBrowser()
  const sessions = []
  try {
    await login(admin.page)
    const { items } = await call(admin.page, 'GET', `/tracks?camera_id=${camera}&group=person`)
    const photo = `/api/v1/tracks/${items.find((item) => item.photo).id}/photo.jpg`
    const status = (page, path) => page.evaluate((path) => fetch(path).then((response) => response.status), path)
    assert.equal(await status(admin.page, photo), 200)

    const viewer = await openAs(admin.page, 'viewer', 'celular')
    sessions.push(viewer)
    await viewer.page.goto(`${URL_BASE}/cameras/${camera}`)
    await until('caixas para quem só assiste', 40, async () => (await boxes(viewer.page)) > 0)
    await assertFits(viewer.page, 'Câmera')
    await shot(viewer.page, 'analise-ao-vivo-celular')
    // Acompanha os acontecimentos, mas não as estatísticas de movimento.
    await viewer.page.getByRole('link', { name: 'Análise' }).tap()
    await viewer.page.waitForURL('**/analise/comportamento')
    assert.equal(await viewer.page.getByRole('link', { name: 'Movimento' }).count(), 0)
    assert.equal(await status(viewer.page, photo), 403, 'a foto de quem passou exige permissão')
    for (const [path, wanted] of [['/tracks', 403], ['/tracks/today', 200], ['/detection/status', 200], [`/cameras/${camera}/options/detection`, 403]])
      assert.equal((await request(viewer.page, 'GET', path)).status, wanted, path)

    const operator = await openAs(admin.page, 'operator', 'tablet')
    sessions.push(operator)
    await operator.page.goto(`${URL_BASE}/analise?camera=${camera}`)
    await operator.page.locator('[data-passages] article').first().waitFor()
    await assertFits(operator.page, 'Análise')
    await shot(operator.page, 'analise-tablet')
    assert.equal((await request(operator.page, 'PUT', '/system/settings/detection', {})).status, 403)
    assert.deepEqual([...viewer.problems, ...operator.problems], [])
  } finally {
    for (const session of sessions) await session.close()
    await admin.browser.close()
  }
})

test('as telas de análise cabem no celular', async () => {
  const { browser, page, problems } = await openBrowser('celular')
  try {
    await login(page)
    await page.goto(`${URL_BASE}/analise?camera=${camera}`)
    await page.locator('[data-passages] article').first().waitFor()
    await assertFits(page, 'Análise')
    await shot(page, 'analise-celular')
    await page.locator('[data-passages] article button').first().tap()
    await page.getByRole('dialog').getByText('Certeza da IA').waitFor()
    await assertFits(page, 'Detalhes da passagem')
    await shot(page, 'passagem-celular')
    for (const path of ['/configuracoes/ia', `/configuracoes/cameras/${camera}`]) {
      await page.goto(URL_BASE + path)
      await page.getByText(/Imagens analisadas por segundo|Motor de análise/).first().waitFor()
      await assertFits(page, path)
    }
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})
