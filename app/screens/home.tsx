import { DeviceManager } from '../../core/devices/manager.ts'
import type { Device, LiveState } from '../../core/devices/types.ts'
import { MODE_NAME } from '../../core/state/describe.ts'
import { app, attempt, houseRev, rev, togglePower } from '../app.ts'
import { Icon, MODE_ICON } from '../ui/icons.tsx'
import { ago } from '../ui/kit.tsx'
import { Seven } from '../ui/seven.tsx'

export const CONF = { confirmed: { icon: 'confirmed', text: 'Confirmado' }, estimated: { icon: 'estimate', text: 'Estimado' }, unknown: { icon: 'question', text: 'Desconhecido' } } as const
export const linkIcon = (d: Device) => (d.link.type === 'ha' ? 'hub' : d.link.type === 'ir' ? 'ir' : 'wifi')
export const viaName = (d: Device) => d.link.type === 'ir' ? `por ${app.devices.emitters.get(d.link.emitterId)?.name ?? 'emissor removido'}` : d.link.type === 'ha' ? d.link.entityId : d.link.host
export const commText = (l: LiveState) => l.pending ? 'Enviando' : l.comm === 'online' ? 'Conectado' : l.comm === 'offline' ? 'Sem resposta' : l.comm === 'oneway' ? 'Só envia' : 'Verificando'

function Strip({ d }: { d: Device }) {
  const live = app.devices.live(d.id), s = live.state, k = CONF[live.confidence]
  return (
    <article class={`strip ${s.power ? `m-${s.mode}` : 'm-off'} c-${live.confidence} ${live.pending ? 'pending' : ''}`}>
      <a href={`#ar-${d.id}`} aria-label={`Abrir ${d.name}`}>
        <div class="st-temp"><Icon n={s.power ? MODE_ICON[s.mode] : 'power'} size={22} />{s.power ? <Seven value={live.confidence === 'unknown' && !live.pending ? null : s.temp} /> : <b>Desligado</b>}<small>{s.power ? MODE_NAME[s.mode] : s.roomTemp !== null ? `Ambiente ${s.roomTemp.toFixed(1).replace('.', ',')} °C` : 'Toque para abrir'}</small></div>
        <div class="st-info">
          <h3>{d.name}</h3><p>{[d.brand, d.model].filter(Boolean).join(' ')}</p>
          <p><Icon n={linkIcon(d)} size={17} />{DeviceManager.linkLabel(d.link)}, {viaName(d)}</p>
          <p class={live.comm === 'offline' || live.error ? 'bad' : ''}><Icon n={k.icon} size={17} />{k.text} · {commText(live)}</p>
          <p class="dim">{live.lastCommand ? `${live.lastCommand} · ${ago(live.updatedAt)}` : 'Nenhum comando ainda'}</p>
        </div>
      </a>
      <button type="button" class="st-power" aria-pressed={s.power} aria-label={`${s.power ? 'Desligar' : 'Ligar'} ${d.name}`} onClick={() => attempt(() => togglePower(d))}><Icon n="power" size={26} /></button>
    </article>
  )
}
export function Home() {
  void rev.value; if (app.mode === 'sim') void houseRev.value
  const list = app.devices.list(), rooms = new Map<string, Device[]>(), on = list.filter((d) => app.devices.live(d.id).state.power)
  for (const d of list) rooms.set(d.room || 'Sem ambiente', [...(rooms.get(d.room || 'Sem ambiente') ?? []), d])
  return (
    <main class="page home">
      <header class="top"><h1>{list.length === 0 ? 'Smart AC Universal' : on.length === 0 ? 'Tudo desligado' : on.length === 1 ? '1 aparelho ligado' : `${on.length} aparelhos ligados`}</h1>
        {on.length > 1 && <button type="button" class="btn quiet" onClick={() => on.forEach((d) => app.devices.command(d.id, { power: false }))}><Icon n="power" size={20} />Desligar todos</button>}</header>
      {list.length === 0 ? <div class="empty"><Icon n="remote" size={44} /><p>Adicione o primeiro ar-condicionado. Dá para procurar na rede, escolher marca e modelo ou aprender o controle que você já tem.</p><a class="btn" href="#adicionar">Adicionar aparelho</a></div>
        : <div class="rooms">{[...rooms].map(([room, ds]) => <section><h2>{room}</h2>{ds.map((d) => <Strip key={d.id} d={d} />)}</section>)}<a class="add-strip" href="#adicionar"><Icon n="plus" />Adicionar aparelho</a></div>}
    </main>
  )
}
