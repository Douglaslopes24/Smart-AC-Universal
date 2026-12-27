import { useEffect, useId, useState } from 'preact/hooks'
import type { AcState, Capabilities, Confidence } from '../../core/state/types.ts'
import { fanLevel } from './icons.tsx'
import { Seven } from './seven.tsx'

const V_OPEN: Record<string, number> = { highest: 0.35, high: 0.48, upperMiddle: 0.58, middle: 0.68, low: 0.84, lowest: 1, off: 0.68 }
const H_SKEW: Record<string, number> = { leftMax: 30, left: 16, middle: 0, right: -16, rightMax: -30, off: 0, wide: 0 }
/** A unidade interna: aletas, sopro e visor seguem o estado do aparelho. `fall` alonga o sopro. */
export function AcUnit({ s, caps, confidence, pending, fall = 1 }: { s: AcState; caps: Capabilities; confidence: Confidence; pending: boolean; fall?: number }) {
  const id = useId(), url = (n: string) => `url(#${id}${n})`
  const on = s.power, level = s.turbo ? 7 : s.quiet || s.windFree ? 1 : fanLevel(s.fan), n = 9
  const reach = (0.55 + level * 0.075) * fall, speed = 2.6 - level * 0.27
  // Desligado, o sopro some da página depois de se desfazer: animar o que não se vê só gasta bateria.
  const [air, setAir] = useState(on)
  useEffect(() => { if (on) return setAir(true); const t = setTimeout(() => setAir(false), 900); return () => clearTimeout(t) }, [on])
  const vAuto = on && s.swingV === 'auto', hAuto = on && s.swingH === 'auto', open = on ? V_OPEN[s.swingV] ?? 0.68 : 0
  return (
    <svg class={`unit ${on ? 'on' : 'off'} c-${confidence} ${pending ? 'pending' : ''}`} viewBox={`0 0 640 ${164 + 166 * fall}`} role="img"
      aria-label={`Aparelho ${on ? 'ligado' : 'desligado'}${on && s.swingV === 'auto' ? ', aletas oscilando' : ''}`} style={{ '--speed': `${speed}s`, '--open': open, '--skew': `${H_SKEW[s.swingH] ?? 0}deg` }}>
      <defs>
        <linearGradient id={`${id}body`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f7faf9" /><stop offset=".6" stop-color="#dfe6e3" /><stop offset="1" stop-color="#aab7b2" /></linearGradient>
        <linearGradient id={`${id}sheet`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-opacity=".3" style={{ stopColor: 'var(--air)' }} /><stop offset="1" stop-opacity="0" style={{ stopColor: 'var(--air)' }} /></linearGradient>
        <linearGradient id={`${id}air`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-opacity=".95" style={{ stopColor: 'var(--air)' }} /><stop offset="1" stop-opacity="0" style={{ stopColor: 'var(--air)' }} /></linearGradient>
        <clipPath id={`${id}clip`}><rect x="0" y="158" width="640" height={172 * fall} /></clipPath>
      </defs>
      {(on || air) && <g clip-path={url('clip')}>
        <g class={`air ${on ? '' : 'gone'} ${vAuto ? 'v-auto' : ''}`}>
          <g class={`air-h ${hAuto ? 'h-auto' : ''}`}>
            <path class="sheet-air" fill={url('sheet')} d={`M66 158H574L${574 + 26 * reach} ${160 + 168 * reach}Q320 ${176 + 168 * reach} ${66 - 26 * reach} ${160 + 168 * reach}Z`} />
            {s.windFree && on ? Array.from({ length: 54 }, (_, i) => <circle class="mist" cx={70 + (i % 18) * 29.4 + ((i / 18) | 0) * 9} cy={176 + ((i / 18) | 0) * 26} r="3.2" style={{ '--i': i % 7 }} />)
              : Array.from({ length: n }, (_, i) => { const x = 82 + i * 59.5, w = i % 2 ? 14 : -14, sp = s.swingH === 'wide' ? (i - 4) * 13 : 0, h = 160 * reach
                return <path class="strand" stroke={url('air')} style={{ '--i': i }} pathLength={100} d={`M${x} 160c${w} ${h * 0.3} ${-w + sp * 0.5} ${h * 0.6} ${sp} ${h}`} /> })}
          </g>
        </g>
      </g>}
      <ellipse class="u-shadow" cx="320" cy="178" rx="270" ry="9" />
      <rect x="24" y="14" width="592" height="150" rx="30" fill={url('body')} />
      <path d="M24 112h592" stroke="#c3cbc8" stroke-width="1.5" />
      <path d="M60 34h520M60 42h520" stroke="#dfe5e2" stroke-width="3" stroke-linecap="round" />
      <rect x="58" y="126" width="524" height="27" rx="8" class="slot" />
      <g class={`vanes ${hAuto ? 'h-auto' : ''}`}>{Array.from({ length: 14 }, (_, i) => <path d={`M${84 + i * 36.5} 129v21`} stroke="#5c6966" stroke-width="3" stroke-linecap="round" />)}</g>
      <rect x="58" y="126" width="524" height="27" rx="8" class={`louver ${vAuto ? 'v-auto' : ''}`} fill="#eef1f0" stroke="#b9c2bf" />
      <g class={`led ${on && (s.light || !caps.features.includes('light')) ? '' : 'gone'}`} transform="translate(500 62)"><svg width="74" height="44" viewBox="0 0 74 44"><Seven value={confidence === 'unknown' ? null : s.temp} unit={false} label="" /></svg></g>
      <circle cx="600" cy="138" r="4" class={`pilot ${on ? 'on' : ''}`} />
    </svg>
  )
}
