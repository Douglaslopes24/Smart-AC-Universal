/** Apaga câmeras, equipamentos e ambientes da instalação DE TESTE antes de uma rodada. */
const { openBrowser, login, call } = require('./base.cjs')

async function main() {
  const { browser, page } = await openBrowser()
  await login(page)
  for (const kind of ['devices', 'cameras', 'environments'])
    for (const item of await call(page, 'GET', `/${kind}`)) await call(page, 'DELETE', `/${kind}/${item.id}`)
  await browser.close()
}
main()
