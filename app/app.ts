import { signal } from '@preact/signals'
import { Automations } from '../core/automation/automation.ts'
import { Catalog } from '../core/catalog/catalog.ts'
import type { RemoteLayout } from '../core/catalog/layout.ts'
import { DeviceManager } from '../core/devices/manager.ts'
import type { Device } from '../core/devices/types.ts'
import type { HaStatus } from '../core/homeassistant/client.ts'
import { haCaps } from '../core/homeassistant/climate.ts'
import { IrEngine } from '../core/ir/engine.ts'
import { dropAlarms, androidPlatform, hasAndroid, native } from '../core/platform/android.ts'
import type { Platform } from '../core/platform/types.ts'
import { webPlatform } from '../core/platform/web.ts'
import { WebVault } from '../core/security/vault.ts'
import { SIM_BRIDGE_PASSWORD, SIM_HA_TOKEN, SIM_HA_URL, SIM_MODELS, VirtualHouse } from '../core/sim/house.ts'
import type { AcState } from '../core/state/types.ts'
import { openStore, type Store } from '../core/storage/store.ts'
import { isNewer } from '../core/util/version.ts'
import { DAIKIN_CAPS } from '../core/wifi/daikin.ts'

export type Theme = 'system' | 'light' | 'dark'
/** `look` marca qual visual a pessoa já recebeu; ver restyle(). */
export interface Settings { theme: Theme; haUrl: string; catalogUrl: string; vibrate: boolean; follow: Record<string, string>; updates: boolean; look: number }
const LOOK = 2
const DEFAULTS: Settings = { theme: 'dark', updates: true, look: LOOK, haUrl: '', catalogUrl: 'https://raw.githubusercontent.com/Douglaslopes24/Smart-AC-Universal/main/data/updates/manifest.json', vibrate: true, follow: {} }

export interface App { mode: 'sim' | 'real'; store: Store; platform: Platform; catalog: Catalog; ir: IrEngine; devices: DeviceManager; automations: Automations; house: VirtualHouse | null; layouts: Map<string, RemoteLayout> }

/** Sinais que a interface acompanha. */
export const rev = signal(0)
export const houseRev = signal(0)
export const autoRev = signal(0)
export const historyRev = signal(0)
export const settings = signal<Settings>(DEFAULTS)
export const haStatus = signal<HaStatus>('offline')
export const toasts = signal<{ id: number; text: string; tone: 'info' | 'error'; action?: { label: string; run: () => void } }[]>([])
export let app: App

let toastId = 0
export function toast(text: string, tone: 'info' | 'error' = 'info', action?: { label: string; run: () => void }) {
  const id = ++toastId
  toasts.value = [...toasts.value.slice(-2), { id, text, tone, action }]
  setTimeout(() => { toasts.value = toasts.value.filter((t) => t.id !== id) }, tone === 'error' ? 7000 : 4500)
}
/** Executa e mostra o erro, em vez de deixá-lo sumir. */
export const attempt = async (f: () => unknown) => { try { await f() } catch (e: any) { toast(e?.message ?? String(e), 'error') } }

const LS = 'smartac:mode'
export const canBeReal = () => hasAndroid()
export function savedMode(): 'sim' | 'real' { try { const v = localStorage.getItem(LS); if (v === 'sim' || v === 'real') return v } catch { /* sem armazenamento */ } return hasAndroid() ? 'real' : 'sim' }
export function switchMode(m: 'sim' | 'real') { try { localStorage.setItem(LS, m) } catch { /* vale só nesta visita */ } location.hash = 'inicio'; void boot(m) }

const codes = import.meta.glob('../data/codes/*.json', { import: 'default' })
export const booting = signal<string | null>('Abrindo')

export async function boot(mode: 'sim' | 'real' = savedMode()): Promise<App> {
  booting.value = 'Abrindo'
  if (app) { app.devices.stopWatching(); app.devices.disconnectHomeAssistant(); app.automations.stop(); app.house?.stop() }
  try {
    const store = await openStore(mode === 'sim' ? 'smartac-sim' : 'smartac')
    const saved = await store.get<Partial<Settings>>('settings', 'app')
    settings.value = { ...DEFAULTS, ...saved, ...(saved ? { look: saved.look ?? 1 } : {}) }
    const [ir, base, drawings] = await Promise.all([IrEngine.load(), import('../data/catalog.json'), import('../data/layouts.json')])
    const catalog = new Catalog(base.default as any, store, async (id) => { const f = codes[`../data/codes/${id}.json`]; if (!f) throw new Error(`Códigos ${id} não encontrados`); return (await f()) as any })
    await catalog.load()
    let house: VirtualHouse | null = null, platform: Platform
    dropAlarms()
    if (mode === 'sim') { house = await VirtualHouse.create(ir, catalog, new WebVault(store)); platform = house.platform } else platform = hasAndroid() ? await androidPlatform() : webPlatform(store)
    const devices = new DeviceManager({ store, platform, catalog, ir })
    const automations = new Automations(store, async (id, action) => {
      const d = devices.devices.get(id)
      if (!d) return 'O aparelho foi removido'
      const r = await devices.commandNow(id, action, 'automation')
      if (r.error && r.lastCommand === null) return `Falhou: ${r.error}`
      return r.confidence === 'confirmed' ? 'Executada e confirmada' : r.error ? `Atenção: ${r.error}` : 'Enviada, sem confirmação'
    }, platform.alarms)
    app = { mode, store, platform, catalog, ir, devices, automations, house, layouts: new Map([...(drawings.default as any[]), ...(catalog.layouts as any[])].map((l) => [l.id, l])) }
    let queued = false
    const bump = () => { if (!queued) { queued = true; queueMicrotask(() => { queued = false; rev.value++ }) } }
    devices.onFailure = (d, command, error) => toast(`${d.name} não recebeu "${command}". ${error}`, 'error', { label: 'Abrir', run: () => { location.hash = `ar-${d.id}` } })
    devices.onChange(bump); devices.history.onChange(() => historyRev.value++); automations.onChange(() => autoRev.value++)
    if (house) {
      house.restore(await store.get('settings', 'house'))
      let t: any
      house.onChange(() => { houseRev.value++; clearTimeout(t); t = setTimeout(() => void store.put('settings', 'house', house!.snapshot()), 600) })
    }
    await devices.load()
    await restyle()
    if (mode === 'sim' && !(await store.get('settings', 'seeded'))) await seed()
    await findPhoneIr()
    await automations.load()
    house?.start()
    if (settings.value.haUrl && (await platform.secrets.get('ha:token'))) void connectHa(settings.value.haUrl)
    devices.startWatching()
    rev.value++; autoRev.value++; houseRev.value++; historyRev.value++
    booting.value = null
    return app
  } catch (e: any) { booting.value = `Erro: ${e.message}`; throw e }
}

/** Quem já usava o visual antigo passa uma vez para o novo: tema escuro e controle moderno. Depois disso, vale a escolha da pessoa. */
async function restyle() {
  if (settings.value.look >= LOOK) return
  for (const d of app.devices.list()) await app.devices.updateDevice(d.id, { look: { ...d.look, skin: 'modern' } })
  await saveSettings({ theme: 'dark', look: LOOK })
}

// ---------- Aplicativo Android: baixar e atualizar
export const VERSION: string = __VERSION__
const REPO = 'Douglaslopes24/Smart-AC-Universal'
/** Sempre o APK da versão mais nova. */
export const APK_URL = `https://github.com/${REPO}/releases/latest/download/smart-ac-universal.apk`
export const REPO_URL = `https://github.com/${REPO}`
/** Uma cópia web pode sair antes do APK (VITE_SEM_APK=1). Nela o link de baixar daria erro, então ele não aparece. */
export const APK_OUT = import.meta.env.VITE_SEM_APK !== '1'
export const newVersion = signal<string | null>(null)
/** Pergunta ao GitHub qual é a versão publicada. Devolve a nova, ou null se esta já é a mais nova. */
export async function checkUpdate(): Promise<string | null> {
  const tag = String(JSON.parse(await getText(`https://api.github.com/repos/${REPO}/releases/latest`)).tag_name ?? '')
  await app.store.put('settings', 'updateCheck', Date.now())
  return (newVersion.value = isNewer(tag, VERSION) ? tag.replace(/^v/, '') : null)
}
/** No Android, no máximo uma vez por dia e só se a pessoa deixar. Falha em silêncio: é só um aviso. */
export async function dailyUpdateCheck() {
  if (app.platform.kind !== 'android' || !settings.value.updates || Date.now() - ((await app.store.get<number>('settings', 'updateCheck')) ?? 0) < 86_400_000) return
  await checkUpdate().catch(() => {})
}

/** Tem infravermelho no próprio celular? null enquanto não se sabe. */
export const phoneIr = signal<boolean | null>(null)
/** Se o celular emite, ele já entra na lista de emissores. Só uma vez: quem remover não o vê voltar. */
export async function findPhoneIr() {
  phoneIr.value = (await app.platform.ir?.info().catch(() => null))?.available ?? false
  if (!phoneIr.value || (await app.store.get('settings', 'phoneIr')) || [...app.devices.emitters.values()].some((e) => e.type === 'phone')) return
  await app.store.put('settings', 'phoneIr', true)
  await app.devices.saveEmitter({ type: 'phone', name: 'Este celular', canLearn: false })
}

export async function saveSettings(p: Partial<Settings>) { settings.value = { ...settings.value, ...p }; await app.store.put('settings', 'app', settings.value) }
export async function connectHa(url: string) { const h = await app.devices.connectHomeAssistant(url, (s) => { haStatus.value = s; rev.value++ }); return h }
export async function forgetHa() { app.devices.disconnectHomeAssistant(); haStatus.value = 'offline'; await app.platform.secrets.remove('ha:token'); await saveSettings({ haUrl: '' }); rev.value++ }

/** Primeira visita à casa virtual: quatro aparelhos prontos e três para a pessoa descobrir. */
async function seed() {
  const { devices: m, catalog, platform } = app, h0 = app.house!
  h0.original('daikin', { power: true, mode: 'cool', temp: 22, fan: 'low' }); h0.original('mitsubishi', { power: true, mode: 'dry', temp: 24 })
  const rm = await m.saveEmitter({ type: 'broadlink', name: 'RM da sala', host: '192.168.50.31', mac: '24dfa7b10031', devType: 0x649b, model: 'RM4 pro', canLearn: true })
  const esp = await m.saveEmitter({ type: 'esp32', name: 'Ponte do quarto', host: '192.168.50.32', canLearn: true }, SIM_BRIDGE_PASSWORD)
  for (const [id, name, room, emitterId, layout] of [[SIM_MODELS.samsung, 'Ar da sala', 'Sala', rm.id, 'samsung'], [SIM_MODELS.lg, 'Ar do quarto', 'Quarto', esp.id, 'lg']] as const) {
    const x = catalog.get(id)!
    const d = await m.addDevice({ name, room, brand: x.brand, model: x.name, modelId: x.id, layout, caps: await catalog.capabilities(x.control, x.caps), link: { type: 'ir', control: x.control, emitterId } })
    if (layout === 'samsung') await m.commandNow(d.id, { power: true, mode: 'cool', temp: 23, swingV: 'auto' })
  }
  await m.addDevice({ name: 'Ar da suíte', room: 'Suíte', brand: 'Daikin', model: 'BRP069B41', layout: 'daikin', caps: DAIKIN_CAPS, link: { type: 'daikin', host: '192.168.50.41' } })
  await platform.secrets.set('ha:token', SIM_HA_TOKEN)
  await saveSettings({ haUrl: SIM_HA_URL })
  const h = await connectHa(SIM_HA_URL)
  try {
    await h.ready(4000)
    const e = h.entities.get('climate.varanda')!
    await m.addDevice({ name: 'Ar da varanda', room: 'Varanda', brand: 'Mitsubishi Electric', model: 'MSZ-GE', layout: 'mitsubishi', caps: haCaps(e), link: { type: 'ha', entityId: 'climate.varanda' } })
  } catch { /* a pessoa pode adicionar depois */ }
  await app.store.put('settings', 'seeded', true)
}
export async function resetSim() { for (const t of ['devices', 'states', 'emitters', 'history', 'automations', 'settings', 'learned', 'keys', 'catalog'] as const) await app.store.clear(t); await boot('sim') }

// ---------- Comandos ----------
export function send(d: Device, patch: Partial<AcState>) {
  if (settings.value.vibrate) navigator.vibrate?.(12)
  app.devices.command(d.id, patch)
}
export function togglePower(d: Device) {
  const s = app.devices.live(d.id).state
  send(d, s.power ? { power: false } : { power: true, ...(d.defaultTemp !== null ? { temp: d.defaultTemp } : {}) })
}
export const layoutOf = (d: Device) => app.layouts.get(d.layout) ?? app.layouts.get('universal')!

/** Follow Me: mede o ambiente e reenvia quando a temperatura muda. */
export async function measure(source: string): Promise<number | null> {
  const [kind, id] = source.split(/:(.*)/s)
  if (kind === 'ha') { const v = parseFloat(app.devices.ha?.entities.get(id)?.state ?? ''); return Number.isFinite(v) ? (app.devices.ha!.fahrenheit ? (v - 32) / 1.8 : v) : null }
  if (kind === 'emitter') return (await (await app.devices.getEmitter(id)).temperature?.()) ?? null
  return parseFloat(id)
}
setInterval(() => { void (async () => {
  if (!app) return
  for (const [id, source] of Object.entries(settings.value.follow)) {
    const live = app.devices.devices.has(id) ? app.devices.live(id) : null
    if (!live?.state.power || !live.state.followMe || live.pending || source.startsWith('manual')) continue
    const t = await measure(source).catch(() => null)
    if (t !== null && Math.abs(t - (live.state.roomTemp ?? 0)) >= 0.5) app.devices.command(id, { followMe: true, roomTemp: Math.round(t * 2) / 2 }, 'automation')
  }
})() }, 180_000)

/** Baixa texto para a atualização da base: pelo sistema no Android, por fetch no navegador. */
export const getText = async (url: string): Promise<string> => {
  if (hasAndroid()) { const r = await native<{ status: number; body: string }>('http', { url, timeoutMs: 20000 }); if (r.status !== 200) throw new Error(`O servidor respondeu ${r.status}`); return r.body }
  const r = await fetch(url).catch(() => { throw new Error('Não foi possível acessar o servidor daqui') })
  if (!r.ok) throw new Error(`O servidor respondeu ${r.status}`)
  return r.text()
}
export async function saveFile(name: string, type: string, text: string) {
  if (hasAndroid()) { await native('file.save', { name, type, text }); return }
  const a = document.createElement('a'), u = URL.createObjectURL(new Blob([text], { type }))
  a.href = u; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(u), 5000)
}
