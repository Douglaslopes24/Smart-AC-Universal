/**
 * Gera data/catalog.json e data/codes/*.json a partir de duas fontes abertas:
 *   IRREMOTE_DIR  clone de crankyoldgit/IRremoteESP8266 (LGPL-2.1)  → modelos documentados
 *   SMARTIR_DIR   clone de smartHomeHub/SmartIR (MIT)               → sinais capturados
 * Nada é inventado: cada modelo aponta para a fonte de onde saiu.
 */
import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { IrEngine } from '../core/ir/engine.ts'
import { broadlinkToSignal, fromBase64, rawToSignal, type IrSignal } from '../core/ir/pulses.ts'
import { packSignal, type CodeSet } from '../core/ir/codeset.ts'
import { FANS, FEATURES, MODES, SWING_V, type Capabilities, type Fan, type Feature, type Mode, type SwingV } from '../core/state/types.ts'
import type { AcModel, CatalogFile, IrControl } from '../core/catalog/types.ts'

const IRREMOTE = process.env.IRREMOTE_DIR ?? '../irremoteesp8266', SMARTIR = process.env.SMARTIR_DIR ?? '../smartir'
for (const d of [IRREMOTE, SMARTIR]) if (!existsSync(d)) throw new Error(`Fonte não encontrada: ${d} (defina IRREMOTE_DIR e SMARTIR_DIR)`)
const data = new URL('../data/', import.meta.url)
const ir = await IrEngine.load()
const measured: Record<string, { caps: Capabilities; roundTrip: boolean }> = JSON.parse(readFileSync(new URL('capabilities.json', data), 'utf8'))

const BRAND: Record<string, string> = {
  dalkin: 'Daikin', 'ggeneral electric': 'General Electric', hyndai: 'Hyundai', elgin: 'Elgin', 'vailland': 'Vaillant', sharp: 'Sharp', fujitsu: 'Fujitsu',
  'mitsubishi electric starmex': 'Mitsubishi Electric', 'mitsubishi heavy': 'Mitsubishi Heavy', 'mitsubishi heavy industries': 'Mitsubishi Heavy',
  mitsubishi: 'Mitsubishi Electric', 'fujitsu general': 'Fujitsu', ogeneral: 'Fujitsu', 'carrier/surrey': 'Carrier', delonghi: "De'Longhi",
  'senville (f-native, rg66a2/bgefu1)': 'Senville', fuji: 'Fuji Electric', royal: 'Royal', saga: 'Saga', fujiko: 'Fujiko', parkair: 'Parkair', 'korel': 'Korel', 'pioneer system': 'Pioneer', aux: 'AUX',
}
const brandOf = (s: string) => BRAND[s.trim().toLowerCase()] ?? s.trim()
const layoutOf = (brand: string, protocol?: string): string => {
  const p = protocol ?? ''
  const byBrand: [RegExp, string][] = [
    [/^Samsung/, 'samsung'], [/^LG/, 'lg'], [/^Daikin/, 'daikin'], [/^Fujitsu|^Fuji/, 'fujitsu'], [/^Panasonic|^Sanyo/, 'panasonic'],
    [/^Mitsubishi/, 'mitsubishi'], [/^Hitachi/, 'hitachi'], [/^Haier/, 'haier'], [/^Hisense|^Kelon/, 'hisense'], [/^TCL/, 'tcl'],
    [/^Gree|^Tosot/, 'gree'], [/^Midea|^Springer|^Comfee|^Komeco|^Carrier/, 'midea'], [/^Consul|^Whirlpool/, 'consul'],
    [/^Electrolux/, 'electrolux'], [/^York|^Trane/, 'york'], [/^Elgin/, 'elgin'], [/^Philco/, 'philco'], [/^Agratto/, 'agratto'],
  ]
  for (const [re, l] of byBrand) if (re.test(brand)) return l
  const byProtocol: [RegExp, string][] = [
    [/COOLIX|MIDEA|BOSCH/, 'midea'], [/GREE|KELVINATOR|TECO/, 'gree'], [/ELECTRA/, 'electrolux'], [/TCL|TEKNOPOINT/, 'tcl'], [/WHIRL|KELON/, 'hisense'],
    [/DAIKIN/, 'daikin'], [/FUJITSU/, 'fujitsu'], [/PANASONIC|SANYO/, 'panasonic'], [/MITSUBISHI/, 'mitsubishi'], [/HITACHI/, 'hitachi'], [/HAIER/, 'haier'], [/^LG/, 'lg'], [/SAMSUNG/, 'samsung'],
  ]
  for (const [re, l] of byProtocol) if (re.test(p)) return l
  return 'universal'
}
const slug = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^\w]+/g, '-').replace(/^-|-$/g, '').toLowerCase()
const models = new Map<string, AcModel>()
const add = (m: Omit<AcModel, 'id'>) => {
  let id = `${slug(m.brand)}/${slug(m.name)}`
  const prev = models.get(id)
  if (prev && JSON.stringify(prev.control) === JSON.stringify(m.control)) return
  if (prev) { let n = 2; while (models.has(`${id}-${n}`)) n++; id += `-${n}` }
  models.set(id, { id, ...m })
}

// ---------- 1. Modelos documentados pela IRremoteESP8266 ----------
const DEFAULT: Record<string, string> = {
  Coolix: 'COOLIX', Electra: 'ELECTRA_AC', Fujitsu: 'FUJITSU_AC', Goodweather: 'GOODWEATHER', Gree: 'GREE', Haier: 'HAIER_AC', Kelon: 'KELON', Kelvinator: 'KELVINATOR', LG: 'LG2',
  Midea: 'MIDEA', Mirage: 'MIRAGE', Mitsubishi: 'MITSUBISHI_AC', Neoclima: 'NEOCLIMA', Panasonic: 'PANASONIC_AC', Rhoss: 'RHOSS', Samsung: 'SAMSUNG_AC', Sharp: 'SHARP_AC', Tcl: 'TCL112AC',
  Technibel: 'TECHNIBEL_AC', Teco: 'TECO', Toshiba: 'TOSHIBA_AC', Transcold: 'TRANSCOLD', Trotec: 'TROTEC', Truma: 'TRUMA', Vestel: 'VESTEL_AC', Voltas: 'VOLTAS', Whirlpool: 'WHIRLPOOL_AC', York: 'YORK',
  Airton: 'AIRTON', Airwell: 'AIRWELL', Amcor: 'AMCOR', Argo: 'ARGO', Bosch: 'BOSCH144', Corona: 'CORONA_AC', Daikin: 'DAIKIN', Delonghi: 'DELONGHI_AC', Eurom: 'EUROM', Hitachi: 'HITACHI_AC', Carrier: 'CARRIER_AC64', Sanyo: 'SANYO_AC',
}
const MODEL_ID: Record<string, number> = {
  ARRAH2E: 1, ARDB1: 2, ARREB1E: 3, ARJW2: 4, ARRY4: 5, ARREW4E: 6, YAW1F: 1, YBOFB: 2, YX1FSF: 3, KKG9AC1: 1, KKG29AC1: 2, 'LKE/1': 1, 'NKE/2': 2, 'DKE/3': 3, 'JKE/4': 4, 'CKP/5': 5, 'RKR/6': 6,
  A907: 1, A705: 2, A903: 3, TAC09CHSD: 1, GZ055BE1: 2, DG11J13A: 1, DG11J191: 2, GE6711AR2853M: 1, AKB75215403: 2, AKB74955603: 3, AKB73757604: 4, LG6711A20083V: 5, SAC_WREM2: 1, SAC_WREM3: 2,
}
let skipped = 0
for (const line of readFileSync(`${IRREMOTE}/SupportedProtocols.md`, 'utf8').split('\n')) {
  const c = line.split('|').map((x) => x.trim())
  if (c.length < 7 || c[5] !== 'Yes') continue
  const family = c[1].replace(/\[(.*?)\]\(.*?\)/, '$1')
  const brand = brandOf(c[2].replace(/\*\*/g, '').replace(/\[(.*?)\]\(.*?\)/, '$1'))
  for (const raw of c[3].split(/<BR>/i)) {
    if (/soundbar|bluray|TV\b|projector|stand fan|transmitter|disabled|_AC3\)|CARRIER_AC128|CARRIER_AC84|SANYO_AC152|TCL96AC|MIDEA24|\(MITSUBISHI\)|MITSUBISHI2/i.test(raw)) { skipped++; continue }
    const hints = [...raw.matchAll(/\(([^)]*)\)/g)].map((m) => m[1])
    let protocol = DEFAULT[family], model: number | undefined
    for (const h of hints) for (const w of h.split(/[\s,&-]+/)) {
      if (w === 'ECOCLIM') protocol = ''
      else if (ir.protocols.has(w)) protocol = w
      else if (/^(DAIKIN|HITACHI|HAIER|MITSUBISHI|SANYO|KELON|TROTEC|LG)\w*\d/.test(w) && !MODEL_ID[w]) protocol = ''
      if (MODEL_ID[w]) model = MODEL_ID[w]
    }
    if (family === 'MitsubishiHeavy') protocol = /88 bit/.test(raw) ? 'MITSUBISHI_HEAVY_88' : 'MITSUBISHI_HEAVY_152'
    if (/DG11J1-91/.test(raw)) model = 2
    if (/AKB75215403/.test(raw)) model = 2
    if (/YBOFB/.test(raw)) model = 2
    if (/YAW1F/.test(raw)) model = 1
    if (!protocol || !ir.protocols.has(protocol)) { skipped++; continue }
    if (protocol === 'LG' && !model) model = 1
    const variants = Object.keys(measured).filter((k) => k.startsWith(protocol + ':'))
    if (variants.length && !measured[`${protocol}:${model}`]) model = +variants[0].split(':')[1]
    if (!variants.length) model = undefined
    const remote = /remote|\bRCU\b/i.test(raw)
    const year = raw.match(/circa (\d{4})/)?.[1] ?? raw.match(/^(\d+ Series)/)?.[1]
    const name = raw.replace(/\((?:[^()]*(?:_AC|DAIKIN|HAIER|HITACHI|MIDEA|LG2?\b|KELON|MITSUBISHI|TROTEC|ARR|ARDB|ARJW|YX1FSF|TAC09|GZ055|A90\d|A705|PANASONIC|circa|\d+ bit)[^()]*)\)/g, '')
      .replace(/\s*(remote|A\/C|split-type|indoor split|window)\b/gi, '').replace(/\s+/g, ' ').trim()
    if (!name) { skipped++; continue }
    const control: IrControl = { kind: 'irremote', protocol, ...(model ? { model } : {}) }
    add({ brand, name, type: remote ? 'remote' : 'unit', ...(year ? { generation: year } : {}), control, layout: layoutOf(brand, protocol), evidence: 'documented', source: `IRremoteESP8266 · ${family}` })
  }
}
const documented = models.size

// ---------- 2. Conjuntos capturados do SmartIR ----------
const MODE_OF: Record<string, Mode> = { cool: 'cool', heat: 'heat', dry: 'dry', fan_only: 'fan', auto: 'auto', heat_cool: 'auto' }
const norm = (s: string) => s.toLowerCase().replace(/[\s_-]/g, '')
const FAN_MAP: Record<string, Fan | 'turbo' | 'quiet' | 'eco'> = {
  auto: 'auto', normal: 'auto', low: 'low', lowest: 'min', min: 'min', ultralow: 'min', level1: 'min', '1': 'min', lowmedium: 'medium', mediumlow: 'medium', level2: 'low', l2: 'low', '2': 'low', mid: 'medium', med: 'medium', medium: 'medium', middle: 'medium', level3: 'medium', '3': 'medium',
  mediumhigh: 'mediumHigh', high: 'high', level4: 'high', l4: 'high', '4': 'high', highest: 'max', max: 'max', maximum: 'max', superhigh: 'max', top: 'max', level5: 'max', '5': 'max', turbo: 'turbo', powerful: 'turbo', hipower: 'turbo', quiet: 'quiet', silent: 'quiet', silence: 'quiet', eco: 'eco', econo: 'eco',
}
const SWING_MAP: Record<string, SwingV> = {
  off: 'off', stop: 'off', static: 'off', fixed: 'off', stopswing: 'off', swingoff: 'off', swing: 'auto', on: 'auto', auto: 'auto', vertical: 'auto', vswing: 'auto', verticalswing: 'auto', updown: 'auto', full: 'auto',
  top: 'highest', highest: 'highest', high: 'high', up: 'high', halfup: 'high', mid: 'middle', middle: 'middle', center: 'middle', medium: 'middle', low: 'low', down: 'low', halfdown: 'low', bottom: 'lowest', lowest: 'lowest',
}
const PLAIN_ALIAS: Record<string, string> = { TECO: '' }
rmSync(new URL('codes/', data), { recursive: true, force: true }); mkdirSync(new URL('codes/', data))
const stat = { captured: 0, codes: 0, dropped: [] as string[] }
for (const f of readdirSync(`${SMARTIR}/codes/climate`).sort()) {
  const d = JSON.parse(readFileSync(`${SMARTIR}/codes/climate/${f}`, 'utf8')), id = f.replace('.json', '')
  const toSignal = (c: string): IrSignal | null => {
    try { const s = d.commandsEncoding === 'Base64' ? broadlinkToSignal(fromBase64(c)) : rawToSignal(c); return s.pulses.length > 20 ? s : null } catch { return null }
  }
  const swings: string[] | undefined = d.swingModes, fahrenheit = d.minTemperature > 45
  const entries: { mode: Mode; fan: string; swing: string; temp: number; code: string }[] = []
  for (const m of d.operationModes) {
    const mode = MODE_OF[m]
    if (!mode || !d.commands[m] || (m === 'heat_cool' && d.operationModes.includes('auto'))) continue
    for (const fan of d.fanModes ?? []) {
      const node = d.commands[m][fan]
      if (!node) continue
      for (const [swing, temps] of swings ? Object.entries(node) : [['', node]] as [string, any][]) {
        if (!temps || typeof temps !== 'object') continue
        for (const [t, code] of Object.entries(temps)) if (typeof code === 'string' && code.length > 20) entries.push({ mode, fan: norm(fan), swing: norm(swing), temp: +t, code })
      }
    }
  }
  const brand = brandOf(d.manufacturer), names: string[] = (d.supportedModels ?? []).map((x: string) => x.trim()).filter(Boolean)
  const title = (n: string) => (/^unknown$|^unknow|^generic/i.test(n) ? `Modelo não informado (SmartIR ${id})` : n)
  const publish = (control: IrControl, evidence: 'captured' | 'codes', protocol?: string) => {
    for (const n of names.length ? names : ['Unknown']) add({
      brand, name: title(n), type: /remote|^AKB|^RG\d|^YKR|^RCH|^DG\w?11/i.test(n) ? 'remote' : 'unit', control, layout: layoutOf(brand, protocol), evidence, source: `SmartIR · ${id}`,
    })
  }
  if (!entries.length) { stat.dropped.push(`${id} sem códigos`); continue }

  // Decodifica uma amostra e confere modo e temperatura com o rótulo.
  const sample = entries.filter((e) => e.mode !== 'fan' && e.mode !== 'auto' && e.mode !== 'dry')
  const step = Math.max(1, Math.floor(sample.length / 24)), votes = new Map<string, number>()
  let tried = 0
  for (let i = 0; i < sample.length; i += step) {
    const e = sample[i], s = toSignal(e.code)
    if (!s) continue
    tried++
    const r = ir.decode(s)
    if (!r?.state || PLAIN_ALIAS[r.protocol] === '') continue
    const want = fahrenheit ? (e.temp - 32) / 1.8 : e.temp
    if (r.state.mode !== e.mode || Math.abs(r.state.temp - want) > (fahrenheit ? 0.8 : 0.01)) continue
    const variant = measured[r.protocol] ? r.protocol : measured[`${r.protocol}:${r.model}`] ? `${r.protocol}:${r.model}` : Object.keys(measured).find((k) => k.startsWith(r.protocol + ':'))
    if (variant) votes.set(variant, (votes.get(variant) ?? 0) + 1)
  }
  const [best, hits] = [...votes].sort((a, b) => b[1] - a[1])[0] ?? ['', 0]
  if (tried >= 4 && hits / tried >= 0.8) {
    const [protocol, model] = best.split(':')
    publish({ kind: 'irremote', protocol, ...(model ? { model: +model } : {}) }, 'captured', protocol)
    stat.captured++
    continue
  }

  // Sem protocolo confirmado: guarda os próprios sinais, compactados.
  if (fahrenheit) { stat.dropped.push(`${id} em °F`); continue }
  const freq = new Map<string, [number, number, number]>()
  const probeSig = [...entries.slice(entries.length >> 1), ...entries].map((e) => toSignal(e.code)).find(Boolean)
  if (!probeSig) { stat.dropped.push(`${id} ilegível`); continue }
  for (let i = 0; i + 1 < probeSig.pulses.length; i += 2) {
    const [m, s] = [probeSig.pulses[i], probeSig.pulses[i + 1]], k = `${Math.round(m / 250)}_${Math.round(s / 350)}`, v = freq.get(k)
    if (v) { v[0] += m; v[1] += s; v[2]++ } else freq.set(k, [m, s, 1])
  }
  const pairs = [...freq.values()].sort((a, b) => b[2] - a[2]).slice(0, 2).map(([m, s, n]) => [Math.round(m / n), Math.round(s / n)] as [number, number])
  const min = d.minTemperature, max = d.maxTemperature, tstep = d.precision && d.precision < 1 ? 0.5 : 1
  const codes: CodeSet['codes'] = {}, fans = new Set<string>(), sw = new Set<SwingV>()
  let failed = 0, size = Math.round((max - min) / tstep) + 1
  for (const e of entries) {
    const fan = FAN_MAP[e.fan], swing = e.swing ? SWING_MAP[e.swing] : 'off'
    if (!fan || !swing) continue
    const s = toSignal(e.code), code = s && packSignal(s.pulses, pairs)
    if (!code) { failed++; continue }
    const list = ((codes[e.mode] ??= {})[fan] ??= {})[swing] ??= Array(size).fill(null)
    const at = Math.round((e.temp - min) / tstep)
    if (at >= 0 && at < size && !list[at]) { list[at] = code; fans.add(fan); sw.add(swing) }
  }
  const offRaw = typeof d.commands.off === 'string' ? toSignal(d.commands.off) : null
  const off = offRaw && packSignal(offRaw.pulses, pairs)
  if (!off || failed > entries.length * 0.1 || !Object.keys(codes).length) { stat.dropped.push(`${id} (${!off ? 'sem desligar' : 'pulsos irregulares'})`); continue }
  for (const m of Object.values(codes)) for (const fx of Object.values(m)) for (const [k, list] of Object.entries(fx)) if (new Set(list.filter(Boolean)).size === 1) fx[k] = [list.find(Boolean)!]
  const onRaw = typeof d.commands.on === 'string' ? toSignal(d.commands.on) : null
  const features = (['turbo', 'quiet', 'eco'] as Feature[]).filter((x) => fans.has(x))
  const caps: Capabilities = {
    modes: MODES.filter((m) => codes[m]), fans: FANS.filter((x) => fans.has(x)), temp: { min, max, step: tstep },
    swingV: sw.size > 1 ? SWING_V.filter((x) => sw.has(x)) : [], swingH: [], features: FEATURES.filter((x) => features.includes(x)),
  }
  const set: CodeSet = { id: `sir${id}`, frequency: 38000, pairs, off, ...(onRaw ? { on: packSignal(onRaw.pulses, pairs) ?? undefined } : {}), codes, caps }
  writeFileSync(new URL(`codes/${set.id}.json`, data), JSON.stringify(set))
  publish({ kind: 'codeset', id: set.id }, 'codes')
  stat.codes++
}

const list = [...models.values()].sort((a, b) => a.brand.localeCompare(b.brand) || a.name.localeCompare(b.name))
const catalog: CatalogFile = { schema: 1, version: process.env.CATALOG_VERSION ?? '2026.12.27', models: list, protocols: Object.fromEntries(Object.entries(measured).map(([k, v]) => [k, v.caps])) }
const lines = (o: unknown[]) => o.map((x) => JSON.stringify(x)).join(',\n')
writeFileSync(new URL('catalog.json', data), `{"schema":1,"version":${JSON.stringify(catalog.version)},\n"protocols":${JSON.stringify(catalog.protocols)},\n"models":[\n${lines(list)}\n]}\n`)
const brands = new Set(list.map((m) => m.brand))
console.log(`${list.length} modelos, ${brands.size} fabricantes · documentados ${documented} (ignorados ${skipped}) · conjuntos: ${stat.captured} viraram protocolo, ${stat.codes} ficaram como códigos, ${stat.dropped.length} descartados`)
console.log('descartados:', stat.dropped.join('; '))
for (const b of ['Samsung', 'LG', 'Midea', 'Gree', 'Daikin', 'Fujitsu', 'Electrolux', 'Philco', 'TCL', 'Hisense', 'Carrier', 'Springer', 'Consul', 'Elgin', 'Comfee', 'Panasonic', 'Hitachi', 'Agratto', 'Haier', 'York', 'Mitsubishi Electric', 'Trane'])
  console.log(b.padEnd(20), list.filter((m) => m.brand === b).length, [...new Set(list.filter((m) => m.brand === b).map((m) => m.control.kind === 'irremote' ? m.control.protocol : (m.control as any).id))].join(' '))
