/** Apaga câmeras, equipamentos, ambientes, vídeos e contas de visita da instalação DE TESTE antes de uma rodada. */
const { openBrowser, login, call, request, OWNER } = require('./base.cjs')

async function main() {
  const { browser, page } = await openBrowser()
  try {
    await login(page)
    for (const lock of await call(page, 'GET', '/recordings/locks')) await call(page, 'DELETE', `/recordings/locks/${lock.id}`)
    for (const clip of (await call(page, 'GET', '/clips?limit=100')).items) {
      if (clip.protected) await call(page, 'PATCH', `/clips/${clip.id}`, { protected: false })
      await call(page, 'DELETE', `/clips/${clip.id}`)
    }
    for (const kind of ['devices', 'cameras', 'environments'])
      for (const item of await call(page, 'GET', `/${kind}`)) await call(page, 'DELETE', `/${kind}/${item.id}`)
    for (const { id } of await call(page, 'GET', '/notifications/recipients')) await call(page, 'DELETE', `/notifications/recipients/${id}`)
    for (const name of ['telegram', 'whatsapp']) await request(page, 'DELETE', `/integrations/${name}`)
    for (const user of await call(page, 'GET', '/users'))
      if (user.username !== OWNER.username) await call(page, 'DELETE', `/users/${user.id}`)
  } finally {
    await browser.close()
  }
}
main()
