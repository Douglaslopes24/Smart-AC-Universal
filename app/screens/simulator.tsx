import { useEffect, useRef } from 'preact/hooks'
import { DEFAULT_STATE } from '../../core/state/types.ts'
import { fmtTemp, MODE_NAME } from '../../core/state/describe.ts'
import type { VirtualUnit } from '../../core/sim/unit.ts'
import { app, attempt, findPhoneIr, houseRev, resetSim, rev, toast } from '../app.ts'
import { AcUnit } from '../ui/unit.tsx'
import { Page, Row, Sure, Switch } from '../ui/kit.tsx'

/** Desenho do último sinal infravermelho, pulso a pulso. */
function Wave({ pulses }: { pulses: number[] }) {
  const r = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const c = r.current!, w = (c.width = c.clientWidth * 2), h = (c.height = 120), g = c.getContext('2d')!, list = pulses.slice(0, 160).map((p) => Math.min(p, 4000)), k = w / list.reduce((a, b) => a + b, 0)
    g.strokeStyle = getComputedStyle(c).color; g.lineWidth = 2; g.beginPath(); let x = 0; g.moveTo(0, h - 8)
    list.forEach((p, i) => { const y = i % 2 ? h - 8 : 10; g.lineTo(x, y); x += p * k; g.lineTo(x, y); g.lineTo(x, h - 8) }); g.stroke()
  }, [pulses])
  return <canvas ref={r} class="wave" role="img" aria-label="Forma do último sinal" />
}
const same = (u: VirtualUnit) => { const d = linked(u); if (!d) return null; const a = app.devices.live(d.id).state, b = u.state; return a.power === b.power && (!a.power || (a.mode === b.mode && (a.temp === b.temp || a.mode === 'fan'))) }
const linked = (u: VirtualUnit) => app.devices.list().find((d) => d.room === u.spec.room && (d.brand === u.spec.brand || d.name === u.spec.name))
export function Simulator() {
  void rev.value; void houseRev.value
  const h = app.house
  if (!h) return <Page title="Casa virtual" back="ajustes"><p>Disponível no modo de demonstração.</p></Page>
  const s = h.lastSignal
  return (
    <Page title="Casa virtual" back="ajustes" class="sim">
      <p class="lead">Estes são os aparelhos "de verdade" da casa simulada. O aplicativo fala com eles pelos mesmos protocolos do mundo real, e só fica sabendo do que eles contam de volta. Mexa aqui e compare.</p>
      <div class="units">{h.units.map((u) => { const d = linked(u), ok = same(u), b = u.state, other = b.power ? { temp: b.temp >= u.spec.caps.temp.max - 1 ? b.temp - 3 : b.temp + 1 } : { power: true }; return (
        <article class={b.power ? `m-${b.mode}` : 'm-off'}><div class="mini"><AcUnit s={u.plugged ? b : { ...DEFAULT_STATE, power: false }} caps={u.spec.caps} confidence="confirmed" pending={false} /></div>
          <div class="u-t"><h3>{u.spec.name}</h3><p>{u.spec.brand} {u.spec.model}, {u.spec.room.toLowerCase()} a {fmtTemp(Math.round((b.roomTemp ?? 0) * 10) / 10)}</p><p><b>{!u.plugged ? 'Fora da tomada' : b.power ? `${MODE_NAME[b.mode]} ${fmtTemp(b.temp)}` : 'Desligado'}</b></p><p class={ok === false ? 'bad' : 'dim'}>{!d ? 'Ainda não está no aplicativo' : ok ? 'O aplicativo mostra o mesmo' : 'O aplicativo mostra outra coisa'}</p>
            <div class="chips"><button type="button" class="opt" disabled={!u.plugged} onClick={() => h.original(u.spec.id, other)}>Controle original: {b.power ? `${fmtTemp(other.temp!)}` : 'ligar'}</button>{b.power && <button type="button" class="opt" onClick={() => h.original(u.spec.id, { power: false })}>Desligar no original</button>}<button type="button" class="opt" onClick={() => { u.plugged = !u.plugged; if (!u.plugged) u.set({ power: false }); h.changed() }}>{u.plugged ? 'Tirar da tomada' : 'Ligar na tomada'}</button></div></div></article>) })}</div>
      <h2>Provocar falhas</h2><div class="list">
        <Row icon="ir" title="Algo na frente do emissor" note="O sinal sai, mas ninguém recebe. O aplicativo não tem como saber."><Switch label="Bloquear infravermelho" on={h.faults.irBlocked} onChange={(v) => h.setFault('irBlocked', v)} /></Row>
        <Row icon="wifi" title="Wi-Fi fora do ar" note="Emissores, Daikin, Gree e Home Assistant somem"><Switch label="Derrubar Wi-Fi" on={h.faults.wifiDown} onChange={(v) => h.setFault('wifiDown', v)} /></Row>
        <Row icon="hub" title="Home Assistant fora do ar" note="Cai e reconecta sozinho quando voltar"><Switch label="Derrubar Home Assistant" on={h.faults.haDown} onChange={(v) => h.setFault('haDown', v)} /></Row>
        <Row icon="remote" title="Este celular tem infravermelho" note="A maioria não tem"><Switch label="Celular com infravermelho" on={h.faults.phoneHasIr} onChange={(v) => attempt(async () => { h.setFault('phoneHasIr', v); await findPhoneIr(); if (v) toast('"Este celular" entrou na lista de emissores') })} /></Row></div>
      <h2>Último sinal infravermelho</h2>
      {s ? <div class="sig"><Wave pulses={s.signal.pulses} /><p><b>{s.from}</b> emitiu {s.pulses} pulsos. {s.heardBy.length ? `Recebido por ${s.heardBy.join(', ')}.` : 'Nenhum aparelho recebeu.'} {(() => { const d = app.ir.decode(s.signal); return d ? `Protocolo ${d.protocol}, ${d.bits} bits.` : 'Sinal gravado, sem protocolo conhecido.' })()}</p></div> : <p class="dim">Mande um comando por infravermelho para ver a forma dele.</p>}
      <div class="acts"><Sure ask="Apagar tudo e recomeçar?" onYes={() => attempt(async () => { await resetSim(); toast('Casa virtual reiniciada') })}>Recomeçar a casa virtual</Sure></div>
    </Page>
  )
}
