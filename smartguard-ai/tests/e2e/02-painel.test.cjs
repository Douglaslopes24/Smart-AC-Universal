const { test } = require('node:test')
const { assert, URL_BASE, openBrowser, login, assertFits, shot } = require('./base.cjs')

test('o painel recebe medições novas sem recarregar', async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await login(page)
    const cookie = (await page.context().cookies()).find((item) => item.name === 'sg_session')
    assert.ok(cookie.httpOnly && cookie.secure && cookie.sameSite === 'Strict', 'cookie de sessão mal protegido')
    const stamps = new Set()
    page.on('websocket', () => {})
    const meter = page.getByRole('meter', { name: 'Uso do processador' })
    await meter.waitFor()
    for (let i = 0; i < 24 && stamps.size < 2; i++) {
      stamps.add(await meter.getAttribute('aria-valuenow'))
      await page.waitForTimeout(500)
    }
    assert.ok(stamps.size >= 2, 'o uso do processador não mudou em 12 segundos')
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})

for (const size of ['computador', 'tablet', 'celular'])
  test(`todas as páginas cabem na tela: ${size}`, async () => {
    const { browser, page, problems } = await openBrowser(size)
    try {
      await login(page)
      await page.getByRole('meter', { name: 'Uso da memória' }).waitFor()
      await page.waitForTimeout(400)
      await assertFits(page, 'Painel')
      await shot(page, `painel-${size}`)
      for (const [url, title] of [
        ['/sistema', 'Registros do sistema'],
        ['/sistema?aba=auditoria', 'Quem entrou'],
        ['/configuracoes/local', 'Nome do local'],
        ['/configuracoes/usuarios', 'Novo usuário'],
        ['/conta', 'Trocar senha'],
      ]) {
        await page.goto(URL_BASE + url)
        await page.getByText(title).first().waitFor()
        await page.waitForTimeout(250)
        await assertFits(page, url)
        await shot(page, `${url.replace(/[^a-z]+/g, '-').replace(/^-|-$/g, '')}-${size}`)
      }
      assert.deepEqual(problems, [])
    } finally {
      await browser.close()
    }
  })

test('usuário novo troca a senha provisória e só vê o que o perfil permite', async () => {
  const admin = await openBrowser()
  const guest = await openBrowser('celular')
  const username = `visita${Date.now() % 1e6}`
  try {
    await login(admin.page)
    await admin.page.goto(`${URL_BASE}/configuracoes/usuarios`)
    await admin.page.getByRole('button', { name: 'Novo usuário' }).click()
    await admin.page.getByLabel('Nome', { exact: true }).fill('Visita de teste')
    await admin.page.getByLabel('Usuário', { exact: true }).fill(username)
    await admin.page.getByLabel('Senha provisória', { exact: true }).fill('provisoria-123')
    await admin.page.getByRole('button', { name: 'Criar usuário' }).click()
    await admin.page.getByText(`${username}, visualizador`).waitFor()

    await guest.page.goto(URL_BASE)
    await guest.page.getByLabel('Usuário').fill(username)
    await guest.page.getByLabel('Senha').fill('provisoria-123')
    await guest.page.getByRole('button', { name: 'Entrar' }).click()
    await guest.page.getByRole('heading', { name: 'Crie a sua senha' }).waitFor()
    await guest.page.getByLabel('Senha atual').fill('provisoria-123')
    await guest.page.getByLabel('Nova senha', { exact: true }).fill('outra-frase-longa')
    await guest.page.getByLabel('Repita a nova senha').fill('outra-frase-longa')
    await guest.page.getByRole('button', { name: 'Salvar e continuar' }).click()
    await guest.page.getByRole('heading', { name: 'Painel' }).waitFor()
    assert.equal(await guest.page.getByRole('link', { name: 'Configurações' }).count(), 0)
    const status = await guest.page.evaluate(() => fetch('/api/v1/users').then((r) => r.status))
    assert.equal(status, 403)

    // Bloquear a conta derruba a sessão aberta.
    await admin.page.getByRole('button', { name: 'Excluir Visita de teste' }).last().click()
    await admin.page.getByRole('button', { name: 'Excluir', exact: true }).click()
    await admin.page.getByText('Usuário excluído').waitFor()
    await guest.page.reload()
    await guest.page.getByRole('button', { name: 'Entrar' }).waitFor()
    assert.deepEqual([...admin.problems, ...guest.problems], [])
  } finally {
    await admin.browser.close()
    await guest.browser.close()
  }
})
