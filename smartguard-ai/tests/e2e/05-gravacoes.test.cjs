/** Reprodução da gravação contínua por horário. Usa câmeras com vídeo simulado. */
const { test, before } = require('node:test')
const {
  assert, URL_BASE, openBrowser, login, until, assertFits, shot, call, timeline, recordedSeconds, clock, replayState, addCamera,
} = require('./base.cjs')

const cameras = {}
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

before(async () => {
  const { browser, page } = await openBrowser()
  try {
    await login(page)
    cameras.rua = await addCamera(page, 'Gravação da rua')
    cameras.doca = await addCamera(page, 'Gravação da doca')
    // A doca fica com uma falha no meio: grava, para por alguns segundos e volta.
    await until('gravação da doca', 40, async () => recordedSeconds(await timeline(page, cameras.doca)) >= 10)
    await call(page, 'PUT', `/cameras/${cameras.doca}/options/recording`, { mode: 'off' })
    await wait(9000)
    await call(page, 'PUT', `/cameras/${cameras.doca}/options/recording`, { mode: 'continuous' })
    await until('gravação da rua', 40, async () => recordedSeconds(await timeline(page, cameras.rua)) >= 40)
    await until('volta da doca', 40, async () => (await timeline(page, cameras.doca)).spans.length === 2)
  } finally {
    await browser.close()
  }
})

test('acha e toca um horário, anda na linha do tempo e chega ao fim', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    const { spans } = await timeline(page, cameras.rua)
    const [begin, end] = [Date.parse(spans[0].started_at), Date.parse(spans.at(-1).ended_at)]
    await page.goto(`${URL_BASE}/gravacoes?camera=${cameras.rua}&em=${new Date(begin + 12_000).toISOString()}`)
    await replayState(page, 'ready')
    const first = await clock(page)
    assert.ok(Math.abs(first - begin - 12_000) < 3000, `abriu ${(first - begin) / 1000} s depois do começo`)
    await wait(3000)
    const moved = (await clock(page)) - first
    assert.ok(moved > 2000 && moved < 4500, `o horário andou ${moved} ms em 3 s`)

    // Teclado: pausa, volta 10 s e avança um quadro.
    const stage = page.getByRole('group', { name: /Gravação de Gravação da rua/ })
    await stage.focus()
    await page.keyboard.press('Space')
    await page.getByRole('button', { name: 'Tocar' }).waitFor()
    const paused = await clock(page)
    await page.keyboard.press('ArrowLeft')
    await until('voltar 10 segundos', 10, async () => Math.abs(paused - (await clock(page)) - 10_000) < 700)
    const before = await clock(page)
    await page.getByRole('button', { name: 'Próximo quadro' }).click()
    await until('andar um quadro', 10, async () => { const step = (await clock(page)) - before; return step > 0 && step <= 300 })

    // Linha do tempo: aproxima e escolhe um ponto com o mouse.
    await page.getByRole('button', { name: '10 min' }).click()
    const track = page.getByRole('slider', { name: 'Linha do tempo' })
    const box = await track.boundingBox()
    const bar = await page.locator('[data-span]').first().boundingBox()
    await page.mouse.click(bar.x + bar.width * 0.6, box.y + 30)
    const wanted = begin + (end - begin) * 0.6
    await until('ir ao ponto escolhido', 10, async () => Math.abs((await clock(page)) - wanted) < 12_000)
    await replayState(page, 'ready')
    await shot(page, 'gravacoes-computador')

    // Foto do quadro, com a hora da imagem no nome.
    const photo = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Baixar foto deste quadro' }).click()
    assert.match((await photo).suggestedFilename(), /^gravacao-da-rua_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d\.jpg$/)

    // Horário digitado, e um horário em que ainda não havia gravação.
    const site = await page.locator('[data-clock]').textContent()
    await page.getByLabel('Ir para o horário').fill(site.slice(-8))
    await page.getByRole('button', { name: 'Ir', exact: true }).click()
    await replayState(page, 'ready')

    // No fim: avisa, e "Continuar" retoma quando chega trecho novo.
    await track.focus()
    await page.keyboard.press('End')
    await page.getByLabel('Velocidade').selectOption('8')
    await page.getByText('Fim da gravação').waitFor({ timeout: 30_000 })
    await page.getByRole('button', { name: 'Tocar' }).waitFor()
    const last = await clock(page)
    await page.getByLabel('Velocidade').selectOption('1')
    await wait(11_000)
    await page.getByRole('button', { name: 'Continuar' }).click()
    await replayState(page, 'ready')
    await until('continuar do ponto em que parou', 10, async () => { const step = (await clock(page)) - last; return step > 0 && step < 12_000 })
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('falha na gravação: avisa, oferece o próximo trecho e mostra o horário certo depois dela', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    const { spans } = await timeline(page, cameras.doca)
    const [gapStart, gapEnd] = [Date.parse(spans[0].ended_at), Date.parse(spans[1].started_at)]
    assert.ok(gapEnd - gapStart > 5000, `a falha tem ${gapEnd - gapStart} ms`)
    // Tocando de antes da falha, o vídeo pula para depois dela e o relógio acompanha.
    await page.goto(`${URL_BASE}/gravacoes?camera=${cameras.doca}&em=${new Date(gapStart - 4000).toISOString()}`)
    await replayState(page, 'ready')
    assert.ok((await clock(page)) < gapStart)
    await until('passar da falha', 20, async () => (await clock(page)) > gapEnd)
    await replayState(page, 'ready')
    assert.ok((await clock(page)) < gapEnd + 6000)
    // Trocar de câmera mantém o instante.
    const at = await clock(page)
    await page.getByLabel('Câmera', { exact: true }).selectOption({ label: 'Gravação da rua' })
    await page.getByRole('group', { name: /Gravação de Gravação da rua/ }).waitFor()
    await replayState(page, 'ready')
    assert.ok(Math.abs((await clock(page)) - at) < 6000)
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

for (const size of ['celular', 'tablet'])
  test(`as telas de gravação cabem no ${size} e funcionam com o toque`, async () => {
    const { browser, page, problems } = await openBrowser(size)
    try {
      await login(page)
      const { spans } = await timeline(page, cameras.rua)
      await page.goto(`${URL_BASE}/gravacoes?camera=${cameras.rua}&em=${spans[0].started_at}`)
      await replayState(page, 'ready')
      await page.getByRole('button', { name: '1 h', exact: true }).tap()
      const bar = await page.locator('[data-span]').first().boundingBox()
      await page.touchscreen.tap(bar.x + bar.width * 0.7, bar.y + 15)
      await until('tocar na linha do tempo', 10, async () => (await clock(page)) > Date.parse(spans[0].started_at) + 5000)
      await assertFits(page, 'Gravações')
      await shot(page, `gravacoes-${size}`)
      for (const [name, path] of [['Vídeos salvos', '/gravacoes/salvos'], ['Armazenamento', '/configuracoes/armazenamento'], ['Câmera', `/configuracoes/cameras/${cameras.rua}`]]) {
        await page.goto(URL_BASE + path)
        await page.waitForLoadState('networkidle').catch(() => {})
        await assertFits(page, name)
      }
      assert.deepEqual(problems, [])
    } finally {
      await browser.close()
    }
  })
