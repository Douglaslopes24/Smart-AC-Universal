import { expect, test as base, type Page } from '@playwright/test'

/** Qualquer erro de página ou de console reprova o teste. */
const test = base.extend<{ app: Page }>({
  app: async ({ page }, use) => {
    const errors: string[] = []
    page.on('pageerror', (e) => errors.push(e.message)); page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
    await page.goto('/'); await expect(page.locator('.strip')).toHaveCount(4)
    await use(page)
    expect(errors).toEqual([])
  },
})
const go = async (p: Page, hash: string) => { await p.evaluate((h) => { location.hash = h }, hash) }
const open = async (p: Page, name: string) => { await go(p, 'inicio'); await p.getByRole('link', { name: `Abrir ${name}` }).click(); await expect(p.locator('.control')).toBeVisible() }
const unit = (p: Page, name: string) => p.locator('.units article').filter({ hasText: name })
const conf = (p: Page) => p.locator('.conf b')

test('infravermelho: o comando chega à unidade e o estado fica estimado', async ({ app }) => {
  await open(app, 'Ar da sala')
  await app.getByRole('group', { name: 'Temperatura' }).getByRole('button').first().click()
  await expect(app.locator('.now')).toContainText('24 °C'); await expect(conf(app)).toHaveText('Estimado')
  await go(app, 'simulador'); await expect(unit(app, 'Ar da sala')).toContainText('Resfriar 24 °C'); await expect(app.locator('.sig')).toContainText('SAMSUNG')
})
test('sinal bloqueado: o aplicativo segue estimado e a casa mostra a diferença', async ({ app }) => {
  await go(app, 'simulador'); await app.getByRole('switch', { name: 'Bloquear infravermelho' }).click()
  await open(app, 'Ar da sala'); await app.locator('.remote').getByRole('button', { name: 'Desligar', exact: true }).click(); await expect(conf(app)).toHaveText('Estimado')
  await go(app, 'simulador'); await expect(unit(app, 'Ar da sala')).toContainText('O aplicativo mostra outra coisa')
})
test('Daikin por Wi-Fi: confirma e acompanha o controle original', async ({ app }) => {
  await open(app, 'Ar da suíte'); await expect(conf(app)).toHaveText('Confirmado')
  await go(app, 'simulador'); await unit(app, 'Ar da suíte').getByRole('button', { name: /Controle original/ }).click()
  await open(app, 'Ar da suíte'); await expect(app.locator('.now')).toContainText('23 °C')
})
test('Wi-Fi fora do ar: falha aparece e o estado vira desconhecido', async ({ app }) => {
  await go(app, 'simulador'); await app.getByRole('switch', { name: 'Derrubar Wi-Fi' }).click()
  await open(app, 'Ar da suíte'); await app.locator('.remote').getByRole('button', { name: 'Desligar', exact: true }).click()
  await expect(app.locator('.toast.error')).toBeVisible({ timeout: 20000 }); await expect(conf(app)).toHaveText('Desconhecido')
  await go(app, 'historico'); await expect(app.locator('.day li').first()).toContainText('Falhou')
})
test('Home Assistant cai, reconecta e atualiza em tempo real', async ({ app }) => {
  await go(app, 'simulador'); const s = app.getByRole('switch', { name: 'Derrubar Home Assistant' }); await s.click()
  await go(app, 'home-assistant'); await expect(app.locator('.row').first()).not.toContainText('Conectado,')
  await go(app, 'simulador'); await s.click(); await go(app, 'home-assistant'); await expect(app.locator('.row').first()).toContainText('Conectado', { timeout: 25000 })
  await go(app, 'simulador'); await unit(app, 'Ar da varanda').getByRole('button', { name: 'Desligar no original' }).click()
  await open(app, 'Ar da varanda'); await expect(app.locator('.control')).toHaveClass(/m-off/); await expect(conf(app)).toHaveText('Confirmado')
})
test('todo botão de todo controle faz alguma coisa', async ({ app }) => {
  test.setTimeout(90000)
  for (const name of ['Ar da sala', 'Ar do quarto', 'Ar da suíte', 'Ar da varanda']) for (const skin of ['Controle original', 'Moderno']) {
    await open(app, name); await app.getByRole('radio', { name: skin }).click()
    const on = app.locator('.deck').getByRole('button', { name: 'Ligar', exact: true }); if (await on.count()) { await on.click(); await expect(app.locator('.control')).not.toHaveClass(/m-off/) }
    const box = app.locator(skin === 'Moderno' ? '.modern' : '.remote'), n = await box.locator('button').count()
    for (let i = 0; i < n; i++) {
      const b = box.locator('button').nth(i); if (await b.isDisabled() || (await b.getAttribute('aria-checked')) === 'true') continue
      const label = (await b.getAttribute('aria-label')) ?? (await b.innerText()); if (/^(Desligar|Ligar)/.test(label)) continue
      // Botão já ativo de um grupo (ex.: "Parada" com a aleta parada) não tem o que mudar.
      if (skin === 'Moderno' && (await b.getAttribute('aria-pressed')) === 'true' && await b.evaluate((e) => !!e.closest('.opts'))) continue
      const look = () => app.evaluate(() => (document.querySelector('.control') as HTMLElement).innerHTML.replace(/há \d+ s|agora/g, '') + document.querySelectorAll('dialog,.toast').length)
      const before = await look(); await b.click(); await expect.poll(look, { message: `${name}, ${skin}: ${label}`, timeout: 4000 }).not.toBe(before)
      if (await app.locator('dialog').count()) await app.locator('dialog').getByRole('button', { name: 'Fechar' }).click()
    }
  }
})
test('procurar na rede, cadastrar o Gree e comandar com confirmação', async ({ app }) => {
  await go(app, 'buscar'); await app.getByRole('button', { name: 'Autorizar e procurar' }).click()
  await app.locator('.row').filter({ hasText: 'Gree UDP' }).getByRole('button').click(); await app.getByLabel('Ambiente').fill('Quarto infantil'); await app.getByRole('button', { name: 'Salvar aparelho' }).click()
  await app.locator('.remote').getByRole('button', { name: 'Ligar', exact: true }).click(); await expect(conf(app)).toHaveText('Confirmado'); await expect(app.locator('.control')).not.toHaveClass(/m-off/)
})
test('escolher modelo pela base e cadastrar', async ({ app }) => {
  await go(app, 'modelo'); await app.getByLabel('Procurar').fill('CBV12'); await app.locator('.list .row').first().click()
  await expect(app.locator('.facts')).toContainText('Resfriar'); await app.getByRole('radio', { name: /RM da sala/ }).click(); await app.getByRole('button', { name: 'Testar: ligar' }).click(); await expect(app.getByText('Sinal enviado')).toBeVisible()
  await app.getByRole('button', { name: 'Continuar' }).click(); await app.getByLabel('Nome', { exact: true }).fill('Ar novo'); await app.getByRole('button', { name: 'Salvar aparelho' }).click(); await expect(app.getByRole('heading', { name: 'Ar novo' })).toBeVisible()
})
test('aprender pelo controle original reconhece o protocolo', async ({ app }) => {
  await go(app, 'aprender'); await app.locator('.learn button').first().click(); await app.getByRole('button', { name: /Apertar o controle original/ }).click()
  await expect(app.locator('.found, .toast').first()).toBeVisible({ timeout: 10000 })
})
test('personalizar: ocultar botão, renomear e persistir após recarregar', async ({ app }) => {
  await open(app, 'Ar da sala'); await expect(app.locator('.remote').getByRole('button', { name: /^Turbo/ })).toHaveCount(1)
  await app.locator('.stage .top a').last().click(); await app.getByRole('button', { name: 'Ocultar Turbo' }).click(); await app.getByLabel('Nome', { exact: true }).fill('Ar da TV'); await expect(app.getByRole('button', { name: 'Mostrar Turbo' })).toBeVisible(); await app.waitForTimeout(800)
  await app.reload(); await open(app, 'Ar da TV'); await expect(app.locator('.remote').getByRole('button', { name: /^Turbo/ })).toHaveCount(0)
})
test('automação: criar, executar e registrar no histórico', async ({ app }) => {
  await go(app, 'automacoes'); await app.getByRole('button', { name: 'Nova' }).click(); await app.locator('#au-aparelho').selectOption({ label: 'Ar da varanda' }); await app.getByRole('button', { name: 'Salvar' }).click()
  await app.locator('.row-t.link').click(); await app.getByRole('button', { name: 'Executar agora' }).click(); await expect(app.locator('.toast', { hasText: 'Teste' })).toBeVisible()
  await go(app, 'historico'); await expect(app.locator('.day li').first()).toContainText('por automação'); await expect(app.locator('.day li').first()).toContainText('Confirmado')
})
test('nenhuma tela transborda na horizontal', async ({ app }) => {
  test.setTimeout(90000)
  const ids = await app.locator('.strip a').evaluateAll((l) => l.map((a) => (a as HTMLAnchorElement).hash.slice(1)))
  for (const width of [320, 360, 720, 1280]) { await app.setViewportSize({ width, height: 800 })
    for (const h of ['inicio', 'adicionar', 'buscar', 'modelo', 'testar', 'aprender', 'home-assistant', 'automacoes', 'historico', 'ajustes', 'emissores', 'base', 'copia', 'sobre', 'simulador', ...ids, ...ids.map((i) => i.replace('ar-', 'ajustar-'))]) {
      await go(app, h); await app.waitForTimeout(60); expect(await app.evaluate(() => document.documentElement.scrollWidth - innerWidth), `${h} em ${width}`).toBeLessThanOrEqual(0) } }
})
