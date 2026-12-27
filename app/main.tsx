import './styles.css'
import { signal } from '@preact/signals'
import { render } from 'preact'
import { useEffect, useLayoutEffect } from 'preact/hooks'
import { hasAndroid, native, on } from '../core/platform/android.ts'
import { APK_OUT, app, boot, booting, dailyUpdateCheck, rev, settings } from './app.ts'
import { AddMenu, BrandFlow, DiscoverScreen, HomeAssistantScreen, LearnFlow, ModelFlow } from './screens/add.tsx'
import { Control } from './screens/control.tsx'
import { Emitters } from './screens/emitters.tsx'
import { Home } from './screens/home.tsx'
import { Install } from './screens/install.tsx'
import { AutomationsScreen, HistoryScreen } from './screens/plans.tsx'
import { About, BackupScreen, CatalogScreen, Customize, SettingsScreen } from './screens/settings.tsx'
import { Simulator } from './screens/simulator.tsx'
import { Icon } from './ui/icons.tsx'
import { Toasts } from './ui/kit.tsx'

const route = signal(location.hash.slice(1) || 'inicio')
addEventListener('hashchange', () => { route.value = location.hash.slice(1) || 'inicio'; scrollTo(0, 0) })
const TABS = [['inicio', 'Início', 'home'], ['automacoes', 'Automações', 'clock'], ['historico', 'Histórico', 'history'], ['ajustes', 'Ajustes', 'gear']] as const
const SCREENS: Record<string, () => any> = {
  inicio: () => <Home />, adicionar: () => <AddMenu />, buscar: () => <DiscoverScreen />, modelo: () => <ModelFlow />, aprender: () => <LearnFlow />, 'home-assistant': () => <HomeAssistantScreen />,
  automacoes: () => <AutomationsScreen />, historico: () => <HistoryScreen />, ajustes: () => <SettingsScreen />, emissores: () => <Emitters />, base: () => <CatalogScreen />, copia: () => <BackupScreen />, sobre: () => <About />, instalar: () => <Install />, simulador: () => <Simulator />,
}
const TAB_OF: Record<string, string> = { automacoes: 'automacoes', historico: 'historico', ajustes: 'ajustes', emissores: 'ajustes', base: 'ajustes', copia: 'ajustes', sobre: 'ajustes', simulador: 'ajustes', instalar: 'ajustes', 'home-assistant': 'ajustes' }
function screen(r: string) {
  if (r.startsWith('ar-')) return <Control id={r.slice(3)} />
  if (r.startsWith('ajustar-')) return <Customize id={r.slice(8)} />
  if (r.startsWith('marca-')) return <BrandFlow key={r} id={r.slice(6)} />
  if (r.startsWith('modelos-')) return <ModelFlow key={r} id={r.slice(8)} />
  return (SCREENS[r] ?? SCREENS.inicio)()
}
/** Telas com a barra de ações embaixo, no lugar das abas do celular. */
const docked = (r: string) => r.startsWith('ar-') || r.startsWith('marca-')
const daylight = matchMedia('(prefers-color-scheme: light)'), outside = signal(0)
daylight.addEventListener('change', () => outside.value++)
/** Quem abriga a página pode dizer o tema do sistema em data-theme: o visualizador do Claude marca sozinho; no Android, a ponte avisa. */
new MutationObserver(() => outside.value++).observe(document.documentElement, { attributeFilter: ['data-theme'] })
function followNight() {
  const night = (v: { on: boolean }) => { document.documentElement.dataset.theme = v.on ? 'dark' : 'light' }
  on('night', night); void native('ui.night').then(night).catch(() => {})
}
/** No Android, as barras do sistema continuam as cores da página: o brilho em cima e, embaixo, o que estiver encostado no rodapé. */
let painted = ''
function paintBars(r: string, light: boolean) {
  const box = document.querySelector('.control'), css = getComputedStyle(box ?? document.documentElement), photo = box?.classList.contains('bg-photo'), top = photo ? '#0a0f0e' : css.getPropertyValue('--g').trim(), bottom = css.getPropertyValue(docked(r) || document.elementFromPoint(1, innerHeight - 2)?.closest('.panel') ? '--card' : '--bg').trim()
  document.querySelector('meta[name=theme-color]')?.setAttribute('content', top)
  const bars = { top, bottom, light: light && !photo }, key = JSON.stringify(bars)
  if (hasAndroid() && key !== painted) { painted = key; void native('ui.bars', bars).catch(() => {}) }
}
function Shell() {
  const r = route.value, t = settings.value.theme; void outside.value; void rev.value
  const light = t === 'light' || (t === 'system' && (document.documentElement.dataset.theme ?? (daylight.matches ? 'light' : 'dark')) === 'light')
  useLayoutEffect(() => { document.documentElement.classList.toggle('t-light', light) }, [light])
  const mode = r.startsWith('ar-') && !booting.value ? JSON.stringify([app.devices.live(r.slice(3))?.state.power, app.devices.live(r.slice(3))?.state.mode]) : ''
  useEffect(() => {
    let frame = 0; const paint = () => paintBars(r, light), scroll = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(paint) }
    paint(); addEventListener('scroll', scroll, { passive: true })
    return () => { cancelAnimationFrame(frame); removeEventListener('scroll', scroll) }
  }, [r, light, mode, booting.value, rev.value])
  if (booting.value) return <p class="boot">{booting.value === 'Abrindo' ? 'Abrindo o Smart AC Universal' : booting.value}{booting.value !== 'Abrindo' && <button class="btn" onClick={() => location.reload()}>Tentar de novo</button>}</p>
  return <>
    <nav class={`tabs ${docked(r) ? 'away' : ''}`} aria-label="Principal">{TABS.map(([id, text, icon]) => <a href={`#${id}`} aria-current={(TAB_OF[r] ?? 'inicio') === id ? 'page' : undefined}><Icon n={icon} /><span>{text}</span></a>)}</nav>
    <div class="view">{app.mode === 'sim' && <p class="simbar"><a href="#simulador">Casa virtual: aparelhos simulados</a>{!hasAndroid() && <a href="#instalar"><Icon n="download" size={18} />{APK_OUT ? 'Baixar o app' : 'App Android'}</a>}</p>}<div key={r}>{screen(r)}</div></div>
    <Toasts />
  </>
}
const root = document.getElementById('app')!
/** O Android abre esta mesma página, sem tela, para executar uma automação no horário. */
const headless = location.hash.match(/^#executar-(\w+)$/)
if (headless) {
  // "reagendar" não é uma automação: abrir o núcleo já recalcula e reagenda todos os alarmes.
  void boot('real').then((a) => (headless[1] === 'reagendar' ? null : a.automations.fire(headless[1]))).catch(() => {}).finally(() => { if (hasAndroid()) void native('alarm.done') })
} else {
  root.textContent = ''
  if (hasAndroid()) followNight()
  render(<Shell />, root)
  const start = (s: any) => { if (s?.route && !location.hash) location.hash = s.route; void boot().then(dailyUpdateCheck).catch(() => {}) }
  window.claude?.hot?.snapshot?.(() => ({ route: route.value }))
  if (window.claude?.hot?.ready) window.claude.hot.ready(start); else start(null)
  document.addEventListener('visibilitychange', () => { if (!app || booting.value) return; if (document.hidden) app.devices.stopWatching(); else app.devices.startWatching() })
}
