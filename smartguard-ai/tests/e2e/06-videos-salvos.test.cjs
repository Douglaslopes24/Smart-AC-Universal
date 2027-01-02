/** Vídeos salvos, proteção de trechos, ajustes de gravação e armazenamento. Usa uma câmera com vídeo simulado. */
const fs = require('node:fs')
const { test, before } = require('node:test')
const {
  assert, URL_BASE, openBrowser, openAs, login, until, shot, request, call, timeline, recordedSeconds, clock, replayState, addCamera,
} = require('./base.cjs')

let camera

before(async () => {
  const { browser, page } = await openBrowser()
  try {
    await login(page)
    camera = await addCamera(page, 'Entrada de serviço')
    await until('gravação', 40, async () => recordedSeconds(await timeline(page, camera)) >= 20)
  } finally {
    await browser.close()
  }
})

test('guarda um trecho: vídeo em MP4, proteção, liberação e exclusão', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    const { spans } = await timeline(page, camera)
    const begin = Date.parse(spans[0].started_at)
    await page.goto(`${URL_BASE}/gravacoes?camera=${camera}&em=${new Date(begin + 5000).toISOString()}`)
    await replayState(page, 'ready')
    await page.getByRole('button', { name: 'Marcar o instante atual como começo' }).click()
    await page.getByRole('button', { name: 'Avançar 10 segundos' }).click()
    await until('avançar', 10, async () => (await clock(page)) > begin + 14_000)
    await page.getByRole('button', { name: 'Marcar o instante atual como fim' }).click()
    await page.getByText(/^Trecho de 1\d s$/).waitFor()
    await page.getByLabel('Nome (opcional)').fill('Entrega na rua')
    await shot(page, 'guardar-trecho-computador')
    await page.getByRole('button', { name: 'Salvar em MP4' }).click()
    await page.getByText(/O vídeo está sendo preparado/).waitFor()
    await page.getByText('Entrega na rua').waitFor()

    await page.getByRole('link', { name: 'Vídeos salvos' }).click()
    const card = page.getByRole('article').filter({ hasText: 'Entrega na rua' })
    await card.getByRole('button', { name: /^Assistir/ }).waitFor({ timeout: 40_000 })
    await card.getByRole('button', { name: /^Assistir/ }).click()
    const video = page.getByRole('dialog').locator('video')
    await until('tocar o vídeo salvo', 15, () => video.evaluate((v) => v.currentTime > 1 && v.videoWidth === 768))
    const seconds = await video.evaluate((v) => v.duration)
    assert.ok(seconds > 9 && seconds < 14, `o vídeo tem ${seconds} s`)
    await page.keyboard.press('Escape')

    const download = page.waitForEvent('download')
    await card.getByRole('link', { name: 'Baixar em MP4' }).click()
    const file = await download
    assert.match(file.suggestedFilename(), /^entrada-de-servico_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d\.mp4$/)
    assert.equal(fs.readFileSync(await file.path()).subarray(4, 8).toString(), 'ftyp')

    await card.getByRole('button', { name: 'Proteger' }).click()
    await card.getByText('Guardado sem prazo').waitFor()
    assert.equal(await card.getByRole('button', { name: 'Excluir' }).count(), 0, 'vídeo protegido não pode ter o botão de excluir')
    await shot(page, 'videos-salvos-computador')
    await card.getByRole('button', { name: 'Liberar' }).click()
    await card.getByText(/^Guardado até/).waitFor()
    await card.getByRole('button', { name: 'Excluir' }).click()
    await page.getByRole('button', { name: 'Excluir vídeo' }).click()
    await card.waitFor({ state: 'detached' })

    // Proteger um trecho da gravação contínua e liberar.
    await page.goto(`${URL_BASE}/gravacoes?camera=${camera}&em=${new Date(begin + 5000).toISOString()}`)
    await replayState(page, 'ready')
    await page.getByRole('button', { name: 'Marcar o instante atual como começo' }).click()
    await page.getByRole('button', { name: 'Avançar 10 segundos' }).click()
    await until('avançar', 10, async () => (await clock(page)) > begin + 14_000)
    await page.getByRole('button', { name: 'Marcar o instante atual como fim' }).click()
    await page.getByLabel('Nome (opcional)').fill('Guardar para a seguradora')
    await page.getByRole('button', { name: 'Proteger', exact: true }).click()
    await page.getByText('Guardar para a seguradora').waitFor()
    const refused = await request(page, 'DELETE', `/cameras/${camera}`)
    assert.equal(refused.status, 409)
    assert.match(refused.body.error.message, /protegid/)
    await page.getByRole('button', { name: 'Liberar' }).click()
    await page.getByRole('dialog').getByRole('button', { name: 'Liberar' }).click()
    await page.getByText('Guardar para a seguradora').waitFor({ state: 'detached' })
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('ajuste por câmera e momento salvo ao vivo, com as margens escolhidas', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/configuracoes/cameras/${camera}`)
    const panel = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Gravação', exact: true }) })
    await panel.getByLabel('Antes do evento (segundos)').fill('4')
    await panel.getByLabel('Depois do evento (segundos)').fill('6')
    await panel.getByLabel('Guardar por (dias)').fill('30')
    await panel.getByRole('button', { name: 'Salvar gravação' }).click()
    await page.getByText(/salv/i).first().waitFor()
    await until('ajuste salvo', 10, async () => {
      const saved = await call(page, 'GET', `/cameras/${camera}/options/recording`)
      return saved.pre_seconds === 4 && saved.post_seconds === 6 && saved.retention_days === 30
    })

    await page.goto(`${URL_BASE}/cameras/${camera}`)
    await page.getByRole('button', { name: 'Salvar momento' }).click()
    await page.getByText(/^Momento salvo/).waitFor()
    const [clip] = (await call(page, 'GET', `/clips?camera_id=${camera}&kind=moment`)).items
    const ready = await until('vídeo do momento', 60, async () => {
      const now = await call(page, 'GET', `/clips/${clip.id}`)
      return now.status === 'ready' && now
    })
    const [before, after] = [Date.parse(ready.occurred_at) - Date.parse(ready.started_at), Date.parse(ready.ended_at) - Date.parse(ready.occurred_at)]
    // O vídeo começa no quadro completo anterior ao pedido. O do simulador vem a cada 2 segundos.
    assert.ok(before >= 4000 && before <= 6100 && after >= 6000 && after < 6300, `margens de ${before} e ${after} ms`)
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('armazenamento: mostra o uso, recusa valor errado e guarda o que foi escolhido', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    const saved = await call(page, 'GET', '/system/settings/recording')
    await page.goto(`${URL_BASE}/configuracoes/armazenamento`)
    await page.getByText(/^\d+% em uso$/).waitFor()
    await page.getByRole('cell', { name: 'Entrada de serviço' }).waitFor({ timeout: 30_000 })
    await page.getByLabel('Gravação contínua (dias)').fill('20')
    await page.getByLabel('Avisar ao chegar em (%)').fill('97')
    await page.getByRole('button', { name: 'Salvar' }).click()
    await page.getByText('O aviso precisa vir antes do limite').first().waitFor()
    await page.getByLabel('Avisar ao chegar em (%)').fill('80')
    await page.getByRole('button', { name: 'Salvar' }).click()
    await page.getByText('Configurações salvas').waitFor()
    await page.reload()
    await until('valores guardados', 10, async () => (await page.getByLabel('Gravação contínua (dias)').inputValue()) === '20')
    await shot(page, 'armazenamento-computador')
    await call(page, 'PUT', '/system/settings/recording', saved)
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('quem só acompanha ao vivo não vê gravações', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    const guest = await openAs(page, 'viewer', 'celular')
    try {
      assert.equal(await guest.page.getByRole('link', { name: 'Gravações' }).count(), 0)
      await guest.page.goto(`${URL_BASE}/cameras/${camera}`)
      await guest.page.getByRole('button', { name: 'Tirar foto' }).waitFor()
      assert.equal(await guest.page.getByRole('button', { name: 'Salvar momento' }).count(), 0)
      const days = await request(guest.page, 'GET', `/recordings/days?camera_id=${camera}`)
      assert.equal(days.status, 403)
      assert.deepEqual(guest.problems, [])
    } finally {
      await guest.close()
    }
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})
