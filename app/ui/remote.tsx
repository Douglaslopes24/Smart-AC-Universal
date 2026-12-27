import { useId, useMemo, useRef, useState } from 'preact/hooks'
import { arrange, type ButtonKey, type Cell, type RemoteLayout } from '../../core/catalog/layout.ts'
import type { Device, LiveState } from '../../core/devices/types.ts'
import { FAN_NAME, FEATURE_NAME, fmtTemp, MODE_NAME, MODE_SHORT, SWING_H_NAME, SWING_V_NAME } from '../../core/state/describe.ts'
import type { AcState, Feature } from '../../core/state/types.ts'
import { send, toast, togglePower } from '../app.ts'
import { FanBars, Icon, MODE_ICON } from './icons.tsx'
import { Seven } from './seven.tsx'

export interface Special { timer: () => void; followMe: () => void }
const after = <T,>(list: T[], v: T) => list[(list.indexOf(v) + 1) % list.length]
export const NAMES: Record<string, string> = { power: 'Liga/desliga', mode: 'Modo', temp: 'Temperatura', fan: 'Ventilação', swingV: 'Aleta vertical', swingH: 'Aleta horizontal', timer: 'Timer', ...FEATURE_NAME }

/** O que cada tecla faz. Todas passam por aqui, em qualquer aparência. */
export function press(d: Device, live: LiveState, key: ButtonKey, dir: 1 | -1, special: Special) {
  const s = live.state, c = d.caps
  if (key === 'power') return togglePower(d)
  if (key === 'timer') return special.timer()
  if (!s.power) return wake(d)
  if (key === 'followMe') return special.followMe()
  if (key === 'temp') {
    const t = s.temp + dir * c.temp.step
    if (t > c.temp.max || t < c.temp.min) return toast(`Este modelo vai de ${c.temp.min} a ${c.temp.max} °C`)
    return send(d, { temp: t })
  }
  if (key === 'mode') return send(d, { mode: after(c.modes, s.mode) })
  if (key === 'fan') { const i = c.fans.indexOf(s.fan); return send(d, { fan: c.fans[(i + dir + c.fans.length) % c.fans.length] }) }
  if (key === 'swingV') return send(d, { swingV: after(c.swingV, s.swingV) })
  if (key === 'swingH') return send(d, { swingH: after(c.swingH, s.swingH) })
  return send(d, { [key]: !s[key as Feature] })
}
export const isOn = (s: AcState, k: ButtonKey) => k === 'power' ? s.power : s.power && (k === 'swingV' ? s.swingV !== 'off' : k === 'swingH' ? s.swingH !== 'off' : k === 'mode' || k === 'fan' || k === 'temp' || k === 'timer' ? false : !!s[k as Feature])
export const valueText = (s: AcState, k: ButtonKey) => k === 'mode' ? MODE_NAME[s.mode] : k === 'fan' ? FAN_NAME[s.fan] : k === 'swingV' ? SWING_V_NAME[s.swingV] : k === 'swingH' ? SWING_H_NAME[s.swingH] : isOn(s, k) ? 'ligado' : 'desligado'

/** Tecla com repetição ao segurar (temperatura e ventilação). `bare` troca o relevo do controle original por outra classe. */
function Key({ onPress, repeat, class: c, bare, label, pressed, children, disabled }: { onPress: () => void; repeat?: boolean; class?: string; bare?: string; label: string; pressed?: boolean; children: any; disabled?: boolean }) {
  const t = useRef<any>(null), f = useRef(onPress), held = useRef(false)
  f.current = onPress
  const stop = () => { clearTimeout(t.current); clearInterval(t.current) }
  return (
    <button type="button" class={bare ?? `k ${c ?? ''}`} aria-label={label} aria-pressed={pressed} disabled={disabled}
      onPointerDown={repeat ? () => { held.current = false; t.current = setTimeout(() => { held.current = true; f.current(); t.current = setInterval(() => f.current(), 170) }, 450) } : undefined}
      onPointerUp={stop} onPointerLeave={stop} onPointerCancel={stop} onContextMenu={(e) => repeat && e.preventDefault()}
      onClick={() => { if (!held.current) onPress(); held.current = false }}>{children}</button>
  )
}

export function Lcd({ d, live, l, timer }: { d: Device; live: LiveState; l: RemoteLayout; timer: string | null }) {
  const s = live.state, c = d.caps, on = s.power, ghost = (v: boolean) => (v ? '' : 'ghost')
  const flags = c.features.filter((f) => f !== 'beep')
  return (
    <div class={`lcd ${l.display.style} ${on ? 'on' : 'off'} c-${live.confidence}`} style={{ '--lcd': l.display.bg, '--seg': l.display.ink, borderRadius: `${l.display.radius}px` }} role="group" aria-label="Visor do controle">
      <div class="lcd-modes">{c.modes.map((m) => <span class={ghost(on && s.mode === m)} title={MODE_NAME[m]}><Icon n={MODE_ICON[m]} size={20} /></span>)}<span class={`tx ${live.pending ? 'send' : 'ghost'}`}><Icon n="ir" size={18} /></span></div>
      <div class="lcd-main"><div class={`lcd-temp ${ghost(on)}`}><Seven value={live.confidence === 'unknown' && !live.pending ? null : s.temp} label={on ? `${s.temp} graus` : 'desligado'} /></div>
        <div class="lcd-side">
          {c.fans.length > 1 && <div class={`lcd-fan ${ghost(on)}`}><FanBars fan={s.fan} fans={c.fans} on={on} /><small>{FAN_NAME[s.fan]}</small></div>}
          <div class="lcd-sw">{c.swingV.length > 1 && <span class={ghost(on && s.swingV !== 'off')}><Icon n="swingV" size={20} class={on && s.swingV === 'auto' ? 'nod' : ''} /></span>}{c.swingH.length > 1 && <span class={ghost(on && s.swingH !== 'off')}><Icon n="swingH" size={20} class={on && s.swingH === 'auto' ? 'sway' : ''} /></span>}</div>
        </div>
      </div>
      <div class="lcd-flags">{on ? <b>{MODE_NAME[s.mode]}</b> : <b>Desligado</b>}{flags.map((f) => <span class={ghost(on && s[f])} title={FEATURE_NAME[f]}><Icon n={f} size={17} /></span>)}{timer && <em><Icon n="timer" size={15} />{timer}</em>}</div>
    </div>
  )
}

export function OriginalRemote({ d, live, l, special, timer }: { d: Device; live: LiveState; l: RemoteLayout; special: Special; timer: string | null }) {
  const rows = useMemo(() => arrange(l, d.caps, d.look), [l, d.caps, d.look]), s = live.state
  const go = (k: ButtonKey, dir: 1 | -1 = 1) => press(d, live, k, dir, special)
  const name = (k: ButtonKey) => l.labels[k] ?? NAMES[k]
  /** O que o leitor de tela diz começa pelo que está escrito na tecla. */
  const say = (k: ButtonKey) => {
    if (k === 'power') return `${name(k)}: ${s.power ? 'desligar' : 'ligar'}`
    const full = `${NAMES[k]}${k === 'timer' ? '' : `: ${valueText(s, k)}`}`
    return full.toLowerCase().startsWith(name(k).toLowerCase()) ? full : `${name(k)}, ${full}`
  }
  const cell = (c: Cell) => {
    const [bg, ink] = l.tones[c.tone], st = { '--kb': bg, '--ki': ink, flexGrow: c.weight }
    if (c.key === 'dpad') {
      const m = d.caps.modes.length > 1, f = d.caps.fans.length > 1
      return <div class="dpad" style={st}>
        <Key class="d-up" repeat label="Aumentar temperatura" onPress={() => go('temp', 1)}><Icon n="plus" /></Key><Key class="d-down" repeat label="Diminuir temperatura" onPress={() => go('temp', -1)}><Icon n="minus" /></Key>
        <Key class="d-left" label={say('mode')} disabled={!m} onPress={() => go('mode')}><Icon n={MODE_ICON[s.mode]} /><small>{name('mode')}</small></Key>
        <Key class="d-right" label={say('fan')} disabled={!f} onPress={() => go('fan')}><Icon n="fan" /><small>{name('fan')}</small></Key>
        <Key class="d-mid" label={s.power ? 'Desligar' : 'Ligar'} pressed={s.power} onPress={() => go('power')}><Icon n="power" size={28} /></Key>
      </div>
    }
    if (c.shape === 'rocker' || c.shape === 'rockerh') return (
      <div class={`rock ${c.shape}`} style={st} role="group" aria-label={NAMES[c.key]}>
        <Key repeat label={`Aumentar ${NAMES[c.key].toLowerCase()}`} onPress={() => go(c.key, 1)}><Icon n={c.key === 'temp' ? 'plus' : 'up'} size={26} /></Key><span>{name(c.key)}</span>
        <Key repeat label={`Diminuir ${NAMES[c.key].toLowerCase()}`} onPress={() => go(c.key, -1)}><Icon n={c.key === 'temp' ? 'minus' : 'down'} size={26} /></Key>
      </div>)
    if (c.key === 'temp') return cell({ ...c, shape: 'rockerh', tone: 'base' })
    const active = isOn(s, c.key), icon = c.key === 'mode' ? MODE_ICON[s.mode] : c.key
    return <div class={`cell s-${c.shape}`} style={st}><Key label={say(c.key)} pressed={c.key === 'mode' || c.key === 'fan' || c.key === 'timer' ? undefined : active} onPress={() => go(c.key)}>
      <Icon n={icon} size={c.shape === 'flat' ? 20 : c.key === 'power' ? 28 : 23} />{!['round', 'big'].includes(c.shape) && <span>{name(c.key)}</span>}<i class="lamp" /></Key>{['round', 'big'].includes(c.shape) && <span class="under">{name(c.key)}</span>}</div>
  }
  const r = l.body.radius, brand = <div class="mark">{d.brand}</div>
  return (
    <section class={`remote f-${l.body.finish}`} aria-label={`Controle ${d.brand}`} style={{ '--body': d.look.body ?? l.body.color, '--edge': l.body.edge, '--rink': l.body.ink, borderRadius: r.map((x) => `${x}px`).join(' ') }}>
      <div class="eye" />{l.mark === 'top' && brand}
      <Lcd d={d} live={live} l={l} timer={timer} />
      <div class="keys">{rows.map((row) => <div class={`krow ${row.every((x) => x.shape === 'flat') ? 'flat' : ''}`}>{row.map(cell)}</div>)}</div>
      {l.mark === 'bottom' && brand}
    </section>
  )
}

/** Mostrador: arco de fora arrasta, arco de dentro acompanha. Ângulos em graus, a partir da direita, no sentido do relógio. */
const CX = 160, CY = 156, FROM = 172, SPAN = 196, TAIL = 80
const at = (r: number, deg: number) => `${CX + r * Math.cos((deg * Math.PI) / 180)} ${CY + r * Math.sin((deg * Math.PI) / 180)}`
const arc = (r: number, a: number, b: number) => `M${at(r, a)}A${r} ${r} 0 ${b - a > 180 ? 1 : 0} 1 ${at(r, b)}`
const blank = (live: LiveState) => live.confidence === 'unknown' && !live.pending
const show = (live: LiveState, t: number) => (blank(live) ? '--' : String(t).replace('.', ','))
const wake = (d: Device) => toast('Ligue o aparelho para ajustar', 'info', { label: 'Ligar', run: () => togglePower(d) })
/** O arco prende o dedo e muda a temperatura; no resto do mostrador, deslizar rola a página. Isso é feito no touchstart porque touch-action não separa as partes de um SVG em toda WebView. */
export function Dial({ d, live }: { d: Device; live: LiveState }) {
  const s = live.state, { min, max, step } = d.caps.temp, [drag, setDrag] = useState<number | null>(null), box = useRef<SVGSVGElement>(null), id = useId()
  const t = drag ?? s.temp, k = Math.max(0, Math.min(1, (t - min) / (max - min)))
  /** Temperatura do ponto tocado; `on` diz se ele está no arco, com folga para o dedo. */
  const point = (e: { clientX: number; clientY: number }) => {
    const b = box.current!.getBoundingClientRect(), z = 320 / b.width, x = (e.clientX - b.left) * z - CX, y = (e.clientY - b.top) * z - CY, r = Math.hypot(x, y)
    const g = ((Math.atan2(y, x) * 180) / Math.PI - FROM + 720) % 360, part = g <= SPAN ? g / SPAN : g > SPAN + (360 - SPAN) / 2 ? 0 : 1
    return { on: r > 74 && r < 156 && (g < SPAN + 14 || g > 346), t: min + Math.round((part * (max - min)) / step) * step }
  }
  const set = (v: number) => { const n = Math.max(min, Math.min(max, v)); if (!s.power) return wake(d); if (n !== s.temp) send(d, { temp: n }) }
  const caption = blank(live) ? 'Toque em Ligar' : !s.power ? 'Desligado' : s.roomTemp !== null ? `Ambiente ${fmtTemp(Math.round(s.roomTemp * 10) / 10)}` : MODE_NAME[s.mode]
  return (
    <svg ref={box} class={`dial ${s.power ? 'on' : 'off'} c-${live.confidence} ${blank(live) ? 'blank' : ''} ${drag !== null ? 'drag' : ''}`} viewBox="0 0 320 250" role="slider" tabindex={0} aria-label="Temperatura" aria-valuemin={min} aria-valuemax={max} aria-valuenow={t} aria-valuetext={`${String(t).replace('.', ',')} graus`}
      onKeyDown={(e) => { const v = { ArrowUp: step, ArrowRight: step, ArrowDown: -step, ArrowLeft: -step }[e.key]; if (v) { e.preventDefault(); set(s.temp + v) } }}
      onClick={(e) => { if (!s.power && point(e).on) wake(d) }} onTouchStart={(e) => { if (s.power && point(e.touches[0]).on) e.preventDefault() }}
      onPointerDown={(e) => { const p = point(e); if (!s.power || !p.on) return; box.current!.setPointerCapture(e.pointerId); setDrag(p.t) }}
      onPointerMove={(e) => { if (drag !== null) setDrag(point(e).t) }} onPointerUp={() => { if (drag !== null) { set(drag); setDrag(null) } }} onPointerCancel={() => setDrag(null)}>
      <defs><linearGradient id={`${id}f`} x1="0" y1="0" x2="0" y2="1"><stop offset=".5" stop-color="#fff" /><stop offset=".94" stop-color="#000" /></linearGradient><mask id={`${id}m`} maskUnits="userSpaceOnUse" x="0" y="0" width="320" height="250"><rect width="320" height="250" fill={`url(#${id}f)`} /></mask></defs>
      <circle cx={CX} cy={CY} r="84" class="core" />
      <g transform={`translate(${CX - 56} ${CY - 66})`}><Icon n={s.power ? MODE_ICON[s.mode] : 'power'} size={112} /></g>
      <path class="t1" d={arc(138, FROM, FROM + SPAN)} /><path class="f1" d={arc(138, FROM, FROM + SPAN)} pathLength={100} stroke-dasharray={`${k * 100} 200`} />
      <g mask={`url(#${id}m)`}><circle class="t2" cx={CX} cy={CY} r="102" /><path class="f2" d={arc(102, FROM - TAIL, FROM + SPAN)} pathLength={100} stroke-dasharray={`${((TAIL + k * SPAN) / (TAIL + SPAN)) * 100} 200`} /></g>
      <g class="needle" style={{ transform: `rotate(${k * SPAN}deg)` }}><g transform={`rotate(${FROM} ${CX} ${CY})`}><circle class="knob" cx={CX + 138} cy={CY} r="13" /><circle class="dot" cx={CX + 138} cy={CY} r="6.5" /><path class="tip" d={`M${CX + 86} ${CY - 8}v16l-13 -8z`} /></g></g>
      <text x={CX} y={CY + 12} class="temp">{show(live, t)}°C</text><text x={CX} y={CY + 38} class="cap">{caption}</text>
    </svg>
  )
}

/** Um valor por vez, com setas para os dois lados. */
function Flow<T extends string>({ title, note, list, v, names, on, set }: { title: string; note: string; list: T[]; v: T; names: Record<T, string>; on: boolean; set: (v: T) => void }) {
  const go = (dir: number) => set(list[(list.indexOf(v) + dir + list.length) % list.length])
  return <div class="flow" role="group" aria-label={`${title}, ${note}`}><span><b>{title}</b><small>{note}</small></span><button type="button" class="disc" aria-label={`${title}, ${note}: anterior`} onClick={() => go(-1)}><Icon n="back" size={22} /></button><output>{on ? names[v] : 'Desligada'}</output><button type="button" class="disc" aria-label={`${title}, ${note}: próxima`} onClick={() => go(1)}><Icon n="next" size={22} /></button></div>
}

/** Controle moderno. As teclas saem das funções do modelo; as mais usadas ocupam as peças grandes. */
export function ModernRemote({ d, live, special, l, timer }: { d: Device; live: LiveState; special: Special; l: RemoteLayout; timer: string | null }) {
  const s = live.state, c = d.caps, shown = (k: string) => !d.look.hidden.includes(k)
  const order = useMemo(() => arrange(l, c, d.look).flat().map((x) => x.key).filter((k) => !['power', 'mode', 'temp', 'fan', 'dpad', 'swingV', 'swingH', 'timer'].includes(k)), [l, c, d.look])
  const keys: ButtonKey[] = [...(c.fans.length > 1 ? ['fan' as const] : []), ...(c.swingV.length > 1 && shown('swingV') ? ['swingV' as const] : c.swingH.length > 1 && shown('swingH') ? ['swingH' as const] : []), ...order]
  const pick = (patch: Partial<AcState>) => (s.power ? send(d, patch) : send(d, { power: true, ...patch })), need = (f: () => void) => (s.power ? f() : wake(d))
  /** A peça da aleta liga e desliga a oscilação; as posições ficam na linha própria. */
  const tap = (k: ButtonKey) => k === 'swingV' && c.swingV.includes('auto') ? need(() => send(d, { swingV: s.swingV === 'auto' ? c.swingV.find((x) => x !== 'auto')! : 'auto' })) : k === 'swingH' && c.swingH.includes('auto') ? need(() => send(d, { swingH: s.swingH === 'auto' ? c.swingH.find((x) => x !== 'auto')! : 'auto' })) : press(d, live, k, 1, special)
  const big = (k: ButtonKey) => <button type="button" class="pad" aria-pressed={k === 'fan' ? undefined : isOn(s, k)} onClick={() => tap(k)}>
    <span class="disc"><Icon n={k === 'fan' ? 'wind' : k} size={25} class={k === 'swingV' && isOn(s, k) && s.swingV === 'auto' ? 'nod' : k === 'swingH' && isOn(s, k) && s.swingH === 'auto' ? 'sway' : ''} /></span><b>{NAMES[k]}<small>{k === 'fan' && s.power ? <span class="fanline"><FanBars fan={s.fan} fans={c.fans} />{FAN_NAME[s.fan]}</span> : s.power ? valueText(s, k) : blank(live) ? '--' : 'Desligado'}</small></b></button>
  return (
    <section class={`modern ${s.power ? 'on' : 'off'}`} aria-label="Controle moderno">
      {c.modes.length > 1 && <div class="modes" role="radiogroup" aria-label="Modo">{c.modes.map((m) => <button type="button" role="radio" aria-checked={s.power && s.mode === m} aria-label={MODE_NAME[m]} onClick={() => pick({ mode: m })}><Icon n={MODE_ICON[m]} size={25} /><span>{MODE_SHORT[m]}</span></button>)}</div>}
      <div class="pads">{keys.slice(0, 2).map(big)}
        <div class="tempad" role="group" aria-label="Temperatura"><span>{c.temp.max}°C</span><Key bare="disc" repeat label="Aumentar temperatura" onPress={() => press(d, live, 'temp', 1, special)}><Icon n="up" size={28} /></Key><output>{show(live, s.temp)}°C</output><Key bare="disc" repeat label="Diminuir temperatura" onPress={() => press(d, live, 'temp', -1, special)}><Icon n="down" size={28} /></Key><span>{c.temp.min}°C</span></div>
      </div>
      {c.swingV.length > 2 && shown('swingV') && <Flow title="Direção do ar" note="Vertical" list={c.swingV} v={s.swingV} names={SWING_V_NAME} on={s.power} set={(v) => need(() => send(d, { swingV: v }))} />}
      {c.swingH.length > 1 && shown('swingH') && !keys.slice(0, 2).includes('swingH') && <Flow title="Direção do ar" note="Horizontal" list={c.swingH} v={s.swingH} names={SWING_H_NAME} on={s.power} set={(v) => need(() => send(d, { swingH: v }))} />}
      {keys.length > 2 && <div class="feats">{keys.slice(2).map((k) => <button type="button" aria-pressed={isOn(s, k)} onClick={() => tap(k)}><Icon n={k} /><span>{NAMES[k]}</span></button>)}</div>}
      <div class="dock"><button type="button" class="pill" onClick={special.timer}><span class="disc"><Icon n="clock" size={25} /></span>{timer ? <span>Timer<br />{timer}</span> : 'Timer'}</button>
        <button type="button" class="pill power" aria-pressed={s.power} onClick={() => togglePower(d)}><span class="disc"><Icon n="power" size={25} /></span>{s.power ? 'Desligar' : 'Ligar'}</button></div>
    </section>
  )
}
