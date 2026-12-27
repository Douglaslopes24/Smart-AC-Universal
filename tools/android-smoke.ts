/**
 * Instala o APK num emulador ou celular ligado por adb, abre e exercita a casca nativa de verdade.
 * node tools/android-smoke.ts caminho/app-debug.apk [caminho/lancamento.apk]
 * O segundo é o APK que as pessoas baixam: não aceita depuração, então o teste olha a tela e toca nela.
 * Os dois têm assinaturas diferentes; o teste desinstala o aplicativo (e apaga os dados dele) para trocar um pelo outro.
 */
import { execFileSync } from 'node:child_process'
import { mkdirSync, writeFileSync } from 'node:fs'
import { createSocket } from 'node:dgram'

const PKG = 'br.smartac.universal', out = new URL('../smoke/', import.meta.url).pathname
mkdirSync(out, { recursive: true })
const adb = (...a: string[]) => execFileSync('adb', a, { maxBuffer: 1 << 26, timeout: 120000 }), sh = (...a: string[]) => adb('shell', ...a).toString().trim(), sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))
const until = async <T>(what: string, f: () => T | Promise<T>, ms = 30000): Promise<NonNullable<T>> => { for (const end = Date.now() + ms; Date.now() < end; await sleep(500)) { const v = await Promise.resolve().then(f).catch(() => null); if (v) return v as NonNullable<T> } throw new Error(`Tempo esgotado: ${what}`) }
const log = () => adb('logcat', '-d', '-s', 'SmartAC:*', 'AndroidRuntime:E', 'chromium:*').toString()
/** O aplicativo caiu? Só ele: o uiautomator, que o teste usa para olhar a tela, às vezes cai sozinho ao sair. */
const crashed = () => new RegExp(`AndroidRuntime: Process: ${PKG.replace(/\./g, '\\.')}\\b`).test(log())
let checks = 0
const ok = (name: string, v: unknown, detail?: unknown) => { if (!v) throw new Error(`Falhou: ${name} ${detail === undefined ? '' : JSON.stringify(detail)}`); checks++; console.log(`ok  ${name}`) }

async function attach() {
  const pid = await until('processo do aplicativo', () => sh('pidof', PKG))
  adb('forward', 'tcp:9333', `localabstract:webview_devtools_remote_${pid}`)
  const page = await until('página', async () => ((await (await fetch('http://127.0.0.1:9333/json')).json()) as any[]).find((p) => p.url.startsWith('http://localhost')))
  const ws = new WebSocket(page.webSocketDebuggerUrl); await new Promise((r, f) => { ws.onopen = r; ws.onerror = f })
  let n = 0; const wait = new Map<number, (v: any) => void>()
  ws.onmessage = (e) => { const m = JSON.parse(String(e.data)); wait.get(m.id)?.(m) }
  const run = async (expression: string): Promise<any> => { const id = ++n, m: any = await new Promise((r, f) => { const limit = setTimeout(() => f(new Error(`A página não respondeu: ${expression.slice(0, 80)}`)), 60000); wait.set(id, (v) => { clearTimeout(limit); r(v) }); ws.send(JSON.stringify({ id, method: 'Runtime.evaluate', params: { expression, awaitPromise: true, returnByValue: true, userGesture: true } })) }); if (m.result?.exceptionDetails) throw new Error(m.result.exceptionDetails.exception?.description ?? m.result.exceptionDetails.text); return m.result?.result?.value }
  await until('interface', () => run(`!!document.querySelector('.tabs')`), 60000).catch(async (e) => { console.log('Navegador:', await run('navigator.userAgent'), '\nPágina:', await run('document.body.innerText')); throw e })
  await run(`window.t_call = (m, a = {}) => new Promise((ok) => { const id = 900000 + Math.floor(Math.random() * 1e5), old = window.__smartac; window.__smartac = (i, good, j) => { if (i === id) { window.__smartac = old; ok({ ok: good, v: JSON.parse(j) }) } else old(i, good, j) }; SmartACNative.call(id, m, JSON.stringify(a)) }); 1`)
  return { run, call: (m: string, a: object = {}) => run(`t_call(${JSON.stringify(m)}, ${JSON.stringify(a)})`), close: () => ws.close() }
}
/** Cor de um ponto da tela, em #rrggbb. Coordenadas negativas contam a partir do fim. */
const pixel = (x: number, y: number) => {
  const b = adb('exec-out', 'screencap'), w = b.readUInt32LE(0), h = b.readUInt32LE(4), o = b.length - w * h * 4 + (((y + h) % h) * w + ((x + w) % w)) * 4
  return `#${b.subarray(o, o + 3).toString('hex')}`
}
/** Quanto da tela mudou entre duas capturas, de 0 a 1, sem contar a barra de cima. */
const changed = (a: Buffer, b: Buffer) => { let n = 0, d = 0; for (let i = Math.floor(a.length / 10); i < a.length; i += 97) { n++; if (Math.abs(a[i] - b[i]) > 8) d++ } return d / n }
const near = (a: string, b: string) => [1, 3, 5].every((i) => Math.abs(parseInt(a.slice(i, i + 2), 16) - parseInt(b.slice(i, i + 2), 16)) <= 6)
/** Redes que o Android tem agora, como "CELLULAR 10.0.2.15 principal, WIFI sem IPv4". */
const nets = () => {
  const t = sh('dumpsys', 'connectivity'), main = t.match(/Active default network: (\d+)/)?.[1], all = new Map<string, string>()
  for (const l of t.split('\n')) { const id = l.match(/NetworkAgentInfo.*?network\{(\d+)\}/)?.[1], type = l.match(/Transports: ([A-Z_|]+)/)?.[1]; if (id && type) all.set(id, `${type} ${l.match(/LinkAddresses: \[[^\]]*?(\d+(?:\.\d+){3})\/\d+/)?.[1] ?? 'sem IPv4'}${id === main ? ' principal' : ''}`) }
  return [...all.values()].join(', ') || 'nenhuma'
}
const shot = (name: string) => writeFileSync(`${out}${name}.png`, adb('exec-out', 'screencap', '-p'))

try {
  adb('install', '-r', process.argv[2]); adb('logcat', '-c'); sh('am', 'start', '-W', '-n', `${PKG}/.MainActivity`)
  let p = await attach()
  ok('abre no modo real, sem faixa de casa virtual', await p.run(`!document.querySelector('.simbar') && document.querySelectorAll('.tiles .tile').length === 12`))
  // No início o painel das marcas encosta no rodapé; em Ajustes, o fundo da página.
  for (const [page, foot] of [['inicio', '#121518'], ['ajustes', '#06080b'], ['inicio', '#121518']]) {
    await p.run(`location.hash = '${page}'`); await until(`barras na cor da página ${page}`, () => near(pixel(3, 3), '#1c4f43') && near(pixel(3, -3), foot)).catch((e) => { throw new Error(`${e.message}: ${pixel(3, 3)} e ${pixel(3, -3)}`) })
  }
  ok('barras do sistema seguem a cor da página', true)
  const theme = async (name: string) => { await p.run(`location.hash = 'ajustes'`); await until('ajustes', () => p.run(`!!document.querySelector('[role=radio]')`)); await p.run(`[...document.querySelectorAll('[role=radio]')].find((b) => b.textContent.includes('${name}')).click()`) }
  await theme('Automático')
  for (const [night, foot] of [['no', '#eef3f1'], ['yes', '#06080b'], ['no', '#eef3f1']]) { sh('cmd', 'uimode', 'night', night); await until(`tema do sistema com escuro ${night}`, async () => (await p.run(`document.documentElement.classList.contains('t-light')`)) === (night === 'no') && near(pixel(3, -3), foot)) }
  ok('tema automático acompanha o claro e o escuro do sistema', true); shot('0-claro')
  await theme('Escuro'); await p.run(`location.hash = 'inicio'`); await until('tema escuro', () => near(pixel(3, -3), '#121518'))
  shot('1-inicio')
  const info = await p.call('info'); ok('informa o aparelho', info.ok && info.v.label.includes('Android'), info); console.log(`    ${info.v.label}. ${info.v.vault}`)
  const ir = await p.call('ir.info'); ok('emulador sem infravermelho é informado como sem', ir.ok && ir.v.available === false, ir)
  const tx = await p.call('ir.transmit', { frequency: 38000, pulses: [9000, 4500, 560, 560] }); ok('não finge emitir', !tx.ok && tx.v.code === 'unsupported', tx)
  await p.call('secret.set', { name: 'teste', value: 'segredo çã' }); const s = await p.call('secret.get', { name: 'teste' }); ok('cofre guarda e devolve', s.v.value === 'segredo çã', s)
  ok('cofre não grava texto puro', !sh('run-as', PKG, 'cat', 'shared_prefs/vault.xml').includes('segredo')); await p.call('secret.remove', { name: 'teste' }); ok('cofre apaga', (await p.call('secret.get', { name: 'teste' })).v.value === null)
  const net = await p.call('net.info'); ok('lê a rede', net.ok && (net.v === null || /^\d+\.\d+\.\d+\.\d+$/.test(net.v.broadcast)), net)
  const bad = await p.call('http', { url: 'http://example.com/' }); ok('recusa http fora da rede da casa', !bad.ok, bad)
  // O emulador enxerga este computador em 10.0.2.2.
  const { createServer } = await import('node:http'); const web = createServer((q, r) => { let b = ''; q.on('data', (d) => (b += d)); q.on('end', () => { r.statusCode = q.headers['x-bridge-token'] === 'abc' ? 200 : 401; r.end(`${q.method} ${b}`) }) }); await new Promise<void>((r) => web.listen(8099, r))
  // A rede do emulador pode demorar a ter caminho depois de ligar.
  await until('rede', () => /1 (packets )?received/.test(sh('ping', '-c', '1', '-W', '2', '10.0.2.2')), 60000).catch(() => console.log(`Sem ping para 10.0.2.2:\n${sh('ip', 'route', 'show', 'table', 'all')}`))
  const h = await p.call('http', { method: 'POST', url: 'http://10.0.2.2:8099/x', headers: { 'X-Bridge-Token': 'abc' }, body: '{"é":1}' }); ok('http local com cabeçalho e corpo', h.ok && h.v.status === 200 && h.v.body === 'POST {"é":1}', h)
  const no = await p.call('http', { url: 'http://10.0.2.2:8099/x' }); ok('http devolve o 401', no.ok && no.v.status === 401, no)
  const udp = createSocket('udp4'); udp.on('message', (d, r) => udp.send(Buffer.concat([Buffer.from('eco:'), d]), r.port, r.address)); await new Promise<void>((r) => udp.bind(8098, r))
  const echo = (): Promise<string> => p.run(`(async () => { const { v: { id } } = await t_call('udp.open'), old = window.__smartacEvent; const got = new Promise((r) => { window.__smartacEvent = (n, j) => { const m = JSON.parse(j); if (n === 'udp' && m.id === id) r(atob(m.data)); return old(n, j) } }); const s = await t_call('udp.send', { id, data: btoa('oi'), host: '10.0.2.2', port: 8098 }); const v = s.ok ? await Promise.race([got, new Promise((r) => setTimeout(() => r('sem resposta'), 6000))]) : s.v.message; window.__smartacEvent = old; await t_call('udp.close', { id }); return v })()`)
  const first = await echo(); ok('UDP vai e volta', first === 'eco:oi', [first, nets()]); console.log(`    Redes: ${nets()}`)
  // O aparelho tem de responder em cada situação de rede, e não só com o Wi-Fi perfeito.
  const answers = async (when: string) => {
    for (let again = false; ; again = true) {
      const before = nets(), u = await echo(), w = await p.call('http', { url: 'http://10.0.2.2:8099/x', headers: { 'X-Bridge-Token': 'abc' } }), after = nets()
      if (u === 'eco:oi' && w.v?.status === 200) return before
      // A rede trocou bem no meio do pedido: vale repetir uma vez, como o aplicativo faz. Com a rede parada, não.
      if (before === after || again) throw new Error(`Falhou: ${when} ${JSON.stringify([before, after, u, w])}`)
    }
  }
  /** Liga ou desliga o Wi-Fi e espera a rede ficar como se quer. Emulador que não chega lá não reprova o aplicativo. */
  const wifi = async (on: boolean, want: RegExp, when: string) => {
    sh('svc', 'wifi', on ? 'enable' : 'disable'); const seen = new Set<string>(); let there = false
    for (const end = Date.now() + 45000; !there && Date.now() < end; await sleep(300)) { const n = nets(); if (on && n.includes('WIFI')) seen.add(await answers(`${when}, conectando`)); there = want.test(n) }
    if (there) { for (let i = 0; i < 3; i++) seen.add(await answers(when)); ok(`aparelho responde: ${when}`, true) } else console.log(`    Não testado, o emulador não chegou a este estado: ${when}`)
    console.log(`    Redes: ${[...seen, nets()].filter((n, i, l) => l.indexOf(n) === i).join(' > ')}`)
  }
  const portal = ['http_url', 'https_url', 'fallback_url', 'other_fallback_urls'].map((k) => `captive_portal_${k}`)
  await wifi(false, /^(?!.*WIFI).*principal/, 'sem Wi-Fi, pelos dados móveis')
  for (const k of portal) sh('settings', 'put', 'global', k, 'http://127.0.0.1:1/')
  await wifi(true, /CELLULAR \S+ principal.*WIFI \d|WIFI \d+\S+,.*principal/, 'Wi-Fi sem internet')
  for (const k of portal) sh('settings', 'delete', 'global', k)
  sh('svc', 'wifi', 'disable'); await until('Wi-Fi desligar', () => !nets().includes('WIFI')); await wifi(true, /WIFI \S+ principal/, 'Wi-Fi de volta')
  udp.close(); web.close()
  ok('página não carrega nada de fora', await p.run(`fetch('https://example.com').then(() => false, () => true)`))

  const a = await p.call('alarm.sync', { alarms: [{ id: 'aberta', at: Date.now() + 3000 }] }); ok('alarme exato liberado', a.v.exact === true, a)
  await until('alarme com a tela aberta', () => log().includes('Automação encerrada: aberta, na tela aberta')); ok('alarme chega à tela aberta', true)
  await p.run(`location.hash = 'simulador'`); await p.run(`localStorage.setItem('smartac:mode', 'sim'); location.hash = 'inicio'; location.reload()`); p.close(); await sleep(1500)
  p = await attach(); await until('casa virtual', () => p.run(`document.querySelectorAll('.strip').length === 4`)); await sleep(1500); ok('casa virtual roda no Android', true); shot('2-casa-virtual')
  const list = adb('exec-out', 'screencap'), t0 = Date.now(), opened = await p.run(`new Promise((r) => { const t = performance.now(); document.querySelector('.strip h3 a').click(); const f = () => document.querySelector('.control') ? requestAnimationFrame(() => requestAnimationFrame(() => r(Math.round(performance.now() - t)))) : setTimeout(f, 4); f() })`)
  await until('controle desenhado', () => changed(list, adb('exec-out', 'screencap')) > 0.2).catch((e) => { shot('3-controle'); throw e }); const seen = Date.now() - t0
  const fps = await p.run(`new Promise((r) => { let n = 0; const t = performance.now(), f = (now) => (++n, now - t > 2000 ? r(Math.round((n / (now - t)) * 1000)) : requestAnimationFrame(f)); requestAnimationFrame(f) })`)
  ok('controle abre e aparece na tela', true); console.log(`    pronto em ${opened} ms, visto em ${seen} ms, ${fps} quadros por segundo (emulador sem placa de vídeo)`); shot('3-controle')
  await p.run(`document.querySelector('.conf').click()`); await until('painel do estado', () => p.run(`!!document.querySelector('dialog[open]')`)); sh('input', 'keyevent', 'BACK'); await until('voltar fechar o painel', () => p.run(`!document.querySelector('dialog') && location.hash.startsWith('#ar-')`))
  sh('input', 'keyevent', 'BACK'); await until('voltar ao início', () => p.run(`location.hash === '#inicio' && !!document.querySelector('.strip')`)); ok('voltar fecha o painel e, na vez seguinte, sai da tela', true)
  await p.run(`localStorage.setItem('smartac:mode', 'real')`)
  await p.call('alarm.sync', { alarms: [{ id: 'fechada', at: Date.now() + 50000 }] }); p.close()
  sh('input', 'keyevent', 'HOME'); await sleep(1000); await until('sistema encerrar o aplicativo', () => { sh('am', 'kill', PKG); try { return !sh('pidof', PKG) } catch { return true } }, 40000); ok('aplicativo encerrado pelo sistema', true)
  await until('alarme com o aplicativo fechado', () => log().includes('Automação encerrada: fechada, sem tela'), 110000); ok('alarme roda com o aplicativo fechado', true)
  const text = log(); ok('sem falhas nem erros de script', !crashed() && !/Uncaught|Tempo esgotado/.test(text), text.match(/.*(FATAL EXCEPTION|Uncaught|Tempo esgotado).*/)?.[0])
  if (process.argv[3]) {
    const screen = () => { sh('uiautomator', 'dump', '/sdcard/tela.xml'); return sh('cat', '/sdcard/tela.xml') }
    adb('uninstall', PKG); adb('install', process.argv[3]); adb('logcat', '-c')
    const pack = sh('dumpsys', 'package', PKG); ok('APK de lançamento não aceita depuração', !/DEBUGGABLE/.test(pack)); console.log(`    ${pack.match(/versionCode=\d+/)?.[0]} ${pack.match(/versionName=\S+/)?.[0]}`)
    sh('am', 'start', '-W', '-n', `${PKG}/.MainActivity`); await until('tela inicial do lançamento', () => screen().includes('Qual é a marca do seu ar?'), 90000); shot('4-lancamento'); ok('APK de lançamento abre na escolha da marca', true)
    const [, l, t, r, b] = screen().match(/"LG"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"/)!.map(Number); sh('input', 'tap', String((l + r) >> 1), String((t + b) >> 1))
    await until('teste da marca', () => screen().includes('Falta quem emita o sinal')); shot('5-marca'); ok('tocar na marca abre o teste e diz que falta emissor', true); ok('lançamento sem falhas', !crashed())
  }
  console.log(`\n${checks} verificações passaram`)
  process.exit(0)
} catch (e: any) { console.error(e.message); console.log(log().split('\n').slice(-60).join('\n')); try { shot('falha') } catch { /* sem tela */ } process.exitCode = 1 } finally { writeFileSync(`${out}logcat.txt`, adb('logcat', '-d')) }
process.exit()
