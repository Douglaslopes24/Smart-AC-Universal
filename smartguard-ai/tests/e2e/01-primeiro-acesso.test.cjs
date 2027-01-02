const { test } = require('node:test')
const { assert, URL_BASE, OWNER, openBrowser, shot } = require('./base.cjs')

const code = process.env.SETUP_CODE

test('primeiro acesso cria o administrador e abre o painel com medições reais', { skip: !code && 'sem SETUP_CODE' }, async () => {
  const { browser, page, problems } = await openBrowser()
  try {
    await page.goto(URL_BASE)
    await page.getByRole('heading', { name: 'Primeiro acesso' }).waitFor()
    await page.getByLabel('Código de configuração').fill('AAAA-BBBB-CCCC')
    await page.getByRole('button', { name: 'Continuar' }).click()
    await page.getByLabel('Nome do local').fill('Local de testes')
    await page.getByRole('button', { name: 'Continuar' }).click()
    await page.getByLabel('Seu nome').fill('Conta de teste')
    await page.getByLabel('Usuário').fill(OWNER.username)
    await page.getByLabel('Senha', { exact: true }).fill(OWNER.password)
    await page.getByLabel('Repita a senha').fill(OWNER.password)
    await page.getByRole('button', { name: 'Criar administrador' }).click()
    await page.getByText('Código incorreto.').waitFor()
    await shot(page, 'primeiro-acesso')
    await page.getByLabel('Código de configuração').fill(code.toLowerCase())
    await page.getByRole('button', { name: 'Continuar' }).click()
    await page.getByRole('button', { name: 'Continuar' }).click()
    await page.getByRole('button', { name: 'Criar administrador' }).click()
    await page.getByRole('heading', { name: 'Painel' }).waitFor()
    await page.getByText('Todos funcionando').waitFor({ timeout: 30_000 })
    assert.deepEqual(problems, [])
  } finally {
    await browser.close()
  }
})
