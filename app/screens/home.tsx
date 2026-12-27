import { useState } from 'preact/hooks'
import { DeviceManager } from '../../core/devices/manager.ts'
import type { Device, LiveState } from '../../core/devices/types.ts'
import { FAN_NAME, MODE_NAME } from '../../core/state/describe.ts'
import { APK_URL, app, attempt, houseRev, newVersion, rev, togglePower } from '../app.ts'
import { PopularBrands } from '../ui/brands.tsx'
import { Icon } from '../ui/icons.tsx'
import { ago, Go } from '../ui/kit.tsx'
import { PhoneNote } from './emitters.tsx'

export const CONF = { confirmed: { icon: 'confirmed', text: 'Confirmado' }, estimated: { icon: 'estimate', text: 'Estimado' }, unknown: { icon: 'question', text: 'Desconhecido' } } as const
export const linkIcon = (d: Device) => (d.link.type === 'ha' ? 'hub' : d.link.type === 'ir' ? 'ir' : 'wifi')
export const viaName = (d: Device) => d.link.type === 'ir' ? `por ${app.devices.emitters.get(d.link.emitterId)?.name ?? 'emissor removido'}` : d.link.type === 'ha' ? d.link.entityId : d.link.host
export const commText = (l: LiveState) => l.pending ? 'Enviando' : l.comm === 'online' ? 'Conectado' : l.comm === 'offline' ? 'Sem resposta' : l.comm === 'oneway' ? 'Só envia' : 'Verificando'

/** Temperatura num arco: vazio na mínima do modelo, cheio na máxima. */
function Gauge({ d, live }: { d: Device; live: LiveState }) {
  const s = live.state, { min, max } = d.caps.temp, number = s.power && s.mode !== 'fan', k = number ? Math.max(0.04, Math.min(1, (s.temp - min) / (max - min))) : 0
  const line = 'M20.3 76.2A40 40 0 1 1 79.7 76.2'
  return <svg class="gauge" viewBox="0 0 100 100" aria-hidden="true"><path d={line} />{number && <path class="fill" d={line} pathLength={100} stroke-dasharray={`${k * 100} 200`} />}
    {number ? <text x="52" y="61">{live.confidence === 'unknown' && !live.pending ? '--' : String(s.temp).replace('.', ',')}°</text> : <g transform="translate(33 32)"><Icon n={s.power ? 'fan' : 'power'} size={34} class={s.power ? 'spin' : ''} /></g>}</svg>
}
function Strip({ d }: { d: Device }) {
  const live = app.devices.live(d.id), s = live.state, k = CONF[live.confidence]
  const lost = live.confidence === 'unknown' && !live.pending
  const mode = lost ? 'Estado desconhecido' : !s.power ? (s.roomTemp !== null ? `Desligado, ambiente a ${s.roomTemp.toFixed(1).replace('.', ',')} °C` : 'Desligado') : `${MODE_NAME[s.mode]}${d.caps.fans.length > 1 ? `, ventilação ${FAN_NAME[s.fan].toLowerCase()}` : ''}`
  return (
    <article class={`strip ${s.power ? `m-${s.mode}` : 'm-off'} c-${live.confidence} ${live.pending ? 'pending' : ''}`}>
      <Gauge d={d} live={live} />
      <div class="st-info">
        <h3><a href={`#ar-${d.id}`}>{d.name}</a></h3><p class="st-mode">{mode}</p>
        <p>{[d.room, d.brand, d.model].filter(Boolean).join(' · ')}</p>
        <p><Icon n={linkIcon(d)} size={17} />{DeviceManager.linkLabel(d.link)}, {viaName(d)}</p>
        <p class={live.comm === 'offline' || live.error ? 'bad' : ''}><Icon n={k.icon} size={17} />{lost ? commText(live) : `${k.text}, ${commText(live).toLowerCase()}`}</p>
        <p>{live.lastCommand ? `${live.lastCommand}, ${ago(live.updatedAt)}` : 'Nenhum comando ainda'}</p>
      </div>
      <button type="button" class="st-power" aria-pressed={s.power} aria-label={`${s.power ? 'Desligar' : 'Ligar'} ${d.name}`} onClick={() => attempt(() => togglePower(d))}><Icon n="power" size={25} /></button>
    </article>
  )
}
export function Home() {
  void rev.value; if (app.mode === 'sim') void houseRev.value
  const all = app.devices.list(), rooms = [...new Set(all.map((d) => d.room).filter(Boolean))], [room, setRoom] = useState<string | null>(null), here = room && rooms.includes(room) ? room : null
  const list = all.filter((d) => !here || d.room === here), on = all.filter((d) => app.devices.live(d.id).state.power)
  return (
    <main class="page home">
      <header class="top"><h1>{all.length === 0 ? 'Qual é a marca do seu ar?' : on.length === 0 ? (all.some((d) => app.devices.live(d.id).confidence === 'unknown') ? 'Seus aparelhos' : 'Tudo desligado') : on.length === 1 ? '1 aparelho ligado' : `${on.length} aparelhos ligados`}</h1>
        {on.length > 1 && <button type="button" class="ic" aria-label="Desligar todos" title="Desligar todos" onClick={() => on.forEach((d) => app.devices.command(d.id, { power: false }))}><Icon n="power" /></button>}</header>
      {newVersion.value && <div class="offer"><p><b>Versão {newVersion.value} disponível.</b> Instala por cima, sem perder nada.</p><a class="btn" href={APK_URL}><Icon n="download" size={20} />Baixar</a></div>}
      {rooms.length > 1 && <div class="chips line" role="radiogroup" aria-label="Ambiente">{[null, ...rooms].map((r) => <button type="button" role="radio" class="opt" aria-checked={r === here} onClick={() => setRoom(r)}>{r ?? 'Todos'}</button>)}</div>}
      {all.length === 0 && <><p class="lead">Escolha a marca e teste na hora: o aplicativo manda ligar e você diz se o ar respondeu.</p><PhoneNote /></>}
      <div class="strips">{list.map((d) => <Strip key={d.id} d={d} />)}</div>
      <section class="panel"><h2>{all.length ? 'Adicionar pela marca' : 'Marcas mais comuns'}</h2><PopularBrands />
        <Go icon="search" title="Outras formas de adicionar" note="Rede Wi-Fi, Home Assistant ou aprender o controle" href="#adicionar" /></section>
    </main>
  )
}
