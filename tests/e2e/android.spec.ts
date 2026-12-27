import { expect, test } from '@playwright/test'

/** Imita a casca Android para conferir o contrato: mesmos métodos, mesmo formato de resposta de Bridge.kt. */
const shell = (opt: { ir: boolean; latest?: string }) => {
  const w = window as any, secrets: Record<string, string> = {}
  w.calls = []
  w.SmartACNative = {
    call(id: number, method: string, args: string) {
      const a = JSON.parse(args); w.calls.push([method, a])
      const reply = (v: unknown, ok = true) => setTimeout(() => w.__smartac?.(id, ok, JSON.stringify(v ?? null)), 5)
      if (method === 'info') reply({ label: 'Celular de teste, Android 16', ble: false, vault: 'Cofre de teste' })
      else if (method === 'ir.info') reply({ available: opt.ir, ranges: [[30000, 60000]] })
      else if (method === 'secret.get') reply({ value: secrets[a.name] ?? null })
      else if (method === 'secret.set') { secrets[a.name] = a.value; reply(null) }
      else if (method === 'alarm.sync') reply({ exact: true })
      else if (method === 'ui.night') reply({ on: true })
      else if (method === 'http' && a.url.startsWith('https://api.github.com/')) reply({ status: 200, body: JSON.stringify({ tag_name: opt.latest ?? 'v0.0.1' }) })
      else if (['ui.bars', 'ir.transmit', 'secret.remove', 'alarm.done', 'net.info', 'udp.close'].includes(method)) reply(null)
      else reply({ code: 'unsupported', message: `Método desconhecido: ${method}` }, false)
    },
  }
}
const calls = (p: any, m: string) => p.evaluate((m: string) => (window as any).calls.filter((c: any) => c[0] === m).map((c: any) => c[1]), m)

test('Android: acha sozinho o infravermelho do celular, emite, agenda e atende o alarme sem tela', async ({ page }) => {
  await page.addInitScript(shell, { ir: true }); await page.goto('/')
  await expect(page.locator('.simbar')).toHaveCount(0)
  await page.evaluate(() => { location.hash = 'emissores' }); await expect(page.locator('.list').first()).toContainText('Este celular'); await expect(page.locator('.phone')).toContainText('tem infravermelho')
  await page.evaluate(() => { location.hash = 'modelo' }); await page.getByLabel('Procurar').fill('AKB73757604'); await page.locator('.list .row').first().click()
  await page.getByRole('button', { name: 'Continuar' }).click(); await page.getByRole('button', { name: 'Salvar aparelho' }).click()
  await page.locator('.deck').getByRole('button', { name: 'Ligar', exact: true }).click(); await expect(page.locator('.conf b')).toHaveText('Estimado')
  const sent = await calls(page, 'ir.transmit'); expect(sent).toHaveLength(1); expect(sent[0].frequency).toBe(38000); expect(sent[0].pulses.length).toBeGreaterThan(50)
  await page.evaluate(() => { location.hash = 'automacoes' }); await page.getByRole('button', { name: 'Nova' }).click(); await page.getByRole('button', { name: 'Salvar' }).click(); await expect(page.locator('dialog')).toHaveCount(0)
  const { alarms } = (await calls(page, 'alarm.sync')).at(-1); expect(alarms).toHaveLength(1); expect(alarms[0].at).toBeGreaterThan(Date.now())
  // Com a tela aberta, o alarme chega como evento.
  expect(await page.evaluate((id) => (window as any).__smartacEvent('alarm', JSON.stringify({ id })), alarms[0].id)).toBe(true)
  await expect.poll(async () => (await calls(page, 'alarm.done')).length).toBe(1); expect(await calls(page, 'ir.transmit')).toHaveLength(2)
  // Sem tela, a mesma página executa e avisa que terminou.
  await page.goto('about:blank'); await page.goto(`/#executar-${alarms[0].id}`); await expect.poll(async () => (await calls(page, 'alarm.done')).length).toBe(1)
  await page.goto('about:blank'); await page.goto('/#executar-reagendar')
  await expect.poll(async () => (await calls(page, 'alarm.done')).length).toBe(1); expect((await calls(page, 'alarm.sync')).at(-1).alarms).toHaveLength(1); expect(await calls(page, 'ir.transmit')).toHaveLength(0)
})
test('Android: primeira abertura vai da marca ao controle em poucos toques, com as barras do sistema na cor da tela', async ({ page }) => {
  await page.addInitScript(shell, { ir: true }); await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Qual é a marca do seu ar?' })).toBeVisible(); await expect(page.locator('.phone')).toContainText('tem infravermelho')
  await page.locator('.tiles').getByRole('link', { name: 'LG', exact: true }).click(); await expect(page.locator('.ask')).toContainText('Aponte o topo do celular')
  await page.getByRole('button', { name: 'Testar: ligar' }).click(); await page.getByRole('button', { name: 'Sim, funcionou' }).click(); await page.getByRole('button', { name: 'Salvar aparelho' }).click()
  await expect(page.locator('.control')).toBeVisible(); expect(await calls(page, 'ir.transmit')).toHaveLength(1)
  const bars = async () => (await calls(page, 'ui.bars')).at(-1); await expect.poll(bars).toEqual({ top: '#1c4f43', bottom: '#121518', light: false })
  await page.locator('.deck').getByRole('button', { name: 'Desligar', exact: true }).click(); await expect.poll(bars).toEqual({ top: '#171d21', bottom: '#121518', light: false })
  // Embaixo, a barra segue o que encosta no rodapé: o fundo em Ajustes, o painel das marcas no início, e de novo o fundo quando o painel sai da vista.
  const go = (to: string) => page.evaluate((h) => { location.hash = h }, to); await go('ajustes'); await expect.poll(bars).toEqual({ top: '#1c4f43', bottom: '#06080b', light: false })
  await page.setViewportSize({ width: 390, height: 230 }); await go('inicio'); await expect(page.locator('.strip')).toBeVisible(); await page.waitForTimeout(200); expect((await bars()).bottom).toBe('#06080b')
  await page.evaluate(() => scrollTo(0, 400)); await expect.poll(async () => (await bars()).bottom).toBe('#121518'); await page.evaluate(() => scrollTo(0, 0)); await expect.poll(async () => (await bars()).bottom).toBe('#06080b')
})
test('Android: tema automático segue o claro e o escuro do sistema, avisado pela ponte', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'light' }); await page.addInitScript(shell, { ir: true }); await page.goto('/#ajustes'); const html = page.locator('html'), bars = async () => (await calls(page, 'ui.bars')).at(-1)
  await page.getByRole('radio', { name: 'Automático' }).click(); await expect(page.getByRole('radio', { name: 'Automático' })).toHaveAttribute('aria-checked', 'true'); await expect(html).not.toHaveClass(/t-light/)
  const night = (on: boolean) => page.evaluate((v) => (window as any).__smartacEvent('night', JSON.stringify({ on: v })), on)
  await night(false); await expect(html).toHaveClass(/t-light/); await expect.poll(async () => (await bars()).light).toBe(true); await night(true); await expect(html).not.toHaveClass(/t-light/); await expect.poll(async () => (await bars()).light).toBe(false)
})
test('Android: o gesto de voltar fecha o painel aberto antes de sair da tela', async ({ page }) => {
  await page.addInitScript(shell, { ir: true }); await page.goto('/#marca-lg'); await page.locator('.ask').getByRole('button', { name: 'Este celular' }).click(); await expect(page.locator('dialog')).toBeVisible()
  const back = () => page.evaluate(() => (window as any).__smartacEvent('back', '{}')); expect(await back()).toBe(true); await expect(page.locator('dialog')).toHaveCount(0); expect(await back()).toBe(false); expect(new URL(page.url()).hash).toBe('#marca-lg')
})
test('Android: avisa da versão nova uma vez por dia, e só se a pessoa deixar', async ({ page }) => {
  const asked = () => page.evaluate(() => (window as any).calls.filter((c: any) => c[0] === 'http').length)
  await page.addInitScript(shell, { ir: true, latest: 'v99.0.0' }); await page.goto('/'); await expect(page.locator('.offer')).toContainText('Versão 99.0.0 disponível'); await expect(page.locator('.offer a')).toHaveAttribute('href', /releases\/latest\/download\/smart-ac-universal\.apk$/)
  await page.reload(); await expect(page.locator('.tiles')).toBeVisible(); await page.waitForTimeout(300); expect(await asked()).toBe(0)
  await page.evaluate(() => { location.hash = 'ajustes' }); await page.getByRole('switch', { name: 'Avisar quando sair versão nova' }).click(); await page.getByRole('button', { name: 'Verificar' }).click(); await expect(page.getByText('Versão 99.0.0 disponível')).toBeVisible()
})
test('Android sem infravermelho: na marca, explica o que falta em vez de fingir que emite', async ({ page }) => {
  await page.addInitScript(shell, { ir: false }); await page.goto('/#marca-samsung'); await expect(page.getByRole('heading', { name: 'Falta quem emita o sinal' })).toBeVisible(); await expect(page.locator('.try')).toContainText('Este celular não tem infravermelho'); await expect(page.locator('.zap')).toHaveCount(0)
})
test('Android sem infravermelho: avisa e não oferece emitir pelo celular', async ({ page }) => {
  await page.addInitScript(shell, { ir: false }); await page.goto('/#emissores'); await page.getByRole('button', { name: 'Adicionar' }).first().click()
  await expect(page.locator('#em-tipo option[value=phone]')).toHaveAttribute('disabled'); await expect(page.locator('#em-tipo')).toContainText('este não tem'); await expect(page.locator('.phone')).toContainText('não tem infravermelho')
})
