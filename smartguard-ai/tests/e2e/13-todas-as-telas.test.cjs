/**
 * Todas as páginas, nos três tamanhos e nos dois temas: cabem na tela, não reclamam no console e passam na verificação
 * automática de acessibilidade (axe-core, WCAG 2.2 nível AA). Depois, cada botão de cada página é clicado, e todos precisam
 * fazer alguma coisa. Nessa parte, o que mudaria dados é recusado antes de chegar ao servidor: nada se estraga, e a tela tem
 * de explicar a recusa em vez de quebrar.
 */
const { describe, test, before } = require('node:test')
const fs = require('node:fs')
const path = require('node:path')
const { assert, URL_BASE, openBrowser, login, until, assertFits, shot, call, addCamera } = require('./base.cjs')

const FRONTEND = path.join(__dirname, '../../frontend')
const AXE = fs.readFileSync(path.join(FRONTEND, 'node_modules/axe-core/axe.min.js'), 'utf8')
const RULES = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice']
const WORKERS = 4
/** Caminhos que o painel conhece, tirados do próprio código: uma página nova sem teste faz este arquivo falhar. */
const PATHS = [...fs.readFileSync(path.join(FRONTEND, 'src/App.tsx'), 'utf8').matchAll(/path: '([^'*]+)'/g)].map(([, name]) => name)

let routes
let storageState

before(async () => {
  const { browser, context, page } = await openBrowser()
  try {
    await login(page)
    const camera = await addCamera(page, 'Câmera de todas as telas')
    await call(page, 'POST', `/cameras/${camera}/zones`, {
      name: 'Caminho', kind: 'protected', level: 'suspect', points: [[0, 0.34], [0.3, 0.34], [1, 0.6], [1, 0.8], [0, 0.45]],
    })
    const incident = await until('um incidente', 170, async () => (await call(page, 'GET', `/incidents?camera_id=${camera}`)).items[0]?.id)
    routes = [
      '/', '/cameras', `/cameras/${camera}`, `/cameras/${camera}/zonas`, '/incidentes', `/incidentes/${incident}`, '/gravacoes', '/gravacoes/salvos',
      '/analise', '/analise/padroes', '/analise/comportamento', '/sistema', '/sistema?aba=auditoria', '/conta',
      ...['cameras', 'cameras/nova', `cameras/${camera}`, 'zonas', 'ia', 'comportamento', 'risco', 'ambiente', 'home-assistant', 'alertas', 'telegram',
        'whatsapp', 'armazenamento', 'local', 'usuarios'].map((name) => `/configuracoes/${name}`),
    ]
    storageState = await context.storageState()
  } finally {
    await browser.close()
  }
})

/** Abre a página e espera os dados chegarem. */
async function visit(page, route) {
  await page.goto(URL_BASE + route)
  const title = page.locator('main h1').first()
  await title.waitFor().catch(async () => {
    await shot(page, 'todas-nao-abriu')
    throw new Error(`${route} não abriu. Na tela: ${(await page.locator('body').innerText()).slice(0, 300)}`)
  })
  await page.waitForFunction(() => ![...document.querySelectorAll('[role=status]')].some((item) => /^Carregando/.test(item.textContent.trim())))
  await page.waitForTimeout(250)
}

/** O que a verificação automática reprova, uma linha por defeito. */
async function examine(page, where) {
  if (!(await page.evaluate(() => 'axe' in window))) await page.evaluate(AXE)
  const { violations } = await page.evaluate((values) => window.axe.run(document, { runOnly: { type: 'tag', values }, resultTypes: ['violations'] }), RULES)
  return violations.flatMap(({ id, help, nodes }) => nodes.map((node) => `${where}: ${id} (${help}) ${node.target.join(' ')} ${node.any[0]?.message ?? node.all[0]?.message ?? ''}`))
}

test('nenhuma página do painel ficou fora deste teste', () => {
  const visited = routes.map((route) => route.replace(/\?.*/, '').replace(/[0-9a-f]{8}-[0-9a-f-]{27}/, ':id'))
  const missing = PATHS.filter((name) => !visited.some((route) => `${route}/`.includes(`/${name}/`)))
  assert.deepEqual(missing, [])
})

describe('aparência e acessibilidade', { concurrency: 3 }, () => {
  for (const size of ['computador', 'tablet', 'celular'])
    for (const theme of ['dark', 'light'])
      test(`todas as páginas: ${size}, tema ${theme === 'dark' ? 'escuro' : 'claro'}`, async () => {
        const { browser, context, page, problems } = await openBrowser(size, { storageState })
        const found = []
        try {
          await context.addInitScript((value) => localStorage.setItem('smartguard-tema', value), theme)
          for (const route of routes) {
            await visit(page, route)
            const name = route.replace(/[0-9a-f]{8}-[0-9a-f-]{27}/, 'id').replace(/[^a-z]+/g, '-').replace(/^-|-$/g, '') || 'painel'
            await shot(page, `todas-${name}-${size}-${theme}`)
            await assertFits(page, route).catch((error) => found.push(error.message))
            found.push(...(await examine(page, route)))
          }
          assert.deepEqual([...found, ...problems], [])
        } finally {
          await browser.close()
        }
      })
})

describe('um arquivo do painel que não chega', { concurrency: 2 }, () => {
  const open = async (run) => {
    const { browser, context, page } = await openBrowser('computador', { storageState })
    try {
      await visit(page, '/')
      await run(page, context)
    } finally {
      await browser.close()
    }
  }
  const go = (page, name) => page.getByRole('navigation', { name: 'Principal' }).getByRole('link', { name }).first().click()

  test('com a rede fora, a página espera e abre sozinha quando ela volta', () =>
    open(async (page, context) => {
      await context.setOffline(true)
      await go(page, 'Gravações')
      await page.waitForTimeout(3_000)
      assert.equal(await page.getByText('Esta página encontrou um erro').count(), 0)
      await context.setOffline(false)
      await page.getByRole('heading', { name: 'Gravações', level: 1 }).waitFor({ timeout: 15_000 })
    }))

  test('se ele não existe mais, o painel recarrega uma vez só e explica', () =>
    open(async (page, context) => {
      let asked = 0
      await context.route('**/assets/ReplayPage-*.js', (route) => (asked++, route.fulfill({ status: 404, body: '' })))
      await go(page, 'Gravações')
      await page.getByText('Um arquivo do painel não chegou').waitFor({ timeout: 15_000 })
      await page.waitForTimeout(1_500)
      assert.equal(asked, 2)
      await context.unroute('**/assets/ReplayPage-*.js')
      await page.getByRole('button', { name: 'Recarregar' }).click()
      await page.getByRole('heading', { name: 'Gravações', level: 1 }).waitFor({ timeout: 15_000 })
    }))
})

/**
 * Clica e diz o que mudou logo em seguida: a página, o endereço, um pedido ao servidor, uma janela, a tela cheia, ou o
 * navegador apontando o campo que falta preencher. Nada é defeito.
 */
async function press(page, button) {
  const asked = []
  const note = (request) => request.url().includes('/api/') && asked.push(request.url())
  const opened = []
  const open = () => opened.push('janela')
  page.on('request', note)
  page.on('popup', open)
  page.on('download', open)
  await page.evaluate(() => {
    window.sgClick = null
    const where = location.href
    addEventListener('click', () => {
      let changes = 0
      const watcher = new MutationObserver((all) => (changes += all.length))
      watcher.observe(document, { subtree: true, childList: true, attributes: true, characterData: true })
      // O React aplica o que o clique pediu antes de devolver a vez. O que vier depois pode ser só um dado ao vivo.
      setTimeout(() => {
        changes += watcher.takeRecords().length
        watcher.disconnect()
        window.sgClick = { changed: changes > 0 || location.href !== where || document.activeElement.matches('form :invalid') }
      }, 0)
    }, { capture: true, once: true })
  })
  try {
    await button.click({ timeout: 5_000 })
    for (let i = 0; i < 20; i++) {
      const state = await page.evaluate(() => ({ ...window.sgClick, full: Boolean(document.fullscreenElement) })).catch(() => ({ changed: true }))
      if (state.changed || state.full || asked.length || opened.length) return true
      await page.waitForTimeout(75)
    }
    return false
  } finally {
    page.off('request', note)
    page.off('popup', open)
    page.off('download', open)
  }
}

/** A única escolha feita em um grupo, como a aba aberta. Tocar nela de novo não muda nada, e está certo. */
const isChosen = (button) =>
  button.evaluate((item) => {
    const chosen = '[aria-selected=true], [aria-pressed=true]'
    return item.matches(chosen) && item.closest('[role=group], [role=tablist]')?.querySelectorAll(chosen).length === 1
  })

const nameOf = (button) => button.evaluate((item) => (item.getAttribute('aria-label') || item.textContent || item.outerHTML).trim().replace(/\s+/g, ' ').slice(0, 80))

test('todo botão faz alguma coisa, e toda ligação leva a uma página que existe', async () => {
  const { browser, context } = await openBrowser('computador', { storageState })
  const [found, problems, links, dialogs] = [[], [], new Set(), new Set()]
  let pressed = 0
  const queue = [...routes]
  const known = PATHS.map((name) => new RegExp(`(^|/)${name.replace(':id', '[0-9a-f-]{36}')}$`))
  try {
    await context.route('**/api/**', (route) =>
      route.request().method() === 'GET'
        ? route.continue()
        : route.fulfill({ status: 503, json: { error: { code: 'unavailable', message: 'Recusado por este teste.' } } }))
    await Promise.all(Array.from({ length: WORKERS }, async () => {
      const page = await context.newPage()
      page.on('dialog', (dialog) => dialog.accept())
      page.on('pageerror', (error) => problems.push(`${page.url()}: ${error.message}`))
      for (let route = queue.shift(); route; route = queue.shift()) {
        await visit(page, route)
        for (const href of await page.locator('a[href]').evaluateAll((all) => all.map((link) => link.getAttribute('href')))) links.add(href)
        // O menu é igual em todas as páginas: basta clicar nele uma vez.
        const buttons = page.locator(route === '/' ? 'button:visible:enabled' : 'main button:visible:enabled')
        const total = await buttons.count()
        for (let i = 0; i < total; i++) {
          if (i) await visit(page, route)
          const button = buttons.nth(i)
          if (!(await button.count())) continue
          const name = await nameOf(button)
          pressed++
          if (!(await press(page, button).catch((error) => (problems.push(`${route}, "${name}": ${error.message.split('\n')[0]}`), true)))) {
            if (!(await isChosen(button))) found.push(`${route}: "${name}" não fez nada`)
            continue
          }
          // Uma janela aberta tem os próprios botões. Cada uma é percorrida uma vez.
          const dialog = page.locator('dialog[open]').last()
          if (!(await dialog.count())) continue
          const title = await dialog.locator('h2').first().textContent().catch(() => name)
          if (dialogs.has(title)) continue
          dialogs.add(title)
          await page.waitForTimeout(300)
          found.push(...(await examine(page, `${route}, janela "${title}"`)))
          const inside = await dialog.locator('button:visible:enabled').count()
          for (let j = 0; j < inside; j++) {
            if (j) {
              await visit(page, route)
              await buttons.nth(i).click()
              await dialog.waitFor()
              await page.waitForTimeout(200)
            }
            const option = dialog.locator('button:visible:enabled').nth(j)
            if (!(await option.count())) continue
            const label = await nameOf(option)
            pressed++
            if (!(await press(page, option).catch((error) => (problems.push(`${route}, "${title}", "${label}": ${error.message.split('\n')[0]}`), true))))
              if (!(await isChosen(option))) found.push(`${route}, janela "${title}": "${label}" não fez nada`)
          }
        }
      }
      await page.close()
    }))
    console.log(`# ${pressed} botões clicados, ${dialogs.size} janelas abertas e ${links.size} ligações conferidas`)
    for (const href of links) {
      const url = new URL(href, URL_BASE)
      const name = url.pathname.slice(1)
      if (url.origin !== URL_BASE || name === '' || url.hash || name.startsWith('api/')) continue
      if (!known.some((pattern) => pattern.test(name))) found.push(`a ligação ${href} não leva a lugar nenhum`)
    }
    assert.deepEqual([...found, ...problems], [])
  } finally {
    await browser.close()
  }
})
