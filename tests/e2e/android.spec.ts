import { expect, test } from '@playwright/test'

/** Imita a casca Android para conferir o contrato: mesmos métodos, mesmo formato de resposta de Bridge.kt. */
const shell = (opt: { ir: boolean }) => {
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
      else if (['ir.transmit', 'secret.remove', 'alarm.done', 'net.info', 'udp.close'].includes(method)) reply(null)
      else reply({ code: 'unsupported', message: `Método desconhecido: ${method}` }, false)
    },
  }
}
const calls = (p: any, m: string) => p.evaluate((m: string) => (window as any).calls.filter((c: any) => c[0] === m).map((c: any) => c[1]), m)

test('Android: cadastra o infravermelho do celular, emite, agenda e atende o alarme sem tela', async ({ page }) => {
  await page.addInitScript(shell, { ir: true }); await page.goto('/')
  await expect(page.locator('.simbar')).toHaveCount(0)
  await page.evaluate(() => { location.hash = 'emissores' }); await page.getByRole('button', { name: 'Adicionar' }).first().click()
  await page.locator('#em-tipo').selectOption('phone'); await page.getByRole('button', { name: 'Testar e salvar' }).click()
  await expect(page.locator('dialog')).toHaveCount(0)
  await page.evaluate(() => { location.hash = 'modelo' }); await page.getByLabel('Procurar').fill('AKB73757604'); await page.locator('.list .row').first().click()
  await page.getByRole('button', { name: 'Continuar' }).click(); await page.getByRole('button', { name: 'Salvar aparelho' }).click()
  await page.locator('.remote').getByRole('button', { name: 'Ligar', exact: true }).click(); await expect(page.locator('.conf b')).toHaveText('Estimado')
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
test('Android sem infravermelho: avisa e não oferece emitir pelo celular', async ({ page }) => {
  await page.addInitScript(shell, { ir: false }); await page.goto('/#emissores'); await page.getByRole('button', { name: 'Adicionar' }).first().click()
  await expect(page.locator('#em-tipo option[value=phone]')).toHaveAttribute('disabled'); await expect(page.locator('#em-tipo')).toContainText('este não tem')
})
