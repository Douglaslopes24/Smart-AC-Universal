import { useEffect, useMemo, useRef, useState } from 'preact/hooks'
import type { AcModel, IrControl } from '../../core/catalog/types.ts'
import { buildSignals } from '../../core/devices/drivers.ts'
import { LEARN_KEYS, learnedCaps } from '../../core/devices/learned.ts'
import type { LearnedSet, Link } from '../../core/devices/types.ts'
import { discover, probes, type Found } from '../../core/discovery/index.ts'
import type { HaClimate } from '../../core/homeassistant/client.ts'
import { haCaps, haState, suggestLinks } from '../../core/homeassistant/climate.ts'
import type { Decoded } from '../../core/ir/engine.ts'
import { fmtTemp, MODE_NAME } from '../../core/state/describe.ts'
import { SIM_HA_TOKEN, SIM_HA_URL } from '../../core/sim/house.ts'
import { clampState, DEFAULT_STATE, type AcState, type Capabilities } from '../../core/state/types.ts'
import { DaikinClient, DAIKIN_CAPS } from '../../core/wifi/daikin.ts'
import { GREE_CAPS } from '../../core/wifi/gree.ts'
import { app, attempt, connectHa, forgetHa, haStatus, rev, saveSettings, settings, toast } from '../app.ts'
import { Icon } from '../ui/icons.tsx'
import { BrandTile, brandOf, slug } from '../ui/brands.tsx'
import { Field, Go, Page, Sheet, Sure } from '../ui/kit.tsx'
import { EmitterForm, PhoneNote, PickEmitter } from './emitters.tsx'
import { NAMES } from '../ui/remote.tsx'

export function AddMenu() {
  return (
    <Page title="Adicionar aparelho" back="inicio">
      <PhoneNote />
      <div class="list big">
        <Go icon="remote" title="Escolher a marca" note={`Teste na hora ou procure pelo código. ${app.catalog.models.length} modelos de ${app.catalog.brands().length} marcas, por infravermelho`} href="#modelo" />
        <Go icon="search" title="Procurar na rede" note="Aparelhos Wi-Fi, emissores Broadlink e ESP32, Home Assistant" href="#buscar" />
        <Go icon="copy" title="Aprender o controle original" note="Aponte o controle para um emissor que capta sinais" href="#aprender" />
        <Go icon="hub" title="Trazer do Home Assistant" note="Aparelhos que ele já controla, inclusive os de nuvem" href="#home-assistant" />
      </div>
    </Page>
  )
}

/** Último passo de qualquer caminho: nome, ambiente e salvar. */
/** `state`: o que acabou de ser enviado no teste. O aparelho já entra com esse estado, como estimado. */
interface Draft { state?: AcState; brand: string; model: string; modelId?: string; layout: string; caps: Capabilities; link: Link; name?: string; room?: string; learned?: LearnedSet['commands'] }
function Finish({ draft, onCancel }: { draft: Draft; onCancel: () => void }) {
  const rooms = [...new Set(['Sala', 'Quarto', 'Escritório', 'Cozinha', ...app.devices.list().map((d) => d.room)])].filter(Boolean), [name, setName] = useState(draft.name ?? ''), [room, setRoom] = useState(draft.room ?? '')
  const save = (e: Event) => { e.preventDefault(); void attempt(async () => {
    const id = Math.random().toString(36).slice(2, 12), { learned, state, ...rest } = draft
    if (learned) await app.store.put('learned', id, { deviceId: id, commands: learned })
    const d = await app.devices.addDevice({ ...rest, id, name: name.trim() || `Ar ${draft.brand}`, room: room.trim() })
    if (state) await app.devices.correct(d.id, state)
    location.hash = `ar-${d.id}`; toast(`${d.name} adicionado`)
  }) }
  return (
    <Sheet title="Dê um nome" onClose={onCancel}>
      <form class="form" onSubmit={save}>
        <Field label="Nome"><input id="novo-nome" autofocus maxLength={40} placeholder="Ar da sala" value={name} onInput={(e) => setName(e.currentTarget.value)} /></Field>
        <Field label="Ambiente"><input id="novo-ambiente" maxLength={30} list="ambientes" placeholder="Sala" value={room} onInput={(e) => setRoom(e.currentTarget.value)} /></Field>
        <datalist id="ambientes">{rooms.map((r) => <option value={r} />)}</datalist>
        <div class="chips">{rooms.slice(0, 6).map((r) => <button type="button" class="opt" aria-pressed={room === r} onClick={() => setRoom(r)}>{r}</button>)}</div>
        <button class="btn">Salvar aparelho</button>
      </form>
    </Sheet>
  )
}

const EVIDENCE = { documented: 'Citado na documentação do protocolo', captured: 'Conferido com sinais reais', codes: 'Usa sinais gravados do original', user: 'Adicionado por você' }
/** Todas as marcas, ou os modelos de uma, com busca pelo código. */
export function ModelFlow({ id }: { id?: string }) {
  const brand = id ? brandOf(id) : undefined, [q, setQ] = useState(''), [model, setModel] = useState<AcModel | null>(null), [caps, setCaps] = useState<Capabilities | null>(null), [em, setEm] = useState(firstEmitter), [fin, setFin] = useState(false), [tried, setTried] = useState(false)
  useEffect(() => { setCaps(null); setTried(false); if (model) void attempt(async () => setCaps(await app.catalog.capabilities(model.control, model.caps))) }, [model])
  const brands = useMemo(() => app.catalog.brands().filter((b) => !q || b.name.toLowerCase().includes(q.toLowerCase())), [q]), found = useMemo(() => (q.length > 1 || brand ? app.catalog.search(q, brand).slice(0, 150) : []), [q, brand])
  if (model) return (
    <Page title={`${model.brand} ${model.name}`} back={id ? `modelos-${id}` : 'modelo'} action={<button type="button" class="ic" aria-label="Trocar de modelo" onClick={() => setModel(null)}><Icon n="close" /></button>}>
      <div class="cols">
        <section><h2>O que este modelo aceita</h2>
          {caps ? <dl class="facts"><dt>Modos</dt><dd>{caps.modes.map((m) => MODE_NAME[m]).join(', ')}</dd><dt>Temperatura</dt><dd>{caps.temp.min} a {fmtTemp(caps.temp.max)}</dd><dt>Ventilação</dt><dd>{caps.fans.length > 1 ? `${caps.fans.length} opções` : 'automática, sem escolha'}</dd><dt>Aletas</dt><dd>{[caps.swingV.length > 1 && 'vertical', caps.swingH.length > 1 && 'horizontal'].filter(Boolean).join(' e ') || 'sem comando'}</dd><dt>Extras</dt><dd>{caps.features.map((f) => NAMES[f]).join(', ') || 'nenhum'}</dd>
            <dt>Protocolo</dt><dd>{model.control.kind === 'irremote' ? model.control.protocol : 'Sinais gravados'}</dd><dt>Origem</dt><dd>{EVIDENCE[model.evidence]}. {model.source}</dd></dl> : <p>Carregando</p>}
        </section>
        <section><h2>Quem vai emitir o sinal</h2><PickEmitter value={em} onChange={setEm} />
          <div class="acts"><button type="button" class="btn quiet" disabled={!em || !caps} onClick={() => attempt(async () => { await tryControl(model.control, caps!, em, true); setTried(true) })}><Icon n="ir" size={20} />Testar: ligar</button><button type="button" class="btn" disabled={!em || !caps} onClick={() => setFin(true)}>Continuar</button></div>
          {tried && <p>Sinal enviado. O ar ligou? Se sim, continue. Se não, confira a posição do emissor ou <a href={`#marca-${slug(model.brand)}`}>teste outros códigos</a>.</p>}</section>
      </div>
      {fin && caps && <Finish onCancel={() => setFin(false)} draft={{ ...(tried ? { state: testState(true) } : {}), brand: model.brand, model: model.name, modelId: model.id, layout: model.layout, caps, link: { type: 'ir', control: model.control, emitterId: em } }} />}
    </Page>)
  return (
    <Page title={brand ? `Modelos ${brand}` : 'Escolha a marca'} back={brand ? `marca-${id}` : 'inicio'}>
      <Field label="Procurar"><input id="busca-modelo" type="search" placeholder={brand ? 'Código do aparelho ou do controle' : 'Marca ou código do aparelho'} value={q} onInput={(e) => setQ(e.currentTarget.value)} /></Field>
      {!brand && brands.length > 0 && <div class="tiles">{brands.map((b) => <BrandTile key={b.name} name={b.name} />)}</div>}
      {found.length > 0 && <><h2>Modelos</h2><div class="list">{found.map((m) => <Go key={m.id} title={brand ? m.name : `${m.brand} ${m.name}`} note={`${m.type === 'remote' ? 'Controle remoto' : 'Aparelho'}. ${EVIDENCE[m.evidence]}`} onClick={() => { setModel(m); scrollTo(0, 0) }} />)}</div></>}
      {(brand || q.length > 1) && found.length === 0 && brands.length === 0 && <div class="empty"><p>Nenhuma marca ou modelo com esse nome. O código costuma estar atrás do controle remoto.</p></div>}
      {brand && found.length === 0 && <div class="empty"><p>Nenhum modelo {brand} com esse código.</p><a class="btn" href={`#marca-${id}`}>Testar os códigos da marca</a></div>}
    </Page>
  )
}
/** O celular, se ele emitir; senão, o primeiro emissor cadastrado. */
const firstEmitter = () => { const l = [...app.devices.emitters.values()]; return (l.find((e) => e.type === 'phone') ?? l[0])?.id ?? '' }
const testState = (power: boolean): AcState => ({ ...DEFAULT_STATE, power, mode: 'cool', temp: 23 })
async function tryControl(control: IrControl, caps: Capabilities, emitterId: string, power: boolean) {
  const s = clampState(testState(power), caps), r = await buildSignals(control, app.devices.services, { id: 'teste', caps }, s, null), e = await app.devices.getEmitter(emitterId)
  for (const x of r.signals) await e.send(x, { control, state: s, prev: null })
}

/** Teste do controle: um código por vez, até o ar responder. */
export function BrandFlow({ id }: { id: string }) {
  void rev.value
  const brand = brandOf(id), list = useMemo(() => (brand ? app.catalog.candidates(brand) : []), [brand]), [em, setEm] = useState(firstEmitter), [i, setI] = useState(0), [sent, setSent] = useState<boolean | null>(null), [busy, set] = useState(false), [swap, setSwap] = useState(false), [fin, setFin] = useState<Draft | null>(null)
  const emitter = app.devices.emitters.get(em) ?? app.devices.emitters.get(firstEmitter()), c = list[i], own = list.filter((x) => x.fromBrand).length, line = useRef<HTMLDivElement>(null)
  useEffect(() => { line.current?.querySelector('[aria-checked=true]')?.scrollIntoView({ block: 'nearest', inline: 'center' }) }, [i])
  if (!brand) return <Page title="Marca não encontrada" back="modelo"><p /></Page>
  /** O mesmo botão liga e, no toque seguinte, desliga: dá para conferir os dois. */
  const fire = async (n: number, on: boolean) => { set(true); setI(n); setSent(null); await attempt(async () => { await tryControl(list[n].control, await app.catalog.capabilities(list[n].control), emitter!.id, on); setSent(on) }); set(false) }
  const move = (n: number) => { setI(n); setSent(null) }, phone = emitter?.type === 'phone', models = `#modelos-${id}`
  const page = (body: any) => <Page title="Testar controle" back="modelo" class="try" action={<a class="ic" href={models} aria-label={`Procurar modelo ${brand} pelo código`}><Icon n="search" /></a>}>{body}{swap && <Sheet title="Quem vai emitir o sinal" onClose={() => setSwap(false)}><PickEmitter value={emitter?.id ?? ''} onChange={(x) => { setEm(x); setSwap(false); setSent(null) }} /></Sheet>}{fin && <Finish draft={fin} onCancel={() => setFin(null)} />}</Page>
  if (!emitter) return page(<div class="empty"><Icon n="ir" size={44} /><h2>Falta quem emita o sinal</h2>
    {app.platform.kind === 'web' ? <><p>O navegador não emite infravermelho nem alcança emissores da rede. Use o aplicativo Android, ou traga o ar do Home Assistant.</p><div class="chips"><a class="btn" href="#instalar"><Icon n="download" size={20} />Instalar no Android</a><a class="btn quiet" href="#home-assistant">Home Assistant</a></div></>
      : <><p>Este celular não tem infravermelho. Para controlar um ar {brand}, use um emissor Broadlink, ESP32 ou Tasmota na mesma rede Wi-Fi.</p><div class="chips"><a class="btn" href="#buscar"><Icon n="search" size={20} />Procurar emissor na rede</a><button type="button" class="btn quiet" onClick={() => setSwap(true)}>Cadastrar pelo endereço</button></div></>}</div>)
  if (!c) return page(<div class="empty"><Icon n="alert" size={44} /><h2>Nenhum código funcionou</h2><p>{phone ? 'Chegue mais perto e aponte o topo do celular para o ar.' : `Confira se "${emitter.name}" vê o aparelho de frente.`} Se ainda assim não responder, ensine o controle original ao aplicativo.</p><div class="chips"><button type="button" class="btn quiet" onClick={() => move(0)}>Recomeçar</button><a class="btn" href="#aprender">Aprender o controle</a></div></div>)
  return page(<>
    <div class="chips line" role="radiogroup" aria-label="Códigos" ref={line}>{list.map((x, n) => <button type="button" role="radio" class="opt" aria-checked={n === i} disabled={busy} onClick={() => move(n)}>{x.fromBrand ? `${brand} ${n + 1}` : `Outro ${n - own + 1}`}</button>)}</div>
    <div class="shot"><button type="button" class="ic" aria-label="Código anterior" disabled={busy || i === 0} onClick={() => move(i - 1)}><Icon n="back" /></button>
      <button type="button" class={`zap ${busy ? 'go' : ''} ${sent !== null ? 'sent' : ''}`} aria-label={sent ? 'Testar: desligar' : 'Testar: ligar'} disabled={busy} onClick={() => fire(i, !sent)}><svg viewBox="0 0 200 200" aria-hidden="true"><circle cx="100" cy="100" r="92" /><path d="M58.6 27.6A83 83 0 1 0 141.4 27.6M100 17V84" /></svg></button>
      <button type="button" class="ic" aria-label="Próximo código" disabled={busy || i === list.length - 1} onClick={() => move(i + 1)}><Icon n="next" /></button></div>
    <div class="ask" aria-live="polite"><h2>{busy ? 'Enviando' : sent === null ? 'Toque para ligar o ar' : sent ? 'O ar ligou?' : 'O ar desligou?'}</h2>
      <p>{sent !== null ? 'Se respondeu, é este. Se não, passe para o próximo código.' : phone ? 'Aponte o topo do celular para o aparelho e toque no botão. Ele deve ligar em 23 °C.' : `"${emitter.name}" precisa ver o aparelho de frente. Ele deve ligar em 23 °C.`}</p>
      <p>{c.fromBrand ? `Código ${i + 1} de ${list.length}, usado em ${brand} ${c.label}.` : `Código ${i + 1} de ${list.length}, comum a várias marcas (${c.label}).`} <button type="button" class="opt" onClick={() => setSwap(true)}><Icon n="ir" size={18} />{emitter.name}</button></p></div>
    <div class="dock">{sent === null ? <a class="pill" href={models}><span class="disc"><Icon n="search" size={24} /></span>Sei o código do modelo</a> : <>
      <button type="button" class="pill" disabled={busy} onClick={() => (i + 1 < list.length ? fire(i + 1, true) : move(list.length))}><span class="disc"><Icon n="close" size={24} /></span>Não, próximo</button>
      <button type="button" class="pill yes" disabled={busy} onClick={() => attempt(async () => setFin({ state: testState(sent), brand, model: c.fromBrand ? `compatível com ${c.label}` : c.label, layout: c.layout, caps: await app.catalog.capabilities(c.control), link: { type: 'ir', control: c.control, emitterId: emitter.id } }))}><span class="disc"><Icon n="check" size={24} /></span>Sim, funcionou</button></>}</div>
  </>)
}

const LEARN_NAME: Record<string, string> = { power: 'Liga/desliga (mesma tecla)', on: 'Ligar', off: 'Desligar', 'temp+': 'Temperatura +', 'temp-': 'Temperatura −', mode: 'Modo', fan: 'Ventilação', swingV: 'Aleta vertical', swingH: 'Aleta horizontal' }
export function LearnFlow() {
  const [em, setEm] = useState([...app.devices.emitters.values()].find((e) => e.canLearn)?.id ?? ''), [cmds, setCmds] = useState<LearnedSet['commands']>({}), [wait, setWait] = useState<string | null>(null), [hit, setHit] = useState<Decoded | null>(null), [brand, setBrand] = useState(''), [fin, setFin] = useState<Draft | null>(null)
  const [stop] = useState({ on: false }), [full, setFull] = useState('cool:23')
  useEffect(() => () => { stop.on = true }, [])
  const capture = (key: string) => attempt(async () => {
    setWait(key); stop.on = false
    try {
      const e = await app.devices.getEmitter(em)
      if (!e.learn) throw new Error('Este emissor não capta sinais')
      const sig = await e.learn(20000, () => stop.on)
      setCmds((c) => ({ ...c, [key]: sig }))
      const d = app.ir.decode(sig)
      if (d?.state) setHit(d); else toast('Sinal gravado')
    } catch (e: any) { if (!stop.on) throw e } finally { setWait(null) }
  })
  const n = Object.keys(cmds).length, canSave = cmds.power || cmds.off || cmds.on
  return (
    <Page title="Aprender o controle" back="adicionar">
      <p class="lead">Escolha a tecla aqui, aponte o controle original para o emissor e aperte a mesma tecla nele. Se o protocolo for conhecido, um sinal basta para ter o controle completo.</p>
      <h2>Emissor que vai captar</h2><PickEmitter learn value={em} onChange={setEm} />
      {hit && <div class="found"><Icon n="confirmed" size={30} /><div><h3>Protocolo reconhecido: {hit.protocol}</h3><p>O sinal diz: {hit.state!.power ? `${MODE_NAME[hit.state!.mode]}, ${fmtTemp(hit.state!.temp)}` : 'desligar'}. Dá para usar todas as funções, sem gravar tecla por tecla.</p>
        <button type="button" class="btn" onClick={() => attempt(async () => { const control: IrControl = { kind: 'irremote', protocol: hit.protocol, ...(hit.model > 0 ? { model: hit.model } : {}) }, same = app.catalog.models.find((m) => m.control.kind === 'irremote' && m.control.protocol === hit.protocol); setFin({ brand: brand || same?.brand || 'Outra marca', model: hit.protocol, layout: app.catalog.models.find((m) => m.brand === brand)?.layout ?? same?.layout ?? 'universal', caps: await app.catalog.capabilities(control), link: { type: 'ir', control, emitterId: em } }) })}>Usar controle completo</button></div></div>}
      <h2>Teclas</h2>
      <div class="learn">{LEARN_KEYS.map((k) => <button type="button" disabled={!em || !!wait} aria-pressed={!!cmds[k]} onClick={() => capture(k)}><Icon n={cmds[k] ? 'check' : k.startsWith('temp') ? 'temp' : k === 'on' || k === 'off' ? 'power' : k} size={22} /><span>{LEARN_NAME[k] ?? NAMES[k]}</span></button>)}</div>
      <Field label="Ou gravar um estado inteiro" note="Muitos controles enviam modo e temperatura juntos. Ajuste o original para o estado escolhido e aperte qualquer tecla."><div class="inline"><select id="aprende-modo" value={full.split(':')[0]} onChange={(e) => setFull(`${e.currentTarget.value}:${full.split(':')[1]}`)}>{(['cool', 'heat', 'dry', 'fan', 'auto'] as const).map((m) => <option value={m}>{MODE_NAME[m]}</option>)}</select><input id="aprende-temp" type="number" min="16" max="32" value={full.split(':')[1]} onInput={(e) => setFull(`${full.split(':')[0]}:${e.currentTarget.value}`)} /><button type="button" class="btn quiet" disabled={!em || !!wait} onClick={() => capture(`set:${full}`)}>Gravar</button></div></Field>
      {Object.keys(cmds).some((k) => k.startsWith('set:')) && <p>Estados gravados: {Object.keys(cmds).filter((k) => k.startsWith('set:')).map((k) => { const [, m, t] = k.split(':'); return `${MODE_NAME[m as 'cool']} ${t} °C` }).join(', ')}</p>}
      <Field label="Marca"><input id="aprende-marca" list="marcas" value={brand} onInput={(e) => setBrand(e.currentTarget.value)} /></Field><datalist id="marcas">{app.catalog.brands().map((b) => <option value={b.name} />)}</datalist>
      <div class="acts"><button type="button" class="btn" disabled={!canSave} onClick={() => setFin({ brand: brand || 'Outra marca', model: 'Controle aprendido', layout: app.catalog.models.find((m) => m.brand === brand)?.layout ?? 'universal', caps: learnedCaps({ deviceId: '', commands: cmds }), link: { type: 'ir', control: { kind: 'learned' }, emitterId: em }, learned: cmds })}>Salvar com {n} {n === 1 ? 'tecla' : 'teclas'}</button></div>
      {!canSave && <p class="dim">Grave ao menos a tecla de ligar ou desligar.</p>}
      {wait && <Sheet title="Aguardando o sinal" onClose={() => { stop.on = true; setWait(null) }}><div class="beam go"><Icon n="remote" size={40} /><i /><Icon n="ir" size={40} /></div><p>Aponte o controle original para o emissor, a um palmo de distância, e aperte <b>{LEARN_NAME[wait] ?? NAMES[wait] ?? 'uma tecla'}</b>.</p>
        {app.house && <button type="button" class="btn quiet" onClick={() => { const rooms = app.house!.ports.filter((p) => p.learning).flatMap((p) => p.rooms), u = app.house!.units.find((x) => rooms.includes(x.spec.room)); if (u) app.house!.original(u.spec.id, wait === 'off' ? { power: false } : { power: true, temp: 23 }) }}>Apertar o controle original da casa virtual</button>}</Sheet>}
      {fin && <Finish draft={fin} onCancel={() => setFin(null)} />}
    </Page>
  )
}

export function DiscoverScreen() {
  void rev.value
  const [run, setRun] = useState<'ask' | 'on' | 'done'>('ask'), [found, setFound] = useState<Found[]>([]), [st, setSt] = useState<Record<string, string>>({}), [pick, setPick] = useState<Found | null>(null), [fin, setFin] = useState<Draft | null>(null), [ssid, setSsid] = useState<string | null>(null), [abort] = useState({ on: false })
  useEffect(() => { void app.platform.udp?.network().then((n) => setSsid(n ? n.ssid ?? `rede ${n.address}` : null)); return () => { abort.on = true } }, [])
  const start = () => { setRun('on'); setFound([]); abort.on = false; void attempt(async () => discover(app.platform, { consent: true, ms: app.house ? 1800 : 5000, aborted: () => abort.on, onFound: (f) => setFound((l) => [...l.filter((x) => x.key !== f.key), f]), onProbe: (id, s) => setSt((o) => ({ ...o, [id]: s })) })).then(() => setRun('done')) }
  const known = (f: Found) => app.devices.list().some((d) => (d.link.type === 'daikin' && d.link.host === f.ip) || (d.link.type === 'gree' && d.link.mac === f.mac)) || [...app.devices.emitters.values()].some((e) => (f.mac && e.mac === f.mac) || (e.type === f.adapter && e.host && e.host === f.ip) || (e.bleId && e.bleId === f.data.bleId))
  const use = (f: Found) => attempt(async () => {
    if (f.adapter === 'homeassistant') { location.hash = 'home-assistant'; return }
    if (f.adapter === 'daikin') { const c = new DaikinClient(app.platform.http!, f.ip!); await c.basicInfo(); setFin({ brand: 'Daikin', model: 'Wi-Fi', layout: 'daikin', caps: await c.capabilities().catch(() => DAIKIN_CAPS), link: { type: 'daikin', host: f.ip! }, name: f.name === 'Daikin' ? '' : `Ar ${f.name}` }); return }
    if (f.adapter === 'gree') { setFin({ brand: f.manufacturer, model: 'Wi-Fi', layout: 'gree', caps: GREE_CAPS, link: { type: 'gree', host: f.ip!, port: f.data.port, mac: f.mac! }, name: f.name }); return }
    setPick(f)
  })
  const icon = (f: Found) => (f.connection === 'Bluetooth' ? 'bluetooth' : f.kind === 'emitter' ? 'ir' : f.kind === 'hub' ? 'hub' : f.kind === 'ac' ? 'house' : 'question')
  return (
    <Page title="Procurar aparelhos" back="adicionar">
      <p class="lead">{ssid ? `Rede: ${ssid}. ` : ''}O aplicativo pergunta à rede quem responde. Nem todo ar com Wi-Fi aceita ser achado ou controlado localmente; muitos só funcionam pela nuvem do fabricante.</p>
      <div class="acts"><button type="button" class="btn" disabled={run === 'on'} onClick={start}><Icon n="search" size={20} />{run === 'on' ? 'Procurando' : run === 'ask' ? 'Autorizar e procurar' : 'Procurar de novo'}</button></div>
      {run !== 'ask' && <ul class="probes">{[...probes.map((p) => [p.id, p.label]), ['ble', 'Pontes por Bluetooth']].filter(([id]) => st[id]).map(([id, x]) => <li class={st[id]}><Icon n={st[id] === 'done' ? 'check' : st[id] === 'error' ? 'alert' : 'refresh'} size={18} />{x}</li>)}</ul>}
      <div class="list">{found.map((f) => <div class="row" key={f.key}><Icon n={icon(f)} /><div class="row-t"><b>{f.name}</b><small>{[f.manufacturer, f.ip, f.connection, `via ${f.via}`].filter(Boolean).join(', ')}</small><small>{f.hint}</small></div>{known(f) ? <span class="tag">Já cadastrado</span> : f.adapter ? <button type="button" class="btn" onClick={() => use(f)}>{f.kind === 'emitter' ? 'Cadastrar' : f.kind === 'hub' ? 'Conectar' : 'Testar e adicionar'}</button> : <span class="tag">Sem controle local</span>}</div>)}</div>
      {run === 'done' && !found.length && <div class="empty"><p>Nada respondeu. Confira se o celular está na mesma rede Wi-Fi dos aparelhos.</p></div>}
      {pick && <Sheet title={pick.name} onClose={() => setPick(null)}><EmitterForm preset={{ type: pick.adapter as any, name: pick.name, host: pick.ip ?? undefined, port: pick.data.port, mac: pick.mac, devType: pick.data.type, model: pick.data.model, bleId: pick.data.bleId }} onDone={(e) => { setPick(null); toast(`${e.name} pronto. Agora escolha a marca do ar.`, 'info', { label: 'Escolher', run: () => { location.hash = 'modelo' } }) }} /></Sheet>}
      {fin && <Finish draft={fin} onCancel={() => setFin(null)} />}
    </Page>
  )
}

/** Conexão com o Home Assistant, lista de aparelhos e associação. */
export function HomeAssistantScreen() {
  void rev.value
  const online = haStatus.value === 'online', [list, setList] = useState<HaClimate[]>([]), [fin, setFin] = useState<Draft | null>(null), [assoc, setAssoc] = useState<HaClimate | null>(null)
  useEffect(() => { if (online) void app.devices.ha!.climates().then(setList).catch(() => {}); else setList([]) }, [online])
  const h = app.devices.ha, linked = (id: string) => app.devices.list().find((d) => d.link.type === 'ha' && d.link.entityId === id)
  const link = (deviceId: string, c: HaClimate) => attempt(async () => { const d = app.devices.devices.get(deviceId)!; await app.devices.updateDevice(deviceId, { link: { type: 'ha', entityId: c.entity.entity_id }, fallback: d.link.type === 'ha' ? d.fallback : d.link, caps: haCaps(c.entity, h!.fahrenheit) }); toast(`${d.name} agora usa o Home Assistant${d.link.type === 'ha' ? '' : ', com o canal anterior de reserva'}`); setAssoc(null) })
  const free = app.devices.list().filter((d) => d.link.type !== 'ha'), tips = online ? suggestLinks(free, list.filter((c) => !linked(c.entity.entity_id))) : []
  return (
    <Page title="Home Assistant" back="ajustes">
      <HaForm />
      {online && <>
        {tips.length > 0 && <><h2>Parecem ser o mesmo aparelho</h2><div class="list">{tips.map((t) => <div class="row"><Icon n="hub" /><div class="row-t"><b>{t.device.name} e {t.climate.name}</b><small>{t.climate.entity.entity_id}</small></div><button type="button" class="btn" onClick={() => link(t.device.id, t.climate)}>Associar</button></div>)}</div></>}
        <h2>{list.length} {list.length === 1 ? 'aparelho de clima' : 'aparelhos de clima'}</h2>
        <div class="list">{list.map((c) => { const e = h!.entities.get(c.entity.entity_id) ?? c.entity, r = haState(e, h!.fahrenheit), d = linked(e.entity_id); return (
          <div class="row"><Icon n="hub" /><div class="row-t"><b>{c.name}</b><small>{[c.area, c.manufacturer, c.model].filter(Boolean).join(', ')}</small><small>{r.confidence === 'unknown' ? 'Indisponível' : r.state.power ? `${MODE_NAME[r.state.mode]}, ${fmtTemp(r.state.temp)}` : 'Desligado'}{r.state.roomTemp !== null ? `, ambiente ${fmtTemp(r.state.roomTemp)}` : ''}{r.confidence === 'estimated' ? ' (sem retorno do aparelho)' : ''}</small></div>
            {d ? <a class="btn quiet" href={`#ar-${d.id}`} aria-label={`Abrir ${d.name}`}>Abrir</a> : <><button type="button" class="btn quiet" disabled={!free.length} onClick={() => setAssoc(c)}>Associar</button><button type="button" class="btn" onClick={() => setFin({ brand: c.manufacturer ?? 'Home Assistant', model: c.model ?? '', layout: app.catalog.models.find((m) => m.brand === c.manufacturer)?.layout ?? 'universal', caps: haCaps(e, h!.fahrenheit), link: { type: 'ha', entityId: e.entity_id }, name: c.name, room: c.area ?? '' })}>Adicionar</button></>}</div>) })}</div>
      </>}
      {assoc && <Sheet title={`Associar ${assoc.name}`} onClose={() => setAssoc(null)}><p>O aparelho escolhido passa a ser comandado pelo Home Assistant. O canal atual fica de reserva.</p><div class="list">{free.map((d) => <Go title={d.name} note={[d.room, d.brand].filter(Boolean).join(', ')} onClick={() => link(d.id, assoc)} />)}</div></Sheet>}
      {fin && <Finish draft={fin} onCancel={() => setFin(null)} />}
    </Page>
  )
}
const HA_TEXT = { offline: 'Desconectado', connecting: 'Conectando', online: 'Conectado', auth_failed: 'O token foi recusado' }
function HaForm() {
  const saved = settings.value.haUrl, st = haStatus.value, [url, setUrl] = useState(saved || ''), [token, setToken] = useState(''), [busy, set] = useState(false), h = app.devices.ha
  const go = async (e: Event) => { e.preventDefault(); set(true); await attempt(async () => {
    const secure = url.trim().startsWith('https'); if (!secure && !/^(https?:\/\/)?(localhost|[\w-]+\.local|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|\[?f[cd])/i.test(url.trim())) throw new Error('Fora da rede da casa, use um endereço https para o token não trafegar aberto')
    await app.platform.secrets.set('ha:token', token.trim()); const c = await connectHa(url)
    try { await c.ready() } catch (err) { await forgetHa(); throw err }
    await saveSettings({ haUrl: url.trim() }); setToken(''); toast(`Conectado ao Home Assistant ${c.version}`)
  }); set(false) }
  if (saved) return <div class="row"><Icon n="hub" /><div class="row-t"><b>{HA_TEXT[st]}{st === 'online' && h?.version ? `, versão ${h.version}` : ''}</b><small>{saved}</small>{h?.error && st !== 'online' && <small class="bad">{h.error}. Nova tentativa automática.</small>}</div><Sure class="btn quiet" ask="Desconectar e apagar o token?" onYes={() => attempt(forgetHa)}>Desconectar</Sure></div>
  return <form class="form" onSubmit={go}>
    <Field label="Endereço do servidor"><input id="ha-url" required placeholder="http://homeassistant.local:8123" autocapitalize="none" value={url} onInput={(e) => setUrl(e.currentTarget.value)} /></Field>
    <Field label="Token de acesso de longa duração" note="No Home Assistant: seu perfil, Segurança, Tokens de acesso de longa duração. Fica no cofre e nunca aparece de novo."><input id="ha-token" type="password" autocomplete="off" required value={token} onInput={(e) => setToken(e.currentTarget.value)} /></Field>
    <div class="acts">{app.mode === 'sim' && <button type="button" class="btn quiet" onClick={() => { setUrl(SIM_HA_URL); setToken(SIM_HA_TOKEN) }}>Usar o da casa virtual</button>}<button class="btn" disabled={busy}>{busy ? 'Conectando' : 'Conectar'}</button></div></form>
}
