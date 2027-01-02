/** Câmeras com vídeo simulado (perfil "simulacao" do Compose). SIMULATOR_PASSWORD é a senha do simulador. */
const { test } = require('node:test')
const { assert, URL_BASE, CAMERA, openBrowser, login, assertFits, shot, call, assertPlaying } = require('./base.cjs')

test('cadastro pelo endereço: testa, salva e mostra o vídeo andando', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.getByRole('navigation').getByRole('link', { name: 'Câmeras' }).first().click()
    await page.getByRole('link', { name: 'Adicionar câmera' }).first().click()
    await page.getByRole('button', { name: /Pelo endereço RTSP/ }).click()
    await page.getByLabel('Nome', { exact: true }).fill('Praça')
    await page.getByLabel('Endereço da imagem principal').fill(`rtsp://simulador:8554/video/pessoas.mp4`)
    await page.getByLabel(/Endereço da imagem secundária/).fill(`rtsp://simulador:8554/video/curto.mp4`)
    await page.getByLabel('Usuário da câmera').fill(CAMERA.username)
    await page.getByLabel('Senha da câmera').fill('senha-errada')
    await page.getByRole('button', { name: 'Testar conexão' }).click()
    await page.getByText('Usuário ou senha incorretos.').waitFor()
    await page.getByLabel('Senha da câmera').fill(CAMERA.password)
    await page.getByRole('button', { name: 'Testar conexão' }).click()
    await page.getByText('768 × 576, 10 quadros por segundo, H.264').waitFor()
    await page.getByRole('img', { name: 'Imagem secundária: imagem recebida no teste' }).waitFor()
    await shot(page, 'camera-teste-computador')
    await page.getByRole('button', { name: 'Adicionar câmera' }).click()
    await page.getByRole('heading', { name: 'Praça' }).waitFor()
    const main = await assertPlaying(page)
    assert.equal(main.width, 768)
    await page.getByText('Simulação').first().waitFor()
    await page.getByText('768 × 576, 10 quadros por segundo').waitFor({ timeout: 40_000 })
    await shot(page, 'camera-computador')

    await page.getByRole('button', { name: 'Menos dados' }).click()
    await page.waitForFunction(() => document.querySelector('video').videoWidth === 384, null, { timeout: 20_000 })
    const photo = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Tirar foto' }).click()
    assert.match((await photo).suggestedFilename(), /^praca_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d\.jpg$/)
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('cadastro pela marca: o sistema monta o endereço e mostra cada canal', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    await page.goto(`${URL_BASE}/configuracoes/cameras/nova`)
    await page.getByRole('button', { name: /Pela marca/ }).click()
    await page.getByLabel('Nome do equipamento').fill('Gravador simulado')
    await page.getByLabel('Marca').selectOption('intelbras')
    await page.getByLabel('IP ou nome na rede').fill('simulador')
    await page.getByLabel('Porta RTSP').fill('8554')
    await page.getByLabel('Usuário').fill(CAMERA.username)
    await page.getByLabel('Senha').fill(CAMERA.password)
    await page.getByLabel('Quantidade de canais').fill('2')
    await page.getByRole('button', { name: 'Testar conexão' }).click()
    await page.getByRole('img', { name: 'Imagem do canal 2' }).waitFor({ timeout: 40_000 })
    await page.getByLabel('Nome do canal 2').fill('Estoque')
    await shot(page, 'camera-marca-computador')
    await page.getByRole('button', { name: 'Adicionar 2 câmeras' }).click()
    await page.getByRole('link', { name: 'Abrir Estoque' }).waitFor()
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

test('ambientes e grade: organiza, filtra e cabe em qualquer tela', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    for (const name of ['Rua', 'Fundos']) {
      await page.goto(`${URL_BASE}/configuracoes/cameras`)
      await page.getByRole('button', { name: 'Novo ambiente' }).click()
      await page.getByLabel('Nome', { exact: true }).fill(name)
      await page.getByRole('button', { name: 'Criar ambiente' }).click()
      await page.getByRole('button', { name: `Renomear ${name}` }).waitFor()
    }
    const environments = await call(page, 'GET', '/environments')
    for (const [index, name] of ['Esquina', 'Quintal'].entries())
      await call(page, 'POST', '/cameras', {
        name, environment_id: environments[index].id, ...CAMERA,
        main_url: 'rtsp://simulador:8554/video/pessoas.mp4', sub_url: 'rtsp://simulador:8554/video/curto.mp4',
      })
    await page.goto(`${URL_BASE}/cameras`)
    await page.getByRole('button', { name: 'Fundos' }).click()
    await page.getByRole('link', { name: 'Abrir Esquina' }).waitFor({ state: 'detached' })
    await page.getByRole('link', { name: 'Abrir Quintal' }).waitFor()
    await page.getByRole('button', { name: 'Todas' }).click()
    const tile = page.locator('article').filter({ hasText: 'Esquina' })
    await assertPlaying(page, tile)
    await shot(page, 'cameras-computador')
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
  for (const size of ['tablet', 'celular']) {
    const phone = await openBrowser(size)
    try {
      await login(phone.page)
      for (const url of ['/cameras', '/configuracoes/cameras', '/configuracoes/cameras/nova']) {
        await phone.page.goto(URL_BASE + url)
        await phone.page.getByRole('heading').first().waitFor()
        await phone.page.waitForTimeout(url === '/cameras' ? 6000 : 600)
        await assertFits(phone.page, `${url} ${size}`)
        await shot(phone.page, `${url.replace(/[^a-z]+/g, '-').slice(1)}-${size}`)
      }
      await phone.page.goto(`${URL_BASE}/cameras`)
      await phone.page.getByRole('link', { name: 'Abrir Esquina' }).click()
      await assertPlaying(phone.page)
      await assertFits(phone.page, `câmera ${size}`)
      await shot(phone.page, `camera-${size}`)
      assert.deepEqual(phone.problems, [])
    } finally {
      await phone.browser.close()
    }
  }
})
