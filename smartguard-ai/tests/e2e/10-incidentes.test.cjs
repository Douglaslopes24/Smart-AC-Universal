/** O que acontece junto vira um incidente só, com a nota explicada, um aviso e a conferência. Usa câmeras com vídeo simulado. */
const { test, before } = require('node:test')
const {
  assert, URL_BASE, openBrowser, openAs, login, until, assertFits, shot, request, call, clock, replayState, addCamera,
} = require('./base.cjs')

const NAME = 'Portão dos incidentes'
let camera
/** O primeiro incidente da câmera, quando já tem mais de um acontecimento. */
let first

/** Câmera com uma zona por onde as pessoas do vídeo passam várias vezes por minuto. */
async function watched(page, name) {
  const id = await addCamera(page, name)
  await call(page, 'POST', `/cameras/${id}/zones`, {
    name: 'Caminho', kind: 'protected', level: 'suspect', points: [[0, 0.34], [0.3, 0.34], [1, 0.6], [1, 0.8], [0, 0.45]],
  })
  return id
}
const incidents = async (page, id, query = '') => (await call(page, 'GET', `/incidents?camera_id=${id}${query}`)).items
const sum = (reasons) => reasons.reduce((total, { points }) => total + points, 0)
const section = (page, name) => page.locator('section').filter({ has: page.getByRole('heading', { name, exact: true }) })

before(async () => {
  const { browser, page } = await openBrowser()
  try {
    await login(page)
    camera = await watched(page, NAME)
    first = await until('um incidente com mais de um acontecimento', 170, async () => {
      const [found] = await incidents(page, camera)
      return found?.events > 1 && found
    })
  } finally {
    await browser.close()
  }
})

test('junta o que acontece no mesmo lugar em um incidente, explica a nota e mostra cada vídeo', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    const now = await call(page, 'GET', `/incidents/${first.id}`)
    assert.equal(sum(now.reasons), now.score, JSON.stringify(now.reasons))
    assert.ok(now.score >= 50, `a zona é de nível suspeito, e a nota ficou em ${now.score}`)
    assert.equal(now.timeline.length, now.events)
    assert.ok(now.history.length > 0 && now.history.at(-1).score === now.score)
    // Nenhum acontecimento da câmera ficou de fora, e todos foram para o mesmo.
    const { items } = await call(page, 'GET', `/behavior/events?camera_id=${camera}&limit=50`)
    assert.deepEqual([...new Set(items.map((event) => event.incident_id))], [first.id])

    await page.getByRole('link', { name: /^Incidentes/ }).first().click()
    await page.getByLabel('Câmera', { exact: true }).selectOption({ label: NAME })
    await until('só o desta câmera', 15, async () => (await page.locator('[data-incident]').count()) === 1)
    await page.getByLabel('Tipo', { exact: true }).selectOption({ label: 'Água: tudo' })
    await page.getByText('Nenhum incidente com esses filtros').waitFor()
    await page.getByLabel('Tipo', { exact: true }).selectOption({ label: 'Pessoas e veículos: tudo' })
    await page.getByLabel('Situação').selectOption({ label: 'Em andamento' })
    await shot(page, 'incidentes-computador')
    await page.locator(`[data-incident="${first.id}"] a`).click()

    await page.getByRole('heading', { name: 'De onde vêm os pontos' }).waitFor()
    const explained = async () => {
      const points = await page.locator('[data-reasons] li').evaluateAll((all) => all.map((line) => Number(/^[+−-]?\d+/.exec(line.textContent)?.[0].replace('−', '-') ?? 0)))
      const shown = Number(/\d+/.exec(await section(page, 'Risco').locator('p').first().textContent())[0])
      return points.reduce((total, value) => total + value, 0) === shown && shown >= 50
    }
    await until('a soma na tela', 5, explained)
    const video = page.locator('main video')
    await until('o vídeo ficar pronto', 140, async () => (await video.count()) === 1)
    await until('tocar o vídeo', 15, () => video.evaluate((v) => v.played.length > 0 && v.currentTime > v.played.start(0) + 1 && v.videoWidth === 768))
    await shot(page, 'incidente-computador')

    // Escolher outro acontecimento leva a ele, no vídeo e na gravação.
    const event = now.timeline[1]
    await page.locator('[data-timeline] li').nth(1).getByRole('button').click()
    const time = await page.evaluate((iso) => new Date(iso).toLocaleTimeString('pt-BR', { timeZone: 'America/Sao_Paulo' }), event.occurred_at)
    await until('o acontecimento escolhido', 5, async () => (await page.locator('main').textContent()).includes(`${time}, ${NAME}`))
    await page.getByRole('button', { name: 'Mais detalhes' }).click()
    await page.getByRole('dialog').getByText('Situação', { exact: true }).waitFor()
    await page.keyboard.press('Escape')
    await page.getByRole('link', { name: 'Ver na gravação' }).click()
    await replayState(page, 'ready')
    const opened = (await clock(page)) - Date.parse(event.occurred_at)
    assert.ok(opened < 0 && opened > -12_000, `a gravação abriu a ${opened / 1000} s do acontecimento`)
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('avisa uma vez só por incidente, e quem confere encerra o assunto', async () => {
  const { browser, page, problems } = await openBrowser()
  const other = 'Fundos dos incidentes'
  try {
    await login(page)
    await page.goto(`${URL_BASE}/sistema`)
    await page.getByRole('heading', { name: 'Sistema' }).first().waitFor()
    const id = await watched(page, other)
    const notice = page.getByRole('region', { name: 'Avisos' }).getByRole('link', { name: new RegExp(other) })
    await notice.waitFor({ timeout: 90_000 })
    await shot(page, 'aviso-de-incidente-computador')
    const incident = await until('três acontecimentos', 120, async () => {
      const [found] = await incidents(page, id)
      return found.events >= 3 && found
    })
    assert.equal(await notice.count(), 1)
    assert.ok(!/vezes/.test(await notice.textContent()), await notice.textContent())
    await notice.click()
    await page.waitForURL(`**/incidentes/${incident.id}`)
    assert.equal(await notice.count(), 0, 'o aviso de um incidente aberto continuou na tela')

    await page.getByLabel('Observação (opcional)').fill('São pessoas de um vídeo de testes.')
    await page.getByRole('button', { name: /^Era algo normal/ }).click()
    await page.getByText('Marcado como sem risco').waitFor()
    await section(page, 'Conferência').getByText('São pessoas de um vídeo de testes.').waitFor()
    await shot(page, 'incidente-conferido-computador')
    const answered = await call(page, 'GET', `/incidents/${incident.id}`)
    assert.deepEqual([answered.review, answered.note, Boolean(answered.reviewer)], ['harmless', 'São pessoas de um vídeo de testes.', true])
    const [entry] = (await call(page, 'GET', '/system/audit?limit=20')).items.filter((item) => item.action === 'incident.reviewed')
    assert.equal(entry.details.review, 'harmless')

    // Outra pessoa, depois disso, é outro assunto.
    const next = await until('o incidente seguinte', 120, async () => {
      const [newest] = await incidents(page, id)
      return newest.id !== incident.id && newest
    })
    assert.equal(next.review, 'pending')
    assert.equal((await call(page, 'GET', `/incidents/${incident.id}`)).review, 'harmless')

    // A câmera pode ser apagada. O que aconteceu nela continua registrado.
    await call(page, 'DELETE', `/cameras/${id}`)
    await page.goto(`${URL_BASE}/incidentes/${incident.id}`)
    await section(page, 'Onde foi').getByText(other).waitFor()
    assert.equal(await section(page, 'Onde foi').getByRole('link').count(), 0)
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('os pontos mudam no geral e em cada câmera, e a conta mostra', async () => {
  const { browser, page, problems } = await openBrowser()
  let general
  try {
    await login(page)
    general = await call(page, 'GET', '/system/settings/risk')
    await page.goto(`${URL_BASE}/configuracoes/risco`)
    await page.getByLabel('Por quantos dias').fill('400')
    await shot(page, 'ajustes-risco-computador')
    await page.getByRole('button', { name: 'Salvar', exact: true }).click()
    await page.getByText('Nota de risco salva').waitFor()
    const saved = await call(page, 'GET', '/system/settings/risk')
    assert.equal(saved.keep_days, 400)
    assert.deepEqual([saved.periods, saved.gap_minutes, saved.keep_level], [general.periods, general.gap_minutes, general.keep_level])

    await page.goto(`${URL_BASE}/configuracoes/cameras/${camera}`)
    await page.getByLabel('Pontos a mais ou a menos').fill('7')
    await page.getByRole('button', { name: 'Salvar nota de risco' }).click()
    await page.getByText('Nota de risco atualizada').waitFor()
    const incident = await until('o ajuste entrar na conta', 120, async () => {
      const [newest] = await incidents(page, camera)
      return newest.reasons.some(({ key, points }) => key === 'camera' && points === 7) && newest
    })
    assert.equal(sum(incident.reasons), incident.score)
    await page.goto(`${URL_BASE}/incidentes/${incident.id}`)
    await page.locator('[data-reasons]').getByText(`Ajuste da câmera “${NAME}”`).waitFor()
    assert.deepEqual(problems, [])
  } finally {
    if (general) await call(page, 'PUT', '/system/settings/risk', general).catch(() => {})
    await browser.close()
  }
})

test('cada perfil alcança só o que pode, e confirmar guarda os vídeos por mais tempo', async () => {
  const admin = await openBrowser()
  const sessions = []
  try {
    await login(admin.page)
    const status = async (page, method, address, body) => (await request(page, method, address, body)).status
    const viewer = await openAs(admin.page, 'viewer', 'celular')
    sessions.push(viewer)
    await viewer.page.getByRole('link', { name: 'Incidentes', exact: true }).first().tap()
    await viewer.page.locator(`[data-incident="${first.id}"] a`).tap()
    await viewer.page.getByText('Ninguém conferiu este incidente ainda.').waitFor()
    assert.equal(await viewer.page.locator('main video').count(), 0, 'sem acesso às gravações, não há vídeo')
    await until('foto', 20, () => viewer.page.locator('main img').first().evaluate((img) => img.naturalWidth > 20))
    await assertFits(viewer.page, 'Incidente')
    await shot(viewer.page, 'incidente-celular')
    for (const [method, address, body, wanted] of [
      ['GET', '/incidents', undefined, 200],
      ['GET', '/incidents/now', undefined, 200],
      ['PUT', `/incidents/${first.id}/review`, { review: 'harmless' }, 403],
      ['GET', '/system/settings/risk', undefined, 403],
      ['GET', `/cameras/${camera}/options/risk`, undefined, 403],
    ])
      assert.equal(await status(viewer.page, method, address, body), wanted, `${method} ${address}`)

    const operator = await openAs(admin.page, 'operator', 'tablet')
    sessions.push(operator)
    await operator.page.goto(`${URL_BASE}/incidentes/${first.id}`)
    await operator.page.getByRole('button', { name: /^Aconteceu de verdade/ }).tap()
    await operator.page.getByText('Marcado como confirmado').waitFor()
    await operator.page.getByText(/ficam guardados até \d\d\/\d\d\/\d{4}/).waitFor()
    await assertFits(operator.page, 'Incidente confirmado')
    await shot(operator.page, 'incidente-tablet')
    const kept = await call(operator.page, 'GET', `/incidents/${first.id}`)
    const clip = await call(operator.page, 'GET', `/clips/${kept.timeline.find((event) => event.clip_id).clip_id}`)
    for (const [what, date] of [['o incidente', kept.keep_until], ['o vídeo', clip.expires_at]])
      assert.ok(Date.parse(date) > Date.now() + 360 * 86_400_000, `${what} fica só até ${date}`)
    assert.equal(await status(operator.page, 'PUT', '/system/settings/risk', {}), 403)
    assert.deepEqual([...viewer.problems, ...operator.problems], [])
  } finally {
    for (const session of sessions) await session.close()
    await admin.browser.close()
  }
})

test('no celular tudo cabe na tela', async () => {
  const { browser, page, problems } = await openBrowser('celular')
  try {
    await login(page)
    for (const [address, ready, name] of [
      ['/', page.locator('[data-risk-now]'), 'painel-com-risco'],
      ['/incidentes', page.locator('[data-incident]'), 'incidentes'],
      [`/incidentes/${first.id}`, page.locator('[data-reasons] li'), null],
      ['/configuracoes/risco', page.getByRole('button', { name: 'Salvar', exact: true }), 'ajustes-risco'],
      [`/configuracoes/cameras/${camera}`, page.getByRole('button', { name: 'Salvar nota de risco' }), null],
    ]) {
      await page.goto(URL_BASE + address)
      await ready.first().waitFor()
      await assertFits(page, address)
      if (name) await shot(page, `${name}-celular`)
    }
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})
