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
const open = async (p: Page, name: string) => { await go(p, 'inicio'); await p.getByRole('link', { name, exact: true }).click(); await expect(p.locator('.control')).toBeVisible() }
const unit = (p: Page, name: string) => p.locator('.units article').filter({ hasText: name })
const conf = (p: Page) => p.locator('.conf b')
const temp = (p: Page) => p.getByRole('slider', { name: 'Temperatura' })
const power = (p: Page, name: 'Ligar' | 'Desligar') => p.locator('.deck').getByRole('button', { name, exact: true })

test('infravermelho: o comando chega à unidade e o estado fica estimado', async ({ app }) => {
  await open(app, 'Ar da sala')
  await app.getByRole('button', { name: 'Aumentar temperatura' }).click()
  await expect(temp(app)).toHaveAttribute('aria-valuenow', '24'); await expect(temp(app)).toContainText('24°C'); await expect(conf(app)).toHaveText('Estimado')
  await go(app, 'simulador'); await expect(unit(app, 'Ar da sala')).toContainText('Resfriar 24 °C'); await expect(app.locator('.sig')).toContainText('SAMSUNG')
})
test('sinal bloqueado: o aplicativo segue estimado e a casa mostra a diferença', async ({ app }) => {
  await go(app, 'simulador'); await app.getByRole('switch', { name: 'Bloquear infravermelho' }).click()
  await open(app, 'Ar da sala'); await power(app, 'Desligar').click(); await expect(conf(app)).toHaveText('Estimado')
  await go(app, 'simulador'); await expect(unit(app, 'Ar da sala')).toContainText('O aplicativo mostra outra coisa')
})
test('Daikin por Wi-Fi: confirma e acompanha o controle original', async ({ app }) => {
  await open(app, 'Ar da suíte'); await expect(conf(app)).toHaveText('Confirmado')
  await go(app, 'simulador'); await unit(app, 'Ar da suíte').getByRole('button', { name: /Controle original/ }).click()
  await open(app, 'Ar da suíte'); await expect(temp(app)).toHaveAttribute('aria-valuenow', '23')
})
test('Wi-Fi fora do ar: falha aparece e o estado vira desconhecido', async ({ app }) => {
  await go(app, 'simulador'); await app.getByRole('switch', { name: 'Derrubar Wi-Fi' }).click()
  await open(app, 'Ar da suíte'); await power(app, 'Desligar').click()
  await expect(app.locator('.toast.error')).toBeVisible({ timeout: 20000 }); await expect(conf(app)).toHaveText('Desconhecido'); await expect(temp(app)).toContainText('--')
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
    const on = app.locator('.deck').getByRole('button', { name: /(^|: )ligar$/i }); if (await on.count()) { await on.click(); await expect(app.locator('.control')).not.toHaveClass(/m-off/) }
    const box = app.locator(skin === 'Moderno' ? '.modern' : '.remote'), n = await box.locator('button').count()
    for (let i = 0; i < n; i++) {
      const b = box.locator('button').nth(i); if (await b.isDisabled() || (await b.getAttribute('aria-checked')) === 'true') continue
      const label = (await b.getAttribute('aria-label')) ?? (await b.innerText()); if (/(^|: )(des)?ligar$/i.test(label)) continue
      const look = () => app.evaluate(() => (document.querySelector('.control') as HTMLElement).innerHTML.replace(/há \d+ s|agora/g, '') + document.querySelectorAll('dialog,.toast').length)
      const before = await look(); await b.click(); await expect.poll(look, { message: `${name}, ${skin}: ${label}`, timeout: 4000 }).not.toBe(before)
      if (await app.locator('dialog').count()) await app.locator('dialog').getByRole('button', { name: 'Fechar' }).click()
    }
  }
})
test('procurar na rede, cadastrar o Gree e comandar com confirmação', async ({ app }) => {
  await go(app, 'buscar'); await app.getByRole('button', { name: 'Autorizar e procurar' }).click()
  await app.locator('.row').filter({ hasText: 'Gree UDP' }).getByRole('button').click(); await app.getByLabel('Ambiente').fill('Quarto infantil'); await app.getByRole('button', { name: 'Salvar aparelho' }).click()
  await power(app, 'Ligar').click(); await expect(conf(app)).toHaveText('Confirmado'); await expect(app.locator('.control')).not.toHaveClass(/m-off/)
})
test('escolher a marca na tela inicial, testar códigos até responder e cadastrar', async ({ app }) => {
  await app.locator('.tiles').getByRole('link', { name: 'Consul' }).click(); const line = app.getByRole('radiogroup', { name: 'Códigos' })
  await expect(line.getByRole('radio', { name: 'Consul 1' })).toBeChecked(); await expect(app.getByRole('heading', { name: 'Toque para ligar o ar' })).toBeVisible()
  await app.getByRole('button', { name: 'Testar: ligar' }).click(); await expect(app.getByRole('heading', { name: 'O ar ligou?' })).toBeVisible()
  // O segundo toque no mesmo código desliga: dá para conferir os dois.
  await app.getByRole('button', { name: 'Testar: desligar' }).click(); await expect(app.getByRole('heading', { name: 'O ar desligou?' })).toBeVisible()
  await app.getByRole('button', { name: 'Não, próximo' }).click(); await expect(line.getByRole('radio').nth(1)).toBeChecked(); await expect(app.getByRole('heading', { name: 'O ar ligou?' })).toBeVisible()
  await app.getByRole('button', { name: 'Código anterior' }).click(); await app.getByRole('button', { name: 'Testar: ligar' }).click()
  await app.getByRole('button', { name: 'Sim, funcionou' }).click(); await app.getByLabel('Nome', { exact: true }).fill('Ar da cozinha'); await app.getByRole('button', { name: 'Salvar aparelho' }).click()
  // O teste ligou o ar em 23 °C: o aparelho já entra assim, como estimado.
  await expect(app.getByRole('heading', { name: 'Ar da cozinha' })).toBeVisible(); await expect(conf(app)).toHaveText('Estimado'); await expect(temp(app)).toContainText('23°C'); await power(app, 'Desligar').click(); await expect(app.locator('.control')).toHaveClass(/m-off/)
})
test('mostrador: arrastar e teclado mudam a temperatura; tocar no centro não muda nada', async ({ app }) => {
  await open(app, 'Ar da suíte'); const dial = temp(app), b = (await dial.boundingBox())!, z = b.width / 320, at = (r: number, deg: number) => [b.x + (160 + r * Math.cos((deg * Math.PI) / 180)) * z, b.y + (156 + r * Math.sin((deg * Math.PI) / 180)) * z] as const
  const [min, max] = [Number(await dial.getAttribute('aria-valuemin')), Number(await dial.getAttribute('aria-valuemax'))]
  await app.mouse.click(...at(10, 0)); await expect(dial).toHaveAttribute('aria-valuenow', '22')
  await app.mouse.move(...at(138, 200)); await app.mouse.down(); await app.mouse.move(...at(138, 270), { steps: 4 }); await app.mouse.up(); await expect(dial).toHaveAttribute('aria-valuenow', String((min + max) / 2)); await expect(conf(app)).toHaveText('Confirmado')
  await app.mouse.move(...at(138, 270)); await app.mouse.down(); await app.mouse.move(...at(138, 60), { steps: 6 }); await app.mouse.up(); await expect(dial).toHaveAttribute('aria-valuenow', String(max))
  await dial.focus(); await app.keyboard.press('ArrowDown'); await expect(dial).toHaveAttribute('aria-valuenow', String(max - 0.5))
})
test('mostrador no toque: o arco muda a temperatura sem rolar; o meio e a parte de baixo rolam sem mudar', async ({ browser }) => {
  const c = await browser.newContext({ viewport: { width: 360, height: 640 }, hasTouch: true, isMobile: true }), p = await c.newPage(), cdp = await c.newCDPSession(p); await p.goto('/'); await expect(p.locator('.strip')).toHaveCount(4); await open(p, 'Ar da suíte')
  const dial = temp(p), now = async () => [await dial.getAttribute('aria-valuenow'), await p.evaluate(() => scrollY)] as const
  const touch = (type: string, at?: { x: number; y: number }) => cdp.send('Input.dispatchTouchEvent', { type: type as 'touchStart', touchPoints: at ? [at] : [] })
  /** Desliza o dedo passo a passo, a partir de um ponto do mostrador; o navegador decide se rola. */
  const swipe = async (r: number, deg: number, dx: number, dy: number) => {
    await p.evaluate(() => scrollTo(0, 0)); await p.waitForTimeout(80); const b = (await dial.boundingBox())!, z = b.width / 320, x = b.x + (160 + r * Math.cos((deg * Math.PI) / 180)) * z, y = b.y + (156 + r * Math.sin((deg * Math.PI) / 180)) * z
    await touch('touchStart', { x, y }); for (let i = 1; i <= 10; i++) { await touch('touchMove', { x: x + (dx * i) / 10, y: y + (dy * i) / 10 }); await p.waitForTimeout(12) } await touch('touchEnd'); await p.waitForTimeout(200)
  }
  const [start] = await now()
  await swipe(20, 90, 0, -120); expect((await now())[0]).toBe(start); expect((await now())[1]).toBeGreaterThan(60)
  await swipe(110, 130, 0, -100); expect((await now())[0]).toBe(start); expect((await now())[1]).toBeGreaterThan(40)
  await swipe(138, 190, 40, -90); expect((await now())[0]).not.toBe(start); expect((await now())[1]).toBe(0)
  // Desligado, deslizar por cima do arco também só rola; tocar nele oferece ligar.
  await power(p, 'Desligar').click(); await expect(p.locator('.control')).toHaveClass(/m-off/); await swipe(138, 270, 0, -100); expect((await now())[1]).toBeGreaterThan(40); await expect(p.locator('.toast')).toHaveCount(0)
  await p.evaluate(() => scrollTo(0, 0)); const b = (await dial.boundingBox())!; await p.touchscreen.tap(b.x + b.width / 2, b.y + ((156 - 138) * b.width) / 320); await expect(p.locator('.toast')).toContainText('Ligue o aparelho'); await c.close()
})
test('tema claro e escuro: escuro de início, a escolha fica guardada', async ({ app }) => {
  const bg = () => app.evaluate(() => getComputedStyle(document.body).backgroundColor); expect(await bg()).toBe('rgb(6, 8, 11)')
  await go(app, 'ajustes'); await app.getByRole('radio', { name: 'Claro' }).click(); await expect.poll(bg).toBe('rgb(238, 243, 241)'); await app.reload(); await expect.poll(bg).toBe('rgb(238, 243, 241)')
  await app.emulateMedia({ colorScheme: 'dark' }); await app.getByRole('radio', { name: 'Automático' }).click(); await expect.poll(bg).toBe('rgb(6, 8, 11)'); await app.emulateMedia({ colorScheme: 'light' }); await expect.poll(bg).toBe('rgb(238, 243, 241)')
})
test('quem já usava recebe o visual novo uma vez, e depois vale a escolha', async ({ app }) => {
  // Regrava os dados como a versão 1.0 deixava: sem a marca do visual, tema do sistema e controle original.
  const old = () => app.evaluate(async () => {
    const name = (await indexedDB.databases()).map((d) => d.name!).find((n) => /sim/.test(n))!, db = await new Promise<IDBDatabase>((r) => { const q = indexedDB.open(name); q.onsuccess = () => r(q.result) })
    const tx = db.transaction(['settings', 'devices'], 'readwrite'), s = tx.objectStore('settings'), d = tx.objectStore('devices'); s.put({ theme: 'light', haUrl: '', catalogUrl: 'https://example.com/x.json', vibrate: false, follow: {} }, 'app')
    const all = d.getAll(); all.onsuccess = () => { for (const x of all.result) d.put({ ...x, look: { ...x.look, skin: 'original' } }, x.id) }
    await new Promise((r) => { tx.oncomplete = r }); db.close()
  })
  await old(); await app.reload(); await open(app, 'Ar da sala'); await expect(app.locator('.modern')).toBeVisible(); await expect(app.locator('html')).not.toHaveClass(/t-light/)
  await app.getByRole('radio', { name: 'Controle original' }).click(); await expect(app.locator('.remote')).toBeVisible(); await app.reload(); await expect(app.locator('.remote')).toBeVisible()
})
test('instalar: link fixo do APK e código QR', async ({ app }) => {
  await app.locator('.simbar').getByRole('link', { name: 'Baixar o app' }).click(); await expect(app.getByRole('link', { name: 'Baixar o aplicativo' })).toHaveAttribute('href', 'https://github.com/Douglaslopes24/Smart-AC-Universal/releases/latest/download/smart-ac-universal.apk')
  await expect(app.getByRole('img', { name: /Código QR/ })).toBeVisible()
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
  await open(app, 'Ar da sala'); await expect(app.locator('.modern').getByRole('button', { name: 'Turbo' })).toHaveCount(1)
  await app.getByRole('link', { name: 'Personalizar' }).click(); await app.getByRole('button', { name: 'Ocultar Turbo' }).click(); await app.getByLabel('Nome', { exact: true }).fill('Ar da TV'); await expect(app.getByRole('button', { name: 'Mostrar Turbo' })).toBeVisible(); await app.waitForTimeout(800)
  await app.reload(); await open(app, 'Ar da TV'); await expect(app.locator('.modern').getByRole('button', { name: 'Turbo' })).toHaveCount(0)
  await app.getByRole('radio', { name: 'Controle original' }).click(); await expect(app.locator('.remote').getByRole('button', { name: /^Turbo/ })).toHaveCount(0)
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
    for (const h of ['inicio', 'adicionar', 'buscar', 'modelo', 'marca-lg', 'modelos-samsung', 'instalar', 'aprender', 'home-assistant', 'automacoes', 'historico', 'ajustes', 'emissores', 'base', 'copia', 'sobre', 'simulador', ...ids, ...ids.map((i) => i.replace('ar-', 'ajustar-'))]) {
      await go(app, h); await app.waitForTimeout(60); expect(await app.evaluate(() => document.documentElement.scrollWidth - innerWidth), `${h} em ${width}`).toBeLessThanOrEqual(0) } }
})
