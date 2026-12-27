import type { Fan, Mode } from '../../core/state/types.ts'
/** Ícones próprios, traço de 1,8 em grade de 24. */
const P: Record<string, any> = {
  power: <path d="M12 3v8M6.8 6.6a7.5 7.5 0 1 0 10.4 0" />,
  cool: <path d="M12 2.5v19M3.8 7.2l16.4 9.6M20.2 7.2 3.8 16.8M9.5 4.2 12 6.6l2.5-2.4M9.5 19.8l2.5-2.4 2.5 2.4M3.6 10.6 7 9.7 6 6.2M20.4 13.4l-3.4.9 1 3.5M3.6 13.4l3.4.9-1 3.5M20.4 10.6 17 9.7l1-3.5" />,
  heat: <><circle cx="12" cy="12" r="4.2" /><path d="M12 2.5v2.6M12 18.9v2.6M2.5 12h2.6M18.9 12h2.6M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M18.7 5.3l-1.8 1.8M7.1 16.9l-1.8 1.8" /></>,
  dry: <path d="M12 3s6.5 7 6.5 11.5a6.5 6.5 0 0 1-13 0C5.5 10 12 3 12 3ZM9 15a3 3 0 0 0 3 3" />,
  fan: <><circle cx="12" cy="12" r="1.7" /><path d="M12 10.3C9 8 9.5 3 13 3c3.3 0 3.5 4.5.6 7.7M13.7 12c3.3-1.8 7.3 1.1 5.6 4.2-1.7 2.9-5.6.8-6.9-2.6M11 13.4c-.3 3.7-4.9 5.5-6.7 2.5-1.7-2.9 2-5.3 5.7-4.6" /></>,
  auto: <><path d="M4 12a8 8 0 0 1 13.7-5.6L20 8.5M20 12a8 8 0 0 1-13.7 5.6L4 15.5" /><path d="M20 4v4.5h-4.5M4 20v-4.5h4.5M9.7 14.5 12 9l2.3 5.5M10.5 12.9h3" /></>,
  wind: <path d="M3 8.5h10.6a2.7 2.7 0 1 0-2.6-3.4M3 12.5h15.6a2.7 2.7 0 1 1-2.6 3.4M3 16.5h7.4a2 2 0 1 1-1.9 2.6" />,
  download: <path d="M12 4v11.5M7.3 11 12 15.7 16.7 11M5 20h14" />,
  temp: <path d="M10 13.8V5.5a2 2 0 1 1 4 0v8.3a4 4 0 1 1-4 0ZM12 9v8" />,
  swingV: <path d="M4 5h16M6 9.5c5 0 9 3 9 9M15 18.5l-2.6-2.3M15 18.5l2.3-2.7M6 9.5c2.5 1.5 4 4 4.2 8" />,
  swingH: <path d="M4 5h16M12 9v9M12 9c-1 4.5-3 7.5-6.5 8.5M12 9c1 4.5 3 7.5 6.5 8.5M5.5 17.5l.6-3.2M5.5 17.5l3.2.7M18.5 17.5l-.6-3.2M18.5 17.5l-3.2.7" />,
  sleep: <path d="M19.5 14.2A8 8 0 0 1 9.8 4.5a8 8 0 1 0 9.7 9.7ZM14.5 4h5l-5 5.5h5" />,
  turbo: <path d="M13.5 2.5 5 13.5h6l-1 8 8.5-11h-6l1-8Z" />,
  eco: <path d="M5 19c0-9 4.5-14 15-14 0 10-4.5 14.5-11 14.5A5 5 0 0 1 5 15M5 21c1-5 4-8.5 9-10.5" />,
  quiet: <path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5H4ZM16 10l4.5 4.5M20.5 10 16 14.5" />,
  light: <path d="M9 17.5h6M10 20.5h4M8.5 14.5a6 6 0 1 1 7 0c-.7.6-1 1.5-1 3h-5c0-1.5-.3-2.4-1-3Z" />,
  ionizer: <><circle cx="8" cy="9" r="4" /><circle cx="16.5" cy="15" r="3.5" /><path d="M6.3 9h3.4M8 7.3v3.4M15 15h3M16 4.5h3M17.5 3v3" /></>,
  clean: <path d="M5 13c2 0 2-1.5 3.5-1.5S10 13 12 13s2-1.5 3.5-1.5S17 13 19 13M5 17.5c2 0 2-1.5 3.5-1.5s1.5 1.5 3.5 1.5 2-1.5 3.5-1.5 1.5 1.5 3.5 1.5M12 3l1 3 3 1-3 1-1 2.5L11 8 8 7l3-1 1-3Z" />,
  beep: <path d="M6 16.5V11a6 6 0 1 1 12 0v5.5l1.5 1.5h-15L6 16.5ZM10 20.5h4" />,
  followMe: <><circle cx="9" cy="7" r="3" /><path d="M3.5 20c0-4 2.3-7 5.5-7s5.5 3 5.5 7M16.5 6a5 5 0 0 1 0 6M19 3.5a9 9 0 0 1 0 11" /></>,
  windFree: <path d="M5 7h.01M9.7 7h.01M14.3 7h.01M19 7h.01M5 12h.01M9.7 12h.01M14.3 12h.01M19 12h.01M5 17h.01M9.7 17h.01M14.3 17h.01M19 17h.01" stroke-width="3" />,
  timer: <><circle cx="12" cy="13" r="7.5" /><path d="M12 9v4l2.5 2M9.5 2.5h5M18 5.5 19.5 7" /></>,
  plus: <path d="M12 5v14M5 12h14" />, minus: <path d="M5 12h14" />, back: <path d="M15 5l-7 7 7 7" />, next: <path d="M9 5l7 7-7 7" />, up: <path d="M6 15l6-6 6 6" />, down: <path d="M6 9l6 6 6-6" />,
  close: <path d="M6 6l12 12M18 6 6 18" />, check: <path d="M4.5 12.5l5 5 10-11" />, alert: <path d="M12 3.5 2.5 20h19L12 3.5ZM12 10v4.5M12 17.3v.01" />, question: <><circle cx="12" cy="12" r="9" /><path d="M9.5 9.5a2.5 2.5 0 1 1 3.7 2.2c-.8.5-1.2 1-1.2 2M12 16.8v.01" /></>,
  estimate: <><circle cx="12" cy="12" r="9" stroke-dasharray="3.5 3" /><path d="M8 12.5c1.3-1.5 2.7-1.5 4 0s2.7 1.5 4 0" /></>,
  confirmed: <><circle cx="12" cy="12" r="9" /><path d="M8 12.3l2.8 2.8L16 9.5" /></>,
  home: <path d="M4 11.5 12 4.5l8 7M6 10v9.5h12V10M10 19.5v-5h4v5" />, clock: <><circle cx="12" cy="12" r="8.5" /><path d="M12 7v5l3.5 2" /></>, history: <path d="M4 5v4.5h4.5M4.6 9.5A8 8 0 1 1 4 13M12 8v4.5l3 1.8" />,
  gear: <><circle cx="12" cy="12" r="3" /><path d="M12 2.8l1.2 2.7 2.5.6 2.5-1.5 1.9 2.3-1.3 2.5.7 2.2 2.7 1-.1 2.7-2.8.9-1 2.1 1.1 2.6-2.3 1.7-2.3-1.6-2.3.4L11 21.5l-2.8-.8-.3-2.8-2-1.5-2.8.5-1.1-2.6 2-2-.1-2.3-2-1.9 1.1-2.6 2.8.2 1.7-1.6.2-2.8L12 2.8Z" stroke-linejoin="round" stroke-width="1.5" /></>,
  search: <><circle cx="10.5" cy="10.5" r="6.5" /><path d="M15.5 15.5 21 21" /></>, wifi: <path d="M2.5 9a14 14 0 0 1 19 0M5.5 12.5a9.5 9.5 0 0 1 13 0M8.5 16a5 5 0 0 1 7 0M12 19.5v.01" />, bluetooth: <path d="M6.5 7.5l11 9-5.5 4.5V3l5.5 4.5-11 9" />,
  ir: <path d="M12 21V12M8.5 8.5a5 5 0 0 1 7 0M5.5 5.5a9.2 9.2 0 0 1 13 0M9.5 12h5v9h-5z" />, hub: <><path d="M12 3 3.5 10.5V20h17v-9.5L12 3Z" /><circle cx="12" cy="14.5" r="1.8" /><path d="M12 12.7V9M12 16.3V20" /></>,
  remote: <><rect x="7.5" y="2.5" width="9" height="19" rx="3" /><path d="M10.5 6.5h3M10.5 11h.01M13.5 11h.01M10.5 14h.01M13.5 14h.01" /></>, edit: <path d="M4.5 19.5l1-4L16 5l3 3L8.5 18.5l-4 1ZM13.5 7.5l3 3" />, trash: <path d="M4.5 6.5h15M9 6.5V4h6v2.5M6.5 6.5l1 13.5h9l1-13.5M10 10.5v6M14 10.5v6" />,
  eye: <><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z" /><circle cx="12" cy="12" r="2.8" /></>, eyeOff: <path d="M4 4l16 16M9.5 5.8A9.5 9.5 0 0 1 12 5.5c6 0 9.5 6.5 9.5 6.5a16 16 0 0 1-3 3.7M6 7.7A16 16 0 0 0 2.5 12S6 18.5 12 18.5c1.5 0 2.8-.4 4-.9" />,
  refresh: <path d="M20 5v5h-5M19.5 10A8 8 0 1 0 20 13.5" />, sliders: <path d="M4 7h9M17 7h3M4 12h3M11 12h9M4 17h11M19 17h1M15 5v4M9 10v4M17 15v4" />, house: <path d="M3 20.5h18M5 20.5V9l7-5.5L19 9v11.5M9 12h6v4.5H9z" />, plug: <path d="M9 3v5M15 3v5M6.5 8h11v3.5a5.5 5.5 0 0 1-11 0V8ZM12 17v4" />, copy: <path d="M8.5 8.5h11v11h-11zM15.5 8.5v-4h-11v11h4" />, star: <path d="M12 3.5l2.6 5.6 6 .7-4.5 4.1 1.2 6-5.3-3-5.3 3 1.2-6L3.4 9.8l6-.7L12 3.5Z" />,
}
export type IconName = string
export const Icon = ({ n, size = 24, class: c }: { n: IconName; size?: number; class?: string }) => (
  <svg class={`icon ${c ?? ''}`} viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{P[n] ?? P.question}</svg>
)
export const MODE_ICON: Record<Mode, string> = { auto: 'auto', cool: 'cool', heat: 'heat', dry: 'dry', fan: 'fan' }
const LEVEL: Record<Fan, number> = { auto: 0, min: 1, low: 2, medium: 3, mediumHigh: 4, high: 5, max: 6 }
/** Barras de ventilação; só as velocidades que o modelo tem. */
export function FanBars({ fan, fans, on = true }: { fan: Fan; fans: Fan[]; on?: boolean }) {
  const steps: Fan[] = fans.filter((f) => f !== 'auto'), n = Math.max(1, steps.length), at = steps.indexOf(fan)
  return (
    <svg class={`bars ${on && fan === 'auto' ? 'sweep' : ''}`} viewBox={`0 0 ${n * 8} 24`} height="24" width={n * 8} aria-hidden="true">
      {Array.from({ length: n }, (_, i) => { const h = 7 + (17 * (i + 1)) / n; return <rect x={i * 8 + 1} y={24 - h} width="5.5" height={h} rx="1.2" class={on && (fan === 'auto' || i <= at) ? 'on' : ''} style={{ '--i': i }} /> })}
    </svg>
  )
}
export const fanLevel = (f: Fan) => LEVEL[f] || 3
