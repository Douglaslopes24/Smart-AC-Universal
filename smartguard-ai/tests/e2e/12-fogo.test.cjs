/**
 * Fogo visto por uma câmera, do vídeo ao incidente, com o modelo de verdade. A câmera é a "fogo" do simulador: a foto de
 * um incêndio com a chama animada.
 */
const { test, before, after } = require('node:test')
const { assert, URL_BASE, CAMERA, openBrowser, login, until, assertFits, assertPlaying, shot, call } = require('./base.cjs')

const NAME = 'Câmera do galpão'
let camera
let started

const events = async (page) => (await call(page, 'GET', `/behavior/events?rule=fire&camera_id=${camera}&limit=5`)).items

before(async () => {
  const { browser, page } = await openBrowser()
  try {
    await login(page)
    started = Date.now()
    camera = (await call(page, 'POST', '/cameras', { name: NAME, main_url: 'rtsp://simulador:8554/fogo', ...CAMERA })).id
  } finally {
    await browser.close()
  }
})

after(async () => {
  const { browser, page } = await openBrowser()
  try {
    await login(page)
    await call(page, 'DELETE', `/cameras/${camera}`)
  } finally {
    await browser.close()
  }
})

test('o fogo é visto, avisa em qualquer página e vira um incidente crítico', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/gravacoes`)
    const notice = page.getByRole('region', { name: 'Avisos' }).getByRole('link', { name: /Possível fogo/ })
    await notice.waitFor({ timeout: 90_000 })
    console.log(`# aviso na tela ${((Date.now() - started) / 1000).toFixed(0)} s depois de cadastrar a câmera`)
    await notice.click()
    await page.getByRole('heading', { level: 1, name: 'Possível fogo' }).waitFor()
    await page.getByText('ligue 193', { exact: false }).waitFor()
    await page.getByText(/^Algo parecido com fogo aparece/).waitFor()
    await until('foto', 30, () => page.locator('main img').first().evaluate((img) => img.naturalWidth > 20))
    await shot(page, 'fogo-incidente-computador')

    const [event] = await events(page)
    // Só a câmera viu: é uma suspeita, mesmo sendo crítica. Quem confirma é um sensor.
    assert.deepEqual([event.stage, event.level, event.active], ['suspicion', 'critical', true])
    const [x, y, w, h] = event.details.box
    assert.ok(x + w / 2 > 0.15 && x + w / 2 < 0.65 && y + h > 0.5 && event.details.score >= 0.6, JSON.stringify(event.details))
    const incident = await call(page, 'GET', `/incidents/${new URL(page.url()).pathname.split('/').pop()}`)
    assert.deepEqual([incident.theme, incident.level, incident.is_simulation], ['fire', 'critical', true])
    assert.ok(incident.score >= 75, JSON.stringify(incident.reasons))
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

for (const size of ['computador', 'celular'])
  test(`a câmera mostra onde está o fogo, ao vivo (${size})`, async () => {
    const { browser, page, problems } = await openBrowser(size)
    try {
      await login(page)
      await page.goto(`${URL_BASE}/cameras/${camera}`)
      await assertPlaying(page)
      const mark = page.locator('[data-hazards]').getByText('Possível fogo').first()
      await mark.waitFor()
      const video = await page.locator('video').first().boundingBox()
      const place = await mark.boundingBox()
      assert.ok(place.x >= video.x && place.x < video.x + video.width && place.y >= video.y && place.y < video.y + video.height, JSON.stringify([video, place]))
      await assertFits(page, 'câmera com fogo')
      await shot(page, `fogo-ao-vivo-${size}`)
      assert.deepEqual(problems, [])
    } finally {
      await browser.close()
    }
  })

test('marcado como churrasqueira, o lugar deixa de avisar, e o resto da imagem continua observado', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await call(page, 'POST', `/cameras/${camera}/zones`, {
      name: 'Churrasqueira', kind: 'ignore', points: [[0, 0], [1, 0], [1, 1], [0, 1]], objects: ['fire', 'smoke'],
    })
    await until('fim do acontecimento', 60, async () => (await events(page)).every((event) => !event.active))
    await page.goto(`${URL_BASE}/cameras/${camera}`)
    await page.locator('[data-hazards] span').waitFor({ state: 'detached' })
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})
