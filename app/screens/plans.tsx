import { useEffect, useState } from 'preact/hooks'
import type { Automation, Trigger } from '../../core/automation/automation.ts'
import { History, type HistoryEntry } from '../../core/history/history.ts'
import { FAN_NAME, fmtTemp, MODE_NAME } from '../../core/state/describe.ts'
import type { AcState, Fan, Mode } from '../../core/state/types.ts'
import { app, attempt, autoRev, historyRev, rev, toast } from '../app.ts'
import { Icon } from '../ui/icons.tsx'
import { Field, Page, Sheet, Sure, Switch, when } from '../ui/kit.tsx'
import { patchText, Stepper } from './control.tsx'
import { ExportSheet } from './settings.tsx'

const DAYS = ['D', 'S', 'T', 'Q', 'Q', 'S', 'S'], DAY_NAME = ['domingo', 'segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado']
const daysText = (d: number[]) => d.length === 7 ? 'todos os dias' : [1, 2, 3, 4, 5].every((x) => d.includes(x)) && d.length === 5 ? 'dias úteis' : d.length === 2 && d.includes(0) && d.includes(6) ? 'fim de semana' : [...d].sort().map((x) => DAY_NAME[x].slice(0, 3)).join(', ')
export const triggerText = (t: Trigger) => t.type === 'once' ? when(t.at) : `${t.time}, ${daysText(t.days)}`

export function AutomationsScreen() {
  void autoRev.value; void rev.value
  const [edit, setEdit] = useState<Partial<Automation> | null>(null), list = app.automations.list(), has = app.devices.list().length > 0, a = app.platform.alarms
  return (
    <Page title="Automações" action={<button type="button" class="btn" disabled={!has} onClick={() => setEdit({})}><Icon n="plus" size={20} />Nova</button>}>
      <p class="lead">{!a ? 'Nesta página, as automações só rodam enquanto ela estiver aberta. No Android, rodam com o aplicativo fechado, sem internet.' : app.automations.exact === false ? 'O sistema não liberou alarmes exatos: os horários podem atrasar alguns minutos. Libere em Configurações do Android, Alarmes e lembretes.' : 'Rodam no próprio celular, sem internet. Se ele estiver desligado no horário, o comando não sai.'}</p>
      {!list.length && <div class="empty"><Icon n="clock" size={40} /><p>{has ? 'Nenhuma automação. Exemplos: desligar às 23h30, aquecer às 6h nos dias úteis, entrar em eco às 14h.' : 'Adicione um aparelho para criar automações.'}</p></div>}
      <div class="list">{list.map((x) => <div class="row" key={x.id}><Icon n={x.action.power === false ? 'power' : x.action.mode ?? 'clock'} /><button type="button" class="row-t link" onClick={() => setEdit(x)}><b>{x.name}</b><small>{app.devices.devices.get(x.deviceId)?.name ?? 'Aparelho removido'}: {patchText(x.action)}</small><small>{triggerText(x.trigger)}{x.lastResult ? `. Última vez: ${x.lastResult.toLowerCase()}` : ''}</small></button><Switch on={x.enabled} label={`Ativar ${x.name}`} onChange={(v) => attempt(() => app.automations.save({ ...x, enabled: v }))} /></div>)}</div>
      {edit && <Editor a={edit} close={() => setEdit(null)} />}
    </Page>
  )
}
const local = (t: number) => { const d = new Date(t); return new Date(t - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16) }
function Editor({ a, close }: { a: Partial<Automation>; close: () => void }) {
  const devs = app.devices.list(), [dev, setDev] = useState(a.deviceId ?? devs[0].id), [kind, setKind] = useState<Trigger['type']>(a.trigger?.type ?? 'weekly'), [time, setTime] = useState(a.trigger?.type === 'weekly' ? a.trigger.time : '22:30'), [days, setDays] = useState(a.trigger?.type === 'weekly' ? a.trigger.days : [1, 2, 3, 4, 5]), [at, setAt] = useState(local(a.trigger?.type === 'once' ? a.trigger.at : Date.now() + 3600000))
  const [act, setAct] = useState<Partial<AcState>>(a.action ?? { power: false }), d = app.devices.devices.get(dev) ?? devs[0], kindOf = act.power === false ? 'off' : act.power ? 'on' : 'set', [name, setName] = useState(a.name ?? '')
  const byPhone = d.link.type === 'ir' && app.devices.emitters.get(d.link.emitterId)?.type === 'phone'
  const save = (e: Event) => { e.preventDefault(); void attempt(async () => {
    const trigger: Trigger = kind === 'once' ? { type: 'once', at: new Date(at).getTime() } : { type: 'weekly', days, time }
    if (kindOf === 'set' && Object.keys(act).length === 0) throw new Error('Escolha o que mudar')
    const r = await app.automations.save({ ...(a.id ? { id: a.id } : {}), name: name.trim() || `${patchText(act)}`, deviceId: d.id, enabled: true, trigger, action: act }); toast(`Próxima vez: ${when(app.automations.list().find((x) => x.id === r.id)!.next!)}`); close()
  }) }
  const put = (p: Partial<AcState>) => setAct((o) => { const n: any = { ...o, ...p }; for (const k of Object.keys(n)) if (n[k] === undefined) delete n[k]; return n })
  return (
    <Sheet title={a.id ? 'Editar automação' : 'Nova automação'} onClose={close}>
      <form class="form" onSubmit={save}>
        <Field label="Aparelho"><select id="au-aparelho" value={d.id} onChange={(e) => { setDev(e.currentTarget.value); setAct({ power: act.power }) }}>{devs.map((x) => <option value={x.id}>{x.name}</option>)}</select></Field>
        <div class="seg">{([['off', 'Desligar', { power: false }], ['on', 'Ligar', { power: true, mode: 'cool' as Mode, temp: 23 }], ['set', 'Só ajustar', {}]] as const).map(([k, t, p]) => <button type="button" aria-pressed={kindOf === k} onClick={() => setAct(p)}>{t}</button>)}</div>
        {kindOf !== 'off' && <>
          <Field label="Modo"><select id="au-modo" value={act.mode ?? ''} onChange={(e) => put({ mode: (e.currentTarget.value || undefined) as Mode })}><option value="">Manter</option>{d.caps.modes.map((m) => <option value={m}>{MODE_NAME[m]}</option>)}</select></Field>
          <div class="field"><span>Temperatura</span>{act.temp === undefined ? <button type="button" class="btn quiet" onClick={() => put({ temp: 23 })}>Definir temperatura</button> : <div class="inline"><Stepper value={act.temp} caps={d.caps.temp} onChange={(temp) => put({ temp })} /><button type="button" class="btn quiet" onClick={() => put({ temp: undefined })}>Manter a atual</button></div>}</div>
          {d.caps.fans.length > 1 && <Field label="Ventilação"><select id="au-vento" value={act.fan ?? ''} onChange={(e) => put({ fan: (e.currentTarget.value || undefined) as Fan })}><option value="">Manter</option>{d.caps.fans.map((f) => <option value={f}>{FAN_NAME[f]}</option>)}</select></Field>}
          {d.caps.features.includes('eco') && <div class="row"><Icon n="eco" /><div class="row-t"><b>Modo econômico</b></div><Switch on={!!act.eco} label="Modo econômico" onChange={(v) => put({ eco: v || undefined })} /></div>}
          {kindOf === 'set' && <p class="dim">Se o aparelho estiver desligado no horário, ele continua desligado.</p>}
        </>}
        <div class="seg"><button type="button" aria-pressed={kind === 'weekly'} onClick={() => setKind('weekly')}>Toda semana</button><button type="button" aria-pressed={kind === 'once'} onClick={() => setKind('once')}>Uma vez</button></div>
        {kind === 'weekly' ? <><Field label="Horário"><input id="au-hora" type="time" required value={time} onInput={(e) => setTime(e.currentTarget.value)} /></Field><div class="days" role="group" aria-label="Dias da semana">{DAYS.map((x, i) => <button type="button" aria-label={DAY_NAME[i]} aria-pressed={days.includes(i)} onClick={() => setDays(days.includes(i) ? days.filter((y) => y !== i) : [...days, i])}>{x}</button>)}</div></>
          : <Field label="Data e horário"><input id="au-data" type="datetime-local" required value={at} onInput={(e) => setAt(e.currentTarget.value)} /></Field>}
        {byPhone && <p class="dim">Este ar usa o infravermelho do celular: no horário, o celular precisa estar perto e apontado para ele.</p>}
        <Field label="Nome, se quiser"><input id="au-nome" maxLength={50} placeholder={patchText(act)} value={name} onInput={(e) => setName(e.currentTarget.value)} /></Field>
        <div class="acts">{a.id && <Sure ask="Apagar?" class="btn quiet" onYes={() => attempt(async () => { await app.automations.remove(a.id!); close() })}>Apagar</Sure>}{a.id && <button type="button" class="btn quiet" onClick={() => attempt(async () => { toast(`Teste: ${await app.automations.test(a.id!)}`) })}>Executar agora</button>}<button class="btn">Salvar</button></div>
      </form>
    </Sheet>
  )
}

export function HistoryScreen() {
  void historyRev.value
  const [list, set] = useState<HistoryEntry[] | null>(null), [dev, setDev] = useState(''), [only, setOnly] = useState(false), [n, setN] = useState(60), [exp, setExp] = useState(false)
  useEffect(() => { void app.devices.history.list(dev ? { deviceId: dev } : {}).then(set) }, [historyRev.value, dev])
  const shown = (list ?? []).filter((e) => !only || e.result === 'failed'), days = new Map<string, HistoryEntry[]>()
  for (const e of shown.slice(0, n)) { const k = new Date(e.at).toLocaleDateString('pt-BR', { weekday: 'long', day: 'numeric', month: 'long' }); days.set(k, [...(days.get(k) ?? []), e]) }
  const devs = [...new Map((list ?? []).map((e) => [e.deviceId, e.deviceName])), ...app.devices.list().map((d) => [d.id, d.name] as const)]
  return (
    <Page title="Histórico" action={shown.length ? <button type="button" class="btn quiet" onClick={() => setExp(true)}>Exportar</button> : undefined}>
      <div class="filters"><select aria-label="Aparelho" value={dev} onChange={(e) => setDev(e.currentTarget.value)}><option value="">Todos os aparelhos</option>{[...new Map(devs)].map(([id, x]) => <option value={id}>{x}</option>)}</select><label class="check"><input type="checkbox" checked={only} onChange={(e) => setOnly(e.currentTarget.checked)} />Só falhas</label></div>
      {list && !shown.length && <div class="empty"><Icon n="history" size={40} /><p>{only ? 'Nenhuma falha registrada.' : 'Os comandos enviados aparecem aqui, com o resultado e se houve confirmação.'}</p></div>}
      {[...days].map(([day, es]) => <section class="day"><h2>{day}</h2><ol>{es.map((e) => <li key={e.id} class={e.result}>
        <time>{new Date(e.at).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}</time>
        <div><b>{e.command}</b><small>{e.deviceName}{e.origin === 'automation' ? ', por automação' : ''}</small>{e.error && <small class="bad">{e.error}</small>}</div>
        <span class="temps">{e.tempBefore !== null || e.tempAfter !== null ? <>{e.tempBefore !== null ? fmtTemp(e.tempBefore) : 'desl.'} <Icon n="next" size={14} /> {e.tempAfter !== null ? fmtTemp(e.tempAfter) : 'desl.'}</> : ''}</span>
        <span class="res"><Icon n={e.result === 'failed' ? 'alert' : e.confirmation === 'confirmed' ? 'confirmed' : 'estimate'} size={18} />{e.result === 'failed' ? 'Falhou' : e.confirmation === 'confirmed' ? 'Confirmado' : 'Sem confirmação'}<small>{e.channel}</small></span>
      </li>)}</ol></section>)}
      <div class="acts">{shown.length > n && <button type="button" class="btn quiet" onClick={() => setN(n + 100)}>Mostrar mais</button>}{!!list?.length && <Sure class="btn quiet" ask="Apagar todo o histórico?" onYes={() => attempt(() => app.devices.history.clear())}>Limpar histórico</Sure>}</div>
      {exp && <ExportSheet name="historico-smart-ac.csv" type="text/csv" text={History.csv(shown)} close={() => setExp(false)} />}
    </Page>
  )
}
