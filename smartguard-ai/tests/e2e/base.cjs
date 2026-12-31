/** Apoio dos testes de ponta a ponta. Rodam contra uma instalação de verdade, pelo navegador. */
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require('playwright')

const URL_BASE = process.env.SMARTGUARD_URL ?? 'https://localhost'
const SHOTS = process.env.SCREENSHOTS
const OWNER = { username: 'dono', password: process.env.E2E_PASSWORD ?? 'porteira-azul-77' }

const sizes = {
  computador: { width: 1440, height: 900 },
  tablet: { width: 820, height: 1180 },
  celular: { width: 390, height: 844 },
}

/** Abre um contexto limpo e anota tudo que o navegador reclamar. */
async function openBrowser(size = 'computador', options = {}) {
  const browser = await chromium.launch()
  const context = await browser.newContext({
    viewport: sizes[size],
    ignoreHTTPSErrors: true, // o certificado é da instalação, e não de uma autoridade pública
    locale: 'pt-BR',
    deviceScaleFactor: SHOTS ? 2 : 1,
    isMobile: size === 'celular',
    hasTouch: size !== 'computador',
    ...options,
  })
  const page = await context.newPage()
  const problems = []
  page.on('pageerror', (error) => problems.push(`erro: ${error.message}`))
  page.on('console', (message) => {
    // Respostas 401 e 422 esperadas aparecem no console como "Failed to load resource".
    if (message.type() === 'error' && !/Failed to load resource/.test(message.text())) problems.push(message.text())
  })
  return { browser, context, page, problems }
}

async function login(page, { username, password } = OWNER) {
  await page.goto(URL_BASE)
  await page.getByLabel('Usuário').fill(username)
  await page.getByLabel('Senha').fill(password)
  await page.getByRole('button', { name: 'Entrar' }).click()
  await page.getByRole('heading', { name: 'Painel' }).waitFor()
}

/** Página que rola para o lado no celular é defeito. */
async function assertFits(page, name) {
  const extra = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  assert.ok(extra <= 0, `${name}: a página passa ${extra} px da largura da tela`)
}

async function shot(page, name) {
  if (!SHOTS) return
  fs.mkdirSync(SHOTS, { recursive: true })
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`) })
}

module.exports = { assert, URL_BASE, OWNER, sizes, openBrowser, login, assertFits, shot }
