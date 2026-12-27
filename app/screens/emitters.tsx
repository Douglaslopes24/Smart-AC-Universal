import { useState } from 'preact/hooks'
import { helloPacket, parseHello } from '../../core/emitters/broadlink.ts'
import type { EmitterConfig, EmitterType } from '../../core/emitters/types.ts'
import { udpRequest } from '../../core/util/udp.ts'
import { app, attempt, phoneIr, rev, toast } from '../app.ts'
import { Icon } from '../ui/icons.tsx'
import { Field, Go, Page, Sheet, Sure } from '../ui/kit.tsx'

export const TYPE_NAME: Record<EmitterType, string> = { phone: 'Infravermelho do celular', broadlink: 'Broadlink', esp32: 'Ponte ESP32 por Wi-Fi', 'esp32-ble': 'Ponte ESP32 por Bluetooth', tasmota: 'Tasmota IR' }
const noLan = () => !app.platform.udp && !app.platform.http

/** Cadastra um emissor digitando o endereço. */
export function EmitterForm({ onDone, preset }: { onDone: (e: EmitterConfig) => void; preset?: Partial<EmitterConfig> }) {
  const [type, setType] = useState<EmitterType>(preset?.type ?? 'broadlink'), [host, setHost] = useState(preset?.host ?? ''), [name, setName] = useState(preset?.name ?? ''), [pass, setPass] = useState(''), [busy, set] = useState(false)
  const phone = phoneIr.value
  const save = async (e: Event) => {
    e.preventDefault(); set(true)
    await attempt(async () => {
      const base = { type, name: name.trim() || preset?.name || TYPE_NAME[type], canLearn: type !== 'phone' && type !== 'tasmota' }
      let cfg: Omit<EmitterConfig, 'id'> = { ...preset, ...base }
      if (type === 'phone') { if (!(await app.platform.ir?.info())?.available) throw new Error('Este dispositivo não tem emissor infravermelho') }
      else if (type === 'broadlink' && !preset?.mac) {
        if (!app.platform.udp) throw new Error('O navegador não acessa o Broadlink. Use o aplicativo Android.')
        const b = await udpRequest(app.platform.udp, helloPacket(), host.trim(), 80, (m) => parseHello(m) ?? undefined)
        if (b.locked) throw new Error('O Broadlink está bloqueado. No aplicativo dele, desligue "Bloquear dispositivo".')
        cfg = { ...cfg, host: b.host, mac: b.mac, devType: b.type, model: b.model, name: name.trim() || b.name || b.model }
      } else if (type !== 'esp32-ble') cfg = { ...cfg, host: host.trim() || preset?.host }
      const saved = await app.devices.saveEmitter(cfg, pass || undefined)
      try { toast(await (await app.devices.getEmitter(saved.id)).test()) } catch (err) { await app.devices.removeEmitter(saved.id); throw err }
      onDone(saved)
    })
    set(false)
  }
  const askPass = ['esp32', 'esp32-ble', 'tasmota'].includes(type)
  return (
    <form onSubmit={save} class="form">
      {!preset?.type && <Field label="Tipo"><select id="em-tipo" value={type} onChange={(e) => setType(e.currentTarget.value as EmitterType)}>{(['broadlink', 'esp32', 'tasmota', 'phone'] as const).map((t) => <option value={t} disabled={t === 'phone' && !phone}>{TYPE_NAME[t]}{t === 'phone' && !phone ? ' (este não tem)' : ''}</option>)}</select></Field>}
      {type !== 'phone' && type !== 'esp32-ble' && <Field label="Endereço IP" note={type === 'broadlink' ? 'O emissor precisa já estar na mesma rede Wi-Fi.' : undefined}><input id="em-ip" required inputMode="decimal" placeholder="192.168.0.50" value={host} onInput={(e) => setHost(e.currentTarget.value)} /></Field>}
      {askPass && <Field label={type === 'tasmota' ? 'Senha da Tasmota, se houver' : 'Senha da ponte'} note={app.mode === 'sim' && type !== 'tasmota' ? 'Na casa virtual, a senha é casa-virtual.' : 'Fica guardada no cofre do aplicativo.'}><input id="em-senha" type="password" autocomplete="off" required={type !== 'tasmota'} value={pass} onInput={(e) => setPass(e.currentTarget.value)} /></Field>}
      <Field label="Nome"><input id="em-nome" maxLength={40} placeholder="Emissor da sala" value={name} onInput={(e) => setName(e.currentTarget.value)} /></Field>
      <button class="btn" disabled={busy}>{busy ? 'Testando' : 'Testar e salvar'}</button>
    </form>
  )
}
export function Emitters() {
  void rev.value
  const [add, setAdd] = useState(false), list = [...app.devices.emitters.values()]
  return (
    <Page title="Emissores" back="ajustes" action={<button type="button" class="btn" onClick={() => setAdd(true)}><Icon n="plus" size={20} />Adicionar</button>}>
      <p class="lead">O emissor é quem fala com o ar por infravermelho. {noLan() ? 'O navegador não alcança emissores da rede; use o aplicativo Android.' : 'Ele precisa ter visão direta do aparelho.'}</p>
      <PhoneNote />
      {list.length === 0 && <div class="empty"><Icon n="ir" size={40} /><p>Nenhum emissor cadastrado.</p></div>}
      <div class="list">{list.map((e) => { const used = app.devices.list().filter((d) => d.link.type === 'ir' && d.link.emitterId === e.id); return (
        <div class="row" key={e.id}><Icon n={e.type === 'esp32-ble' ? 'bluetooth' : 'ir'} /><div class="row-t"><b>{e.name}</b><small>{e.model ?? TYPE_NAME[e.type]}{e.host ? `, ${e.host}` : ''}. {used.length ? `Usado por ${used.map((d) => d.name).join(', ')}` : 'Sem aparelhos'}</small></div>
          <button type="button" class="btn quiet" onClick={() => attempt(async () => toast(await (await app.devices.getEmitter(e.id)).test()))}>Testar</button>{!used.length && <Sure class="btn quiet" ask="Remover?" onYes={() => attempt(() => app.devices.removeEmitter(e.id))}>Remover</Sure>}</div>) })}</div>
      <Go icon="search" title="Procurar emissores na rede" href="#buscar" />
      {add && <Sheet title="Novo emissor" onClose={() => setAdd(false)}><EmitterForm onDone={() => setAdd(false)} /></Sheet>}
    </Page>
  )
}
/** Diz, sem rodeio, se este celular serve de controle por infravermelho. */
export function PhoneNote() {
  if (app.platform.kind === 'web' || phoneIr.value === null) return null
  return <p class="phone"><Icon n={phoneIr.value ? 'confirmed' : 'question'} size={20} />{phoneIr.value ? 'Este celular tem infravermelho: controla o ar sem acessório. Aponte o topo dele para o aparelho.' : 'Este celular não tem infravermelho. Use um emissor Broadlink, ESP32 ou Tasmota.'}</p>
}
/** Escolha de emissor nos passos de cadastro. */
export function PickEmitter({ value, onChange, learn }: { value: string; onChange: (id: string) => void; learn?: boolean }) {
  void rev.value
  const [add, setAdd] = useState(false), list = [...app.devices.emitters.values()].filter((e) => !learn || e.canLearn)
  return <>
    <div class="list" role="radiogroup" aria-label="Emissor">{list.map((e) => <button type="button" role="radio" aria-checked={e.id === value} class="row go" onClick={() => onChange(e.id)}><Icon n={e.type === 'esp32-ble' ? 'bluetooth' : 'ir'} /><span class="row-t"><b>{e.name}</b><small>{e.type === 'phone' ? 'Aponte o topo do celular para o ar' : e.model ?? TYPE_NAME[e.type]}</small></span><i class="radio" /></button>)}</div>
    {!list.length && <p>{learn ? 'Nenhum emissor cadastrado consegue captar sinais. O celular só emite; use um Broadlink ou a ponte ESP32.' : 'Nenhum emissor cadastrado ainda.'}</p>}
    <div class="chips"><button type="button" class="btn quiet" onClick={() => setAdd(true)}><Icon n="plus" size={20} />Cadastrar pelo endereço</button><a class="btn quiet" href="#buscar"><Icon n="search" size={20} />Procurar na rede</a></div>
    {add && <Sheet title="Novo emissor" onClose={() => setAdd(false)}><EmitterForm onDone={(e) => { setAdd(false); onChange(e.id) }} /></Sheet>}
  </>
}
