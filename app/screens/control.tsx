import { useEffect, useState } from 'preact/hooks'
import { DeviceManager } from '../../core/devices/manager.ts'
import type { Device } from '../../core/devices/types.ts'
import { FAN_NAME, FEATURE_NAME, fmtTemp, MODE_NAME, SWING_V_NAME } from '../../core/state/describe.ts'
import { FEATURES, type AcState, type Mode } from '../../core/state/types.ts'
import { app, attempt, autoRev, layoutOf, measure, rev, saveSettings, send, settings, toast } from '../app.ts'
import { Icon, MODE_ICON } from '../ui/icons.tsx'
import { ago, Field, Segmented, Sheet, when } from '../ui/kit.tsx'
import { Dial, ModernRemote, OriginalRemote } from '../ui/remote.tsx'
import { AcUnit } from '../ui/unit.tsx'
import { CONF, commText, linkIcon, viaName } from './home.tsx'

export const nextTimer = (id: string) => { void autoRev.value; return app.automations.list().find((a) => a.deviceId === id && a.next !== null && a.trigger.type === 'once') ?? null }
function useBackground(d: Device) {
  const [url, set] = useState<string | null>(null)
  useEffect(() => { let off = false; set(null); if (d.look.background === 'photo') void app.store.get<string>('settings', `photo:${d.id}`).then((u) => { if (!off) set(u ?? null) }); return () => { off = true } }, [d.id, d.look.background, rev.value])
  return url
}
export function Control({ id }: { id: string }) {
  void rev.value
  const d = app.devices.devices.get(id), [sheet, open] = useState<'state' | 'timer' | 'follow' | null>(null)
  if (!d) return <main class="page"><header class="top"><a class="ic" href="#inicio" aria-label="Voltar"><Icon n="back" /></a><h1>Aparelho não encontrado</h1></header></main>
  return <Inner key={id} d={d} sheet={sheet} open={open} />
}
function Inner({ d, sheet, open }: { d: Device; sheet: 'state' | 'timer' | 'follow' | null; open: (s: 'state' | 'timer' | 'follow' | null) => void }) {
  const live = app.devices.live(d.id), s = live.state, l = layoutOf(d), k = CONF[live.confidence], t = nextTimer(d.id), photo = useBackground(d)
  // Ao abrir a tela, lê o estado de agora em vez de esperar a próxima leitura periódica.
  useEffect(() => { if (d.link.type !== 'ir') void app.devices.refresh(d.id) }, [d.id])
  const special = { timer: () => open('timer'), followMe: () => (s.followMe ? send(d, { followMe: false }) : open('follow')) }
  const timer = t ? `${t.action.power === false ? 'Desliga' : 'Liga'} às ${new Date(t.next!).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}` : null
  const flags = FEATURES.filter((f) => s[f] && d.caps.features.includes(f) && f !== 'light' && f !== 'beep')
  const modern = d.look.skin === 'modern', skin = <Segmented label="Aparência" value={d.look.skin} onChange={(v) => attempt(() => app.devices.updateDevice(d.id, { look: { ...d.look, skin: v } }))} options={[{ id: 'modern', text: 'Moderno' }, { id: 'original', text: 'Controle original' }]} />
  return (
    <main class={`control ${s.power ? `m-${s.mode}` : 'm-off'} bg-${d.look.background} skin-${d.look.skin}`} style={photo ? { '--photo': `url(${photo})` } : undefined}>
      <div class="stage">
        <header class="top"><a class="ic" href="#inicio" aria-label="Voltar"><Icon n="back" /></a><div><h1>{d.name}</h1><p>{[d.room, d.brand, d.model].filter(Boolean).join(' · ')}</p></div><a class="ic" href={`#ajustar-${d.id}`} aria-label="Personalizar"><Icon n="sliders" /></a></header>
        {modern ? <div class="hero"><AcUnit s={s} caps={d.caps} confidence={live.confidence} pending={live.pending} fall={3.1} /><Dial d={d} live={live} /></div>
          : <AcUnit s={s} caps={d.caps} confidence={live.confidence} pending={live.pending} />}
        <div class="now">
          {!modern && <ul>
            <li><Icon n={s.power ? MODE_ICON[s.mode] : 'power'} size={20} />{s.power ? MODE_NAME[s.mode] : 'Desligado'}</li>
            {s.power && s.mode !== 'fan' && <li><Icon n="temp" size={20} />{live.confidence === 'unknown' ? 'Sem leitura' : fmtTemp(s.temp)}</li>}
            {s.power && d.caps.fans.length > 1 && <li><Icon n="fan" size={20} class={`spin l${s.fan}`} />{FAN_NAME[s.fan]}</li>}
            {s.power && s.swingV !== 'off' && <li><Icon n="swingV" size={20} />{SWING_V_NAME[s.swingV]}</li>}
            {s.power && flags.map((f) => <li><Icon n={f} size={20} />{FEATURE_NAME[f]}</li>)}
            {s.roomTemp !== null && <li class="room">Ambiente {fmtTemp(Math.round(s.roomTemp * 10) / 10)}</li>}
            {timer && <li><Icon n="timer" size={20} />{timer}</li>}
          </ul>}
          <button type="button" class={`conf c-${live.confidence} ${live.error ? 'err' : ''}`} onClick={() => open('state')}><Icon n={k.icon} size={22} /><span><b>{live.pending ? 'Enviando' : k.text}</b><small>{live.error ?? (live.lastCommand ? `${live.lastCommand}, ${ago(live.updatedAt)}` : 'Toque para entender')}</small></span></button>
        </div>
      </div>
      <div class="deck">
        {!modern && skin}
        {d.shortcuts.length > 0 && <div class="shorts">{d.shortcuts.map((x) => <button type="button" onClick={() => send(d, x.patch)}><Icon n="star" size={18} />{x.name}</button>)}</div>}
        {modern ? <><ModernRemote d={d} live={live} l={l} special={special} timer={timer} />{skin}</> : <OriginalRemote d={d} live={live} l={l} special={special} timer={timer} />}
      </div>
      {sheet === 'state' && <StateSheet d={d} close={() => open(null)} />}
      {sheet === 'timer' && <TimerSheet d={d} close={() => open(null)} />}
      {sheet === 'follow' && <FollowSheet d={d} close={() => open(null)} />}
    </main>
  )
}

function StateSheet({ d, close }: { d: Device; close: () => void }) {
  const live = app.devices.live(d.id), ir = d.link.type === 'ir', [draft, set] = useState<AcState>(live.state), [busy, setBusy] = useState(false)
  const why = live.confidence === 'confirmed' ? 'O próprio aparelho, ou a integração dele, informou este estado.' : live.confidence === 'estimated'
    ? (ir ? 'O comando saiu pelo emissor, mas o infravermelho não tem resposta. Se alguém usou o controle original ou o sinal não chegou, o aparelho pode estar diferente.' : 'A integração avisa que não recebe retorno do aparelho.')
    : 'Ainda não há informação suficiente para dizer como o aparelho está.'
  return (
    <Sheet title={`Estado: ${CONF[live.confidence].text.toLowerCase()}`} onClose={close}>
      <p>{why}</p>
      <dl class="facts"><dt>Conexão</dt><dd><Icon n={linkIcon(d)} size={18} />{DeviceManager.linkLabel(d.link)}, {viaName(d)}</dd><dt>Comunicação</dt><dd>{commText(live)}</dd><dt>Última atualização</dt><dd>{ago(live.updatedAt)}</dd>{live.error && <><dt>Problema</dt><dd class="bad">{live.error}</dd></>}</dl>
      {ir ? <>
        <h3>Corrigir</h3><p class="dim">Diga como o aparelho está agora. Nada é enviado.</p>
        <div class="seg"><button type="button" aria-pressed={draft.power} onClick={() => set({ ...draft, power: true })}>Ligado</button><button type="button" aria-pressed={!draft.power} onClick={() => set({ ...draft, power: false })}>Desligado</button></div>
        {draft.power && <><div class="chips">{d.caps.modes.map((m: Mode) => <button type="button" class="opt" aria-pressed={draft.mode === m} onClick={() => set({ ...draft, mode: m })}><Icon n={MODE_ICON[m]} size={20} />{MODE_NAME[m]}</button>)}</div>
          <Stepper value={draft.temp} caps={d.caps.temp} onChange={(temp) => set({ ...draft, temp })} /></>}
        <div class="acts"><button type="button" class="btn quiet" onClick={() => { app.devices.command(d.id, {}); close() }}>Reenviar tudo</button><button type="button" class="btn" onClick={() => attempt(async () => { await app.devices.correct(d.id, draft); close(); toast('Estado corrigido') })}>Salvar correção</button></div>
      </> : <div class="acts"><button type="button" class="btn" disabled={busy} onClick={async () => { setBusy(true); const ok = await app.devices.refresh(d.id); setBusy(false); toast(ok ? 'Estado lido do aparelho' : 'O aparelho não respondeu', ok ? 'info' : 'error') }}><Icon n="refresh" size={20} />{busy ? 'Lendo' : 'Ler agora'}</button></div>}
    </Sheet>
  )
}
export function Stepper({ value, caps, onChange }: { value: number; caps: { min: number; max: number; step: number }; onChange: (v: number) => void }) {
  return <div class="stepper"><button type="button" class="ic" aria-label="Diminuir" disabled={value <= caps.min} onClick={() => onChange(Math.max(caps.min, value - caps.step))}><Icon n="minus" /></button><output>{fmtTemp(value)}</output><button type="button" class="ic" aria-label="Aumentar" disabled={value >= caps.max} onClick={() => onChange(Math.min(caps.max, value + caps.step))}><Icon n="plus" /></button></div>
}

function TimerSheet({ d, close }: { d: Device; close: () => void }) {
  const on = app.devices.live(d.id).state.power, [act, setAct] = useState<'off' | 'on'>(on ? 'off' : 'on'), t = nextTimer(d.id), [at, setAt] = useState('')
  const make = (time: number) => attempt(async () => {
    if (t) await app.automations.remove(t.id)
    await app.automations.save({ name: act === 'off' ? 'Timer: desligar' : 'Timer: ligar', deviceId: d.id, enabled: true, temporary: true, trigger: { type: 'once', at: time }, action: { power: act === 'on' } })
    toast(`${act === 'off' ? 'Desliga' : 'Liga'} ${when(time)}`); close()
  })
  const clock = () => { const [h, m] = at.split(':').map(Number), x = new Date(); x.setHours(h, m, 0, 0); if (x.getTime() <= Date.now()) x.setDate(x.getDate() + 1); void make(x.getTime()) }
  return (
    <Sheet title="Timer" onClose={close}>
      {t && <div class="row"><Icon n="timer" /><div class="row-t"><b>{t.action.power === false ? 'Desliga' : 'Liga'} {when(t.next!)}</b></div><button type="button" class="btn quiet" onClick={() => attempt(() => app.automations.remove(t.id))}>Cancelar</button></div>}
      <div class="seg"><button type="button" aria-pressed={act === 'off'} onClick={() => setAct('off')}>Desligar</button><button type="button" aria-pressed={act === 'on'} onClick={() => setAct('on')}>Ligar</button></div>
      <h3>Daqui a</h3><div class="chips">{[[15, '15 min'], [30, '30 min'], [60, '1 h'], [120, '2 h'], [240, '4 h'], [480, '8 h']].map(([m, x]) => <button type="button" class="opt" onClick={() => make(Date.now() + +m * 60000)}>{x}</button>)}</div>
      <Field label="Ou em um horário"><div class="inline"><input type="time" id="timer-hora" value={at} onInput={(e) => setAt(e.currentTarget.value)} /><button type="button" class="btn" disabled={!at} onClick={clock}>Programar</button></div></Field>
      <p class="dim">{app.platform.alarms ? 'O celular envia o comando no horário, mesmo com o aplicativo fechado.' : 'Aqui o comando só sai se esta página estiver aberta no horário. No Android, funciona com o aplicativo fechado.'}</p>
    </Sheet>
  )
}
function FollowSheet({ d, close }: { d: Device; close: () => void }) {
  const sensors = [...(app.devices.ha?.entities.values() ?? [])].filter((e) => e.entity_id.startsWith('sensor.') && e.attributes.device_class === 'temperature')
  const rms = [...app.devices.emitters.values()].filter((e) => e.type === 'broadlink'), [v, set] = useState('25')
  const use = (source: string) => attempt(async () => {
    const t = await measure(source)
    if (t === null || Number.isNaN(t)) throw new Error('Este sensor não informou a temperatura')
    await saveSettings({ follow: { ...settings.value.follow, [d.id]: source } })
    send(d, { followMe: true, roomTemp: Math.round(t * 2) / 2 }); close()
  })
  return (
    <Sheet title="Follow Me" onClose={close}>
      <p>O ar passa a usar a temperatura medida perto de você. De onde ela vem?</p>
      {sensors.map((e) => <button type="button" class="row go" onClick={() => use(`ha:${e.entity_id}`)}><Icon n="hub" /><span class="row-t"><b>{e.attributes.friendly_name ?? e.entity_id}</b><small>{e.state} {e.attributes.unit_of_measurement}</small></span></button>)}
      {rms.map((e) => <button type="button" class="row go" onClick={() => use(`emitter:${e.id}`)}><Icon n="ir" /><span class="row-t"><b>{e.name}</b><small>Sensor do Broadlink, se houver</small></span></button>)}
      <Field label="Informar a temperatura agora (°C)"><div class="inline"><input type="number" id="follow-temp" min="10" max="40" step="0.5" inputMode="decimal" value={v} onInput={(e) => set(e.currentTarget.value)} /><button type="button" class="btn" onClick={() => use(`manual:${v}`)}>Usar</button></div></Field>
    </Sheet>
  )
}
/** Lê uma ação ou atalho em voz humana. */
export function patchText(p: Partial<AcState>): string {
  if (p.power === false) return 'Desligar'
  const out = [p.power ? 'Ligar' : '', p.mode ? MODE_NAME[p.mode] : '', p.temp !== undefined ? fmtTemp(p.temp) : '', p.fan ? `ventilação ${FAN_NAME[p.fan].toLowerCase()}` : '',
    ...FEATURES.filter((f) => p[f] !== undefined && (p[f] || f === 'eco')).map((f) => `${FEATURE_NAME[f]}${p[f] ? '' : ' desligado'}`)].filter(Boolean)
  return out.join(', ') || 'Reenviar'
}
