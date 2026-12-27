import '@fontsource-variable/red-hat-display'
import '@fontsource-variable/red-hat-text'
import './styles.css'
import { signal } from '@preact/signals'
import { render } from 'preact'
import { useEffect } from 'preact/hooks'
import { hasAndroid, native } from '../core/platform/android.ts'
import { app, boot, booting, settings } from './app.ts'
import { AddMenu, DiscoverScreen, HomeAssistantScreen, LearnFlow, ModelFlow, TryFlow } from './screens/add.tsx'
import { Control } from './screens/control.tsx'
import { Emitters } from './screens/emitters.tsx'
import { Home } from './screens/home.tsx'
import { AutomationsScreen, HistoryScreen } from './screens/plans.tsx'
import { About, BackupScreen, CatalogScreen, Customize, SettingsScreen } from './screens/settings.tsx'
import { Simulator } from './screens/simulator.tsx'
import { Icon } from './ui/icons.tsx'
import { Toasts } from './ui/kit.tsx'

const route = signal(location.hash.slice(1) || 'inicio')
addEventListener('hashchange', () => { route.value = location.hash.slice(1) || 'inicio'; scrollTo(0, 0) })
const TABS = [['inicio', 'Início', 'home'], ['automacoes', 'Automações', 'clock'], ['historico', 'Histórico', 'history'], ['ajustes', 'Ajustes', 'gear']] as const
const SCREENS: Record<string, () => any> = {
  inicio: () => <Home />, adicionar: () => <AddMenu />, buscar: () => <DiscoverScreen />, modelo: () => <ModelFlow />, testar: () => <TryFlow />, aprender: () => <LearnFlow />, 'home-assistant': () => <HomeAssistantScreen />,
  automacoes: () => <AutomationsScreen />, historico: () => <HistoryScreen />, ajustes: () => <SettingsScreen />, emissores: () => <Emitters />, base: () => <CatalogScreen />, copia: () => <BackupScreen />, sobre: () => <About />, simulador: () => <Simulator />,
}
const TAB_OF: Record<string, string> = { automacoes: 'automacoes', historico: 'historico', ajustes: 'ajustes', emissores: 'ajustes', base: 'ajustes', copia: 'ajustes', sobre: 'ajustes', simulador: 'ajustes', 'home-assistant': 'ajustes' }
function screen(r: string) {
  if (r.startsWith('ar-')) return <Control id={r.slice(3)} />
  if (r.startsWith('ajustar-')) return <Customize id={r.slice(8)} />
  return (SCREENS[r] ?? SCREENS.inicio)()
}
function Shell() {
  const r = route.value, t = settings.value.theme
  useEffect(() => { document.documentElement.classList.toggle('t-dark', t === 'dark'); document.documentElement.classList.toggle('t-light', t === 'light') }, [t])
  if (booting.value) return <p class="boot">{booting.value === 'Abrindo' ? 'Abrindo o Smart AC Universal' : booting.value}{booting.value !== 'Abrindo' && <button class="btn" onClick={() => location.reload()}>Tentar de novo</button>}</p>
  return <>
    <nav class="tabs" aria-label="Principal">{TABS.map(([id, text, icon]) => <a href={`#${id}`} aria-current={(TAB_OF[r] ?? 'inicio') === id ? 'page' : undefined}><Icon n={icon} /><span>{text}</span></a>)}</nav>
    <div class="view">{app.mode === 'sim' && <a class="simbar" href="#simulador">Casa virtual: nada aqui aciona aparelhos de verdade</a>}<div key={r}>{screen(r)}</div></div>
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
  render(<Shell />, root)
  const start = (s: any) => { if (s?.route && !location.hash) location.hash = s.route; void boot().catch(() => {}) }
  window.claude?.hot?.snapshot?.(() => ({ route: route.value }))
  if (window.claude?.hot?.ready) window.claude.hot.ready(start); else start(null)
  document.addEventListener('visibilitychange', () => { if (!app || booting.value) return; if (document.hidden) app.devices.stopWatching(); else app.devices.startWatching() })
}
