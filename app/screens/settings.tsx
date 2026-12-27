import { useEffect, useState } from 'preact/hooks'
import type { ButtonKey } from '../../core/catalog/layout.ts'
import { arrange, isSecondary } from '../../core/catalog/layout.ts'
import { validateCaps } from '../../core/catalog/catalog.ts'
import type { Device, Link } from '../../core/devices/types.ts'
import { DeviceManager } from '../../core/devices/manager.ts'
import type { AcState } from '../../core/state/types.ts'
import { APK_URL, app, attempt, boot, canBeReal, checkUpdate, getText, haStatus, layoutOf, newVersion, REPO_URL, rev, saveFile, saveSettings, settings, switchMode, toast, VERSION, type Theme } from '../app.ts'
import { Icon } from '../ui/icons.tsx'
import { Field, Go, Page, Row, Segmented, Sheet, Sure, Switch } from '../ui/kit.tsx'
import { NAMES } from '../ui/remote.tsx'
import { patchText, Stepper } from './control.tsx'
import { PickEmitter } from './emitters.tsx'

const framed = () => { try { return self !== top } catch { return true } }
export function ExportSheet({ name, type, text, close }: { name: string; type: string; text: string; close: () => void }) {
  const [done, set] = useState(false)
  return <Sheet title={name} onClose={close}><textarea class="dump" readonly aria-label={name} value={text.slice(0, 20000)} /><div class="acts"><button type="button" class="btn quiet" onClick={() => attempt(async () => { await navigator.clipboard.writeText(text); set(true) })}><Icon n={done ? 'check' : 'copy'} size={20} />{done ? 'Copiado' : 'Copiar'}</button>{!framed() && <button type="button" class="btn" onClick={() => attempt(() => saveFile(name, type, text))}>Salvar arquivo</button>}</div></Sheet>
}

export function SettingsScreen() {
  void rev.value
  const s = settings.value, HA = { offline: 'Desconectado', connecting: 'Conectando', online: 'Conectado', auth_failed: 'Token recusado' }[haStatus.value]
  return (
    <Page title="Ajustes">
      <h2>Conexões</h2><div class="list">
        <Go icon="ir" title="Emissores" note={`${app.devices.emitters.size} cadastrados`} href="#emissores" /><Go icon="hub" title="Home Assistant" note={s.haUrl ? HA : 'Não configurado'} href="#home-assistant" />
        {app.house && <Go icon="house" title="Casa virtual" note="Aparelhos simulados, falhas e controles originais" href="#simulador" />}</div>
      <h2>Aparência</h2>
      <Segmented<Theme> label="Tema" value={s.theme} onChange={(theme) => saveSettings({ theme })} options={[{ id: 'dark', text: 'Escuro' }, { id: 'light', text: 'Claro' }, { id: 'system', text: 'Automático' }]} />
      {'vibrate' in navigator && <Row title="Vibrar ao tocar"><Switch label="Vibrar ao tocar" on={s.vibrate} onChange={(vibrate) => saveSettings({ vibrate })} /></Row>}
      <h2>Dados</h2><div class="list">
        <Go icon="refresh" title="Base de modelos" note={`Versão ${app.catalog.version}, ${app.catalog.models.length} modelos`} href="#base" /><Go icon="copy" title="Cópia de segurança" note="Exportar e restaurar aparelhos e automações" href="#copia" /></div>
      <h2>Modo de uso</h2>
      <Row icon={app.mode === 'sim' ? 'house' : 'wifi'} title={app.mode === 'sim' ? 'Casa virtual' : app.platform.label} note={app.mode === 'sim' ? 'Tudo aqui é simulado. Nenhum comando sai para aparelhos de verdade.' : app.platform.kind === 'android' ? 'Comandos vão para aparelhos de verdade.' : 'No navegador, só o Home Assistant funciona. Infravermelho e rede local pedem o aplicativo Android.'}><button type="button" class="btn quiet" onClick={() => switchMode(app.mode === 'sim' ? 'real' : 'sim')}>{app.mode === 'sim' ? (canBeReal() ? 'Usar de verdade' : 'Usar só com Home Assistant') : 'Abrir casa virtual'}</button></Row>
      <h2>Aplicativo</h2><div class="list">
        {app.platform.kind === 'android' ? <Row icon="download" title={newVersion.value ? `Versão ${newVersion.value} disponível` : `Versão ${VERSION}`} note={newVersion.value ? `Você usa a ${VERSION}. A nova instala por cima, sem perder nada.` : 'Atualiza pelo GitHub, instalando por cima'}>{newVersion.value ? <a class="btn" href={APK_URL}>Baixar</a> : <button type="button" class="btn quiet" onClick={() => attempt(async () => { if (!(await checkUpdate())) toast('Você já tem a versão mais nova') })}>Verificar</button>}</Row>
          : <Go icon="download" title="Instalar no Android" note="Para usar o infravermelho do celular e a rede da casa" href="#instalar" />}
        {app.platform.kind === 'android' && <Row title="Avisar quando sair versão nova" note="Consulta o GitHub uma vez por dia"><Switch label="Avisar quando sair versão nova" on={s.updates} onChange={(updates) => saveSettings({ updates })} /></Row>}
        <Row icon="confirmed" title="Cofre de senhas" note={app.platform.secrets.level} />
        <Go icon="question" title="Sobre e licenças" href="#sobre" /></div>
    </Page>
  )
}
export function CatalogScreen() {
  void rev.value
  const [url, setUrl] = useState(settings.value.catalogUrl), [busy, set] = useState(false)
  const check = async () => { set(true); await attempt(async () => { await saveSettings({ catalogUrl: url }); const r = await app.catalog.update(url, getText); if (r) await boot(app.mode); toast(r ? `Base atualizada para ${r.version}, com ${r.models} modelos` : 'A base já está em dia') }); set(false) }
  const file = (e: Event) => attempt(async () => { const f = (e.currentTarget as HTMLInputElement).files?.[0]; if (!f) return; const r = await app.catalog.install(await f.text()); await boot(app.mode); toast(`${r.models} modelos instalados`) })
  const ev = { documented: 'citados na documentação dos protocolos', captured: 'conferidos com sinais reais', codes: 'com sinais gravados do original', user: 'adicionados por você' } as const
  return (
    <Page title="Base de modelos" back="ajustes">
      <p class="lead">{app.catalog.models.length} modelos de {app.catalog.brands().length} marcas. Versão {app.catalog.version}.</p>
      <dl class="facts">{Object.entries(ev).map(([k, t]) => { const n = app.catalog.models.filter((m) => m.evidence === k).length; return n ? <><dt>{n}</dt><dd>{t}</dd></> : null })}</dl>
      <h2>Atualizar</h2><Field label="Endereço da atualização" note="Só por https. O arquivo é recusado se a soma SHA-256 não conferir."><input id="base-url" type="url" value={url} onInput={(e) => setUrl(e.currentTarget.value)} /></Field>
      <div class="acts"><button type="button" class="btn" disabled={busy} onClick={check}>{busy ? 'Verificando' : 'Verificar atualização'}</button><label class="btn quiet">Instalar de um arquivo<input class="hide" type="file" accept=".json,application/json" onChange={file} /></label></div>
    </Page>
  )
}
export function BackupScreen() {
  const [text, set] = useState<string | null>(null)
  const make = () => attempt(async () => { const t: Record<string, unknown> = {}; for (const k of ['devices', 'emitters', 'automations', 'learned'] as const) t[k] = await app.store.all(k); t.models = await app.store.get('catalog', 'user'); set(JSON.stringify({ app: 'smart-ac', version: 1, at: new Date().toISOString(), ...t }, null, 1)) })
  const load = (e: Event) => attempt(async () => {
    const f = (e.currentTarget as HTMLInputElement).files?.[0]; if (!f) return
    const o = JSON.parse(await f.text()); if (o.app !== 'smart-ac' || !Array.isArray(o.devices)) throw new Error('Este arquivo não é uma cópia do Smart AC')
    for (const d of o.devices) if (typeof d.id !== 'string' || typeof d.name !== 'string' || !d.link?.type || !d.look) throw new Error('A cópia está danificada'); else validateCaps(d.caps)
    for (const k of ['devices', 'emitters', 'automations', 'learned'] as const) for (const x of o[k] ?? []) await app.store.put(k, k === 'learned' ? x.deviceId : x.id, x)
    if (Array.isArray(o.models)) for (const m of o.models) await app.catalog.addUserModel(m)
    await boot(app.mode); toast(`${o.devices.length} aparelhos restaurados. Digite de novo as senhas dos emissores e do Home Assistant.`)
  })
  return <Page title="Cópia de segurança" back="ajustes"><p class="lead">Guarda aparelhos, emissores, automações e controles aprendidos. Senhas e tokens ficam de fora de propósito.</p><div class="acts"><button type="button" class="btn" onClick={make}>Criar cópia</button><label class="btn quiet">Restaurar de um arquivo<input class="hide" type="file" accept=".json,application/json" onChange={load} /></label></div>{text && <ExportSheet name="smart-ac-copia.json" type="application/json" text={text} close={() => set(null)} />}</Page>
}
export const About = () => <Page title="Sobre" back="ajustes"><div class="prose"><p>Smart AC Universal {VERSION}. Código aberto, sem conta, sem servidor e sem coleta de dados.</p><p>As marcas citadas pertencem aos seus donos. Os desenhos dos controles são próprios, inspirados na disposição das teclas dos originais, sem logotipos.</p><h2>Licenças</h2><p>Motor de protocolos: IRremoteESP8266, de David Conran e colaboradores, LGPL 2.1. O código usado e as mudanças estão no repositório, para quem quiser recompilar.</p><p>Sinais gravados: projeto SmartIR, licença MIT. Referência dos protocolos Broadlink: python-broadlink, licença MIT.</p><p>Fonte Blinker, SIL Open Font License.</p><p><a href={REPO_URL}>Código-fonte no GitHub</a></p></div></Page>

/** Personalização de um aparelho. */
export function Customize({ id }: { id: string }) {
  void rev.value
  const d = app.devices.devices.get(id)
  if (!d) return <Page title="Aparelho não encontrado" back="inicio"><p /></Page>
  return <Custom key={id} d={d} />
}
const BODY = [null, '#f7f7f5', '#24292e', '#d9e4e8', '#e8d9cf', '#cfdccb', '#5b2b32'] as const
function Custom({ d }: { d: Device }) {
  const up = (p: Partial<Device>) => attempt(() => app.devices.updateDevice(d.id, p)), look = (p: Partial<Device['look']>) => up({ look: { ...d.look, ...p } })
  const l = layoutOf(d), keys = arrange(l, d.caps, { order: d.look.order, hidden: [] }).flat().map((c) => c.key).filter(isSecondary), live = app.devices.live(d.id)
  const move = (i: number, by: number) => { const n = [...keys]; const [x] = n.splice(i, 1); n.splice(i + by, 0, x); void look({ order: n }) }
  const [name, setName] = useState(d.name), [room, setRoom] = useState(d.room), [short, setShort] = useState(''), [em, setEm] = useState(false)
  useEffect(() => { const t = setTimeout(() => { if (name.trim() && (name !== d.name || room !== d.room)) void up({ name: name.trim(), room: room.trim() }) }, 500); return () => clearTimeout(t) }, [name, room])
  const photo = (e: Event) => attempt(async () => {
    const f = (e.currentTarget as HTMLInputElement).files?.[0]; if (!f) return
    const img = await createImageBitmap(f).catch(() => { throw new Error('Não foi possível abrir esta imagem') }), k = Math.min(1, 1280 / Math.max(img.width, img.height)), c = document.createElement('canvas')
    c.width = Math.round(img.width * k); c.height = Math.round(img.height * k); c.getContext('2d')!.drawImage(img, 0, 0, c.width, c.height)
    await app.store.put('settings', `photo:${d.id}`, c.toDataURL('image/jpeg', 0.82)); await look({ background: 'photo' })
  })
  const ir = (l: Link | undefined) => (l?.type === 'ir' ? l : null), irLink = ir(d.link) ?? ir(d.fallback)
  const save = () => attempt(async () => {
    const s = live.state, patch: Partial<AcState> = { power: true, mode: s.mode, temp: s.temp, fan: s.fan }
    for (const k of ['sleep', 'turbo', 'eco', 'quiet', 'windFree'] as const) if (s[k]) patch[k] = true
    if (!s.power) throw new Error('Ligue e ajuste o aparelho; o atalho guarda como ele está')
    await app.devices.updateDevice(d.id, { shortcuts: [...d.shortcuts, { id: Math.random().toString(36).slice(2), name: short.trim() || patchText({ mode: s.mode, temp: s.temp }), patch: patch }] }); setShort('')
  })
  return (
    <Page title="Personalizar" back={`ar-${d.id}`}>
      <div class="cols"><section>
        <h2>Aparelho</h2>
        <Field label="Nome"><input id="p-nome" maxLength={40} value={name} onInput={(e) => setName(e.currentTarget.value)} /></Field><Field label="Ambiente"><input id="p-ambiente" maxLength={30} value={room} onInput={(e) => setRoom(e.currentTarget.value)} /></Field>
        <h2>Aparência do controle</h2>
        <Segmented label="Aparência" value={d.look.skin} onChange={(skin) => look({ skin })} options={[{ id: 'modern', text: 'Moderno' }, { id: 'original', text: 'Original' }]} />
        <Field label="Desenho" note={l.note}><select id="p-desenho" value={l.id} onChange={(e) => up({ layout: e.currentTarget.value })}>{[...app.layouts.values()].map((x) => <option value={x.id}>{x.name}</option>)}</select></Field>
        <div class="field"><span>Cor do corpo</span><div class="swatches">{BODY.map((c) => <button type="button" aria-label={c ? `Cor ${c}` : 'Cor do desenho'} aria-pressed={d.look.body === c} style={{ background: c ?? l.body.color }} onClick={() => look({ body: c })}>{c === null && <Icon n="remote" size={18} />}</button>)}<label class="pick" aria-label="Outra cor"><Icon n="plus" size={18} /><input type="color" value={d.look.body ?? l.body.color} onChange={(e) => look({ body: e.currentTarget.value })} /></label></div></div>
        <div class="field"><span>Fundo</span><div class="seg"><button type="button" aria-pressed={d.look.background === 'mode'} onClick={() => look({ background: 'mode' })}>Cor do modo</button><button type="button" aria-pressed={d.look.background === 'neutral'} onClick={() => look({ background: 'neutral' })}>Neutro</button><label class={d.look.background === 'photo' ? 'on' : ''}>Foto<input class="hide" type="file" accept="image/*" onChange={photo} /></label></div></div>
        <h2>Ao ligar</h2>
        <Row title="Usar sempre a mesma temperatura" note={d.defaultTemp === null ? 'Hoje volta na última usada' : undefined}><Switch label="Temperatura padrão" on={d.defaultTemp !== null} onChange={(v) => up({ defaultTemp: v ? 23 : null })} /></Row>
        {d.defaultTemp !== null && <Stepper value={d.defaultTemp} caps={d.caps.temp} onChange={(defaultTemp) => up({ defaultTemp })} />}
        <h2>Atalhos</h2>
        <div class="list">{d.shortcuts.map((x) => <div class="row"><Icon n="star" /><div class="row-t"><b>{x.name}</b><small>{patchText(x.patch)}</small></div><button type="button" class="ic" aria-label={`Apagar ${x.name}`} onClick={() => up({ shortcuts: d.shortcuts.filter((y) => y.id !== x.id) })}><Icon n="trash" size={20} /></button></div>)}</div>
        <Field label="Criar atalho com o estado de agora"><div class="inline"><input id="p-atalho" maxLength={24} placeholder="Dormir" value={short} onInput={(e) => setShort(e.currentTarget.value)} /><button type="button" class="btn" onClick={save}>Criar</button></div></Field>
      </section><section>
        <h2>Botões</h2><p class="dim">Só aparecem funções que este modelo tem. Oculte ou mude a ordem.</p>
        <div class="list tight">{keys.map((k: ButtonKey, i) => { const off = d.look.hidden.includes(k); return <div class={`row ${off ? 'offed' : ''}`} key={k}><Icon n={k} /><div class="row-t"><b>{NAMES[k]}</b></div><button type="button" class="ic" aria-label={`Subir ${NAMES[k]}`} disabled={!i} onClick={() => move(i, -1)}><Icon n="up" size={20} /></button><button type="button" class="ic" aria-label={`Descer ${NAMES[k]}`} disabled={i === keys.length - 1} onClick={() => move(i, 1)}><Icon n="down" size={20} /></button><button type="button" class="ic" aria-pressed={!off} aria-label={off ? `Mostrar ${NAMES[k]}` : `Ocultar ${NAMES[k]}`} onClick={() => look({ hidden: off ? d.look.hidden.filter((x) => x !== k) : [...d.look.hidden, k] })}><Icon n={off ? 'eyeOff' : 'eye'} size={20} /></button></div> })}</div>
        {(d.look.order.length > 0 || d.look.hidden.length > 0) && <button type="button" class="btn quiet" onClick={() => look({ order: [], hidden: [] })}>Voltar ao desenho original</button>}
        <h2>Conexão</h2>
        <Row icon={d.link.type === 'ha' ? 'hub' : d.link.type === 'ir' ? 'ir' : 'wifi'} title={DeviceManager.linkLabel(d.link)} note={d.link.type === 'ha' ? d.link.entityId : d.link.type === 'ir' ? app.devices.emitters.get(d.link.emitterId)?.name ?? 'Emissor removido' : d.link.host}>{irLink && <button type="button" class="btn quiet" onClick={() => setEm(true)}>Trocar emissor</button>}</Row>
        {d.fallback && <Row icon="refresh" title={`Reserva: ${DeviceManager.linkLabel(d.fallback)}`} note="Usada se o canal principal falhar"><button type="button" class="btn quiet" onClick={() => up({ link: d.fallback!, fallback: undefined })}>Voltar a usar</button></Row>}
        {d.link.type !== 'ha' && <Go icon="hub" title="Associar ao Home Assistant" href="#home-assistant" />}
        <div class="acts"><Sure ask="Toque de novo para remover" onYes={() => attempt(async () => { await app.automations.removeForDevice(d.id); await app.store.remove('settings', `photo:${d.id}`); await app.devices.removeDevice(d.id); location.hash = 'inicio'; toast(`${d.name} removido`) })}>Remover aparelho</Sure></div>
      </section></div>
      {em && irLink && <Sheet title="Trocar emissor" onClose={() => setEm(false)}><PickEmitter value={irLink.emitterId} onChange={(id) => { const next = { ...irLink, emitterId: id }; void up(d.link.type === 'ir' ? { link: next } : { fallback: next }); setEm(false) }} /></Sheet>}
    </Page>
  )
}
