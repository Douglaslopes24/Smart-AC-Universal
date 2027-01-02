/**
 * Busca na rede e queda de câmera, com um gravador ONVIF simulado (tests/fakes/onvif_device.py).
 *
 * SIMULATOR_RANGE  faixa de rede do gravador simulado (sem ela, a busca é pulada)
 * COMPOSE          comando do Compose, para derrubar e religar o gravador (sem ele, a queda é pulada)
 */
const { execSync } = require('node:child_process')
const { test } = require('node:test')
const { assert, URL_BASE, CAMERA, openBrowser, login, shot, call, assertPlaying } = require('./base.cjs')

const { COMPOSE, SIMULATOR_RANGE } = process.env

test('busca na rede encontra o gravador ONVIF e cadastra os canais', { skip: !SIMULATOR_RANGE }, async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/configuracoes/cameras/nova`)
    await page.getByLabel(/Faixa de rede/).fill(SIMULATOR_RANGE)
    await page.getByRole('button', { name: 'Procurar', exact: true }).click()
    const found = page.getByRole('listitem').filter({ hasText: 'Gravador de testes' })
    await found.waitFor({ timeout: 50_000 })
    await shot(page, 'camera-busca-computador')
    await found.getByRole('button', { name: 'Adicionar' }).click()
    await page.getByLabel('Usuário').fill(CAMERA.username)
    await page.getByLabel('Senha').fill(CAMERA.password)
    await page.getByRole('button', { name: 'Conectar' }).click()
    await page.getByRole('img', { name: 'Imagem do canal 2' }).waitFor({ timeout: 40_000 })
    assert.equal(await page.getByLabel('Nome do canal 1').inputValue(), 'Portão')
    await page.getByRole('button', { name: 'Adicionar 2 câmeras' }).click()
    await page.getByRole('link', { name: 'Abrir Garagem' }).waitFor()
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('queda e volta da câmera aparecem sozinhas na tela', { skip: !COMPOSE }, async () => {
  const { browser, page } = await openBrowser()
  try {
    await login(page)
    const camera = await call(page, 'POST', '/cameras', {
      name: 'Queda', main_url: 'rtsp://onvif-falso:8554/video/curto.mp4', ...CAMERA,
    })
    await page.goto(`${URL_BASE}/cameras/${camera.id}`)
    await assertPlaying(page)
    execSync(`${COMPOSE} stop -t 1 onvif-falso`, { stdio: 'ignore' })
    await page.getByText('Fora do ar').first().waitFor({ timeout: 60_000 })
    await shot(page, 'camera-fora-do-ar')
    execSync(`${COMPOSE} start onvif-falso`, { stdio: 'ignore' })
    await page.getByText('No ar').first().waitFor({ timeout: 90_000 })
    await assertPlaying(page, page, 40)
    const { items } = await call(page, 'GET', `/cameras/${camera.id}/events`)
    assert.deepEqual(items.map((item) => item.status).slice(0, 3), ['online', 'offline', 'online'])
  } finally {
    execSync(`${COMPOSE} start onvif-falso`, { stdio: 'ignore' })
    await browser.close()
  }
})
