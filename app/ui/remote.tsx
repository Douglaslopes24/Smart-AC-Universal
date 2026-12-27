import { useMemo, useRef, useState } from 'preact/hooks'
import { arrange, type ButtonKey, type Cell, type RemoteLayout } from '../../core/catalog/layout.ts'
import type { Device, LiveState } from '../../core/devices/types.ts'
import { FAN_NAME, FEATURE_NAME, MODE_NAME, MODE_SHORT, SWING_H_NAME, SWING_V_NAME } from '../../core/state/describe.ts'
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
  if (!s.power) return toast('Ligue o aparelho para ajustar', 'info', { label: 'Ligar', run: () => togglePower(d) })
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

/** Tecla com repetição ao segurar (temperatura e ventilação). */
function Key({ onPress, repeat, class: c, label, pressed, children, disabled }: { onPress: () => void; repeat?: boolean; class?: string; label: string; pressed?: boolean; children: any; disabled?: boolean }) {
  const t = useRef<any>(null), f = useRef(onPress), held = useRef(false)
  f.current = onPress
  const stop = () => { clearTimeout(t.current); clearInterval(t.current) }
  return (
    <button type="button" class={`k ${c ?? ''}`} aria-label={label} aria-pressed={pressed} disabled={disabled}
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
  const cell = (c: Cell) => {
    const [bg, ink] = l.tones[c.tone], st = { '--kb': bg, '--ki': ink, flexGrow: c.weight }
    if (c.key === 'dpad') {
      const m = d.caps.modes.length > 1, f = d.caps.fans.length > 1
      return <div class="dpad" style={st}>
        <Key class="d-up" repeat label="Aumentar temperatura" onPress={() => go('temp', 1)}><Icon n="plus" /></Key><Key class="d-down" repeat label="Diminuir temperatura" onPress={() => go('temp', -1)}><Icon n="minus" /></Key>
        <Key class="d-left" label={`Modo: ${MODE_NAME[s.mode]}`} disabled={!m} onPress={() => go('mode')}><Icon n={MODE_ICON[s.mode]} /><small>{name('mode')}</small></Key>
        <Key class="d-right" label={`Ventilação: ${FAN_NAME[s.fan]}`} disabled={!f} onPress={() => go('fan')}><Icon n="fan" /><small>{name('fan')}</small></Key>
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
    return <div class={`cell s-${c.shape}`} style={st}><Key label={c.key === 'power' ? (s.power ? 'Desligar' : 'Ligar') : `${NAMES[c.key]}${c.key === 'timer' ? '' : `: ${valueText(s, c.key)}`}`} pressed={c.key === 'mode' || c.key === 'fan' || c.key === 'timer' ? undefined : active} onPress={() => go(c.key)}>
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

const ARC = 270, R = 104, C = 2 * Math.PI * R
export function Dial({ d, live }: { d: Device; live: LiveState }) {
  const s = live.state, { min, max, step } = d.caps.temp, [drag, setDrag] = useState<number | null>(null), box = useRef<SVGSVGElement>(null)
  const t = drag ?? s.temp, k = (t - min) / (max - min), a = ((135 + k * ARC) * Math.PI) / 180
  const at = (e: PointerEvent) => {
    const b = box.current!.getBoundingClientRect()
    let g = (Math.atan2(e.clientY - b.top - b.height / 2, e.clientX - b.left - b.width / 2) * 180) / Math.PI - 135
    if (g < 0) g += 360
    if (g > ARC) g = g > ARC + 45 ? 0 : ARC
    return Math.round((min + (g / ARC) * (max - min)) / step) * step
  }
  const off = () => toast('Ligue o aparelho para ajustar', 'info', { label: 'Ligar', run: () => togglePower(d) })
  const set = (v: number) => { const n = Math.max(min, Math.min(max, v)); if (!s.power) return off(); if (n !== s.temp) send(d, { temp: n }) }
  return (
    <div class={`dial ${s.power ? 'on' : 'off'} c-${live.confidence}`}>
      <Key repeat class="step" label="Diminuir temperatura" onPress={() => (s.power ? set(s.temp - step) : off())}><Icon n="minus" size={28} /></Key>
      <svg ref={box} viewBox="0 0 240 240" role="slider" tabIndex={0} aria-label="Temperatura" aria-valuemin={min} aria-valuemax={max} aria-valuenow={t} aria-valuetext={`${t} graus`}
        onKeyDown={(e) => { const v = { ArrowUp: step, ArrowRight: step, ArrowDown: -step, ArrowLeft: -step }[e.key]; if (v) { e.preventDefault(); set(s.temp + v) } }}
        onPointerDown={(e) => { if (!s.power) return off(); const b = box.current!.getBoundingClientRect(), r = Math.hypot(e.clientX - b.left - b.width / 2, e.clientY - b.top - b.height / 2) / b.width; if (r < 0.32) return; box.current!.setPointerCapture(e.pointerId); setDrag(at(e)) }}
        onPointerMove={(e) => { if (drag !== null) setDrag(at(e)) }} onPointerUp={() => { if (drag !== null) { set(drag); setDrag(null) } }} onPointerCancel={() => setDrag(null)}>
        <circle cx="120" cy="120" r={R} class="track" stroke-dasharray={`${(C * ARC) / 360} ${C}`} transform="rotate(135 120 120)" />
        <circle cx="120" cy="120" r={R} class="fill" stroke-dasharray={`${(C * ARC * k) / 360} ${C}`} transform="rotate(135 120 120)" />
        <circle cx={120 + R * Math.cos(a)} cy={120 + R * Math.sin(a)} r="15" class="thumb" />
        <text x="58" y="224" class="lim">{min}</text><text x="182" y="224" class="lim">{max}</text>
        <svg x="58" y="72" width="136" height="84"><Seven value={live.confidence === 'unknown' && !live.pending ? null : t} label="" /></svg>
        <text x="120" y="182" class="cap">{s.power ? MODE_NAME[s.mode] : 'Desligado'}</text>
      </svg>
      <Key repeat class="step" label="Aumentar temperatura" onPress={() => (s.power ? set(s.temp + step) : off())}><Icon n="plus" size={28} /></Key>
    </div>
  )
}

export function ModernRemote({ d, live, special, l }: { d: Device; live: LiveState; special: Special; l: RemoteLayout }) {
  const s = live.state, c = d.caps
  const order = useMemo(() => arrange(l, c, d.look).flat().filter((x) => !['power', 'mode', 'temp', 'fan', 'dpad', 'swingV', 'swingH'].includes(x.key)).map((x) => x.key), [l, c, d.look])
  const pick = (patch: Partial<AcState>) => (s.power ? send(d, patch) : send(d, { power: true, ...patch }))
  const need = (f: () => void) => (s.power ? f() : toast('Ligue o aparelho para ajustar', 'info', { label: 'Ligar', run: () => togglePower(d) }))
  const pos = <T extends string>(title: string, list: T[], v: T, names: Record<T, string>, set: (v: T) => void) => list.length > 1 && (
    <div class="grp"><h3>{title}<span>{s.power ? names[v] : ''}</span></h3><div class="opts">{list.map((x) => <button type="button" class="opt" aria-pressed={s.power && x === v} onClick={() => need(() => set(x))}>{names[x]}</button>)}</div></div>)
  return (
    <section class="modern" aria-label="Controle moderno">
      <Dial d={d} live={live} />
      <button type="button" class={`big-power ${s.power ? 'on' : ''}`} aria-pressed={s.power} onClick={() => togglePower(d)}><Icon n="power" size={26} />{s.power ? 'Desligar' : 'Ligar'}</button>
      {c.modes.length > 1 && <div class="modes" role="radiogroup" aria-label="Modo">{c.modes.map((m) => <button type="button" role="radio" aria-checked={s.power && s.mode === m} class={`m-${m}`} aria-label={MODE_NAME[m]} onClick={() => pick({ mode: m })}><Icon n={MODE_ICON[m]} size={26} /><span>{MODE_SHORT[m]}</span></button>)}</div>}
      {c.fans.length > 1 && <div class="grp"><h3>Ventilação<span>{s.power ? FAN_NAME[s.fan] : ''}</span></h3><div class="opts">{c.fans.map((f) => <button type="button" class="opt fanopt" aria-pressed={s.power && f === s.fan} aria-label={FAN_NAME[f]} onClick={() => need(() => send(d, { fan: f }))}>{f === 'auto' ? <><Icon n="auto" size={20} />Auto</> : <FanBars fan={f} fans={c.fans} />}</button>)}</div></div>}
      {!d.look.hidden.includes('swingV') && pos('Aleta vertical', c.swingV, s.swingV, SWING_V_NAME, (v) => send(d, { swingV: v }))}
      {!d.look.hidden.includes('swingH') && pos('Aleta horizontal', c.swingH, s.swingH, SWING_H_NAME, (v) => send(d, { swingH: v }))}
      {order.length > 0 && <div class="feats">{order.map((k) => <button type="button" aria-pressed={k === 'timer' ? undefined : isOn(s, k)} onClick={() => press(d, live, k, 1, special)}><Icon n={k} /><span>{NAMES[k]}</span></button>)}</div>}
    </section>
  )
}
