/** Dígitos de sete segmentos, desenhados; o segmento apagado aparece de leve, como no visor de verdade. */
const SEG = ['M3 1h12l-2.5 3h-7z', 'M16 2v12.5l-1.5 1.2-1.5-1.5V5z', 'M16 32V19.5l-1.5-1.2-1.5 1.5V29z', 'M3 33h12l-2.5-3h-7z', 'M2 32V19.5l1.5-1.2L5 19.8V29z', 'M2 2v12.5l1.5 1.2L5 14.2V5z', 'M4 17l1.5-1.5h7L14 17l-1.5 1.5h-7z']
const ON: Record<string, string> = { 0: 'abcdef', 1: 'bc', 2: 'abged', 3: 'abgcd', 4: 'fgbc', 5: 'afgcd', 6: 'afgedc', 7: 'abc', 8: 'abcdefg', 9: 'abcdfg', '-': 'g', ' ': '' }
const Digit = ({ c, x = 0, y = 0, k = 1 }: { c: string; x?: number; y?: number; k?: number }) => <g transform={`translate(${x} ${y}) scale(${k})`}>{SEG.map((d, i) => <path d={d} class={ON[c]?.includes('abcdefg'[i]) ? 'on' : 'off'} />)}</g>
export function Seven({ value, unit = true, label }: { value: number | null; unit?: boolean; label?: string }) {
  const n = value === null ? '--' : String(Math.floor(value)).padStart(2, ' '), half = value !== null && value % 1 !== 0
  return (
    <svg class="seven" viewBox={`-2 0 ${unit || half ? 56 : 40} 34`} {...(label === '' ? { 'aria-hidden': true } : { role: 'img', 'aria-label': label ?? (value === null ? 'sem temperatura' : `${value} graus`) })}>
      <g transform="skewX(-4) translate(2 0)"><Digit c={n[0]} /><Digit c={n[1]} x={20} />{half && <><circle cx="40.5" cy="31.5" r="1.6" class="on" /><Digit c="5" x={43} y={17.5} k={0.48} /></>}</g>
      {unit && <g class="deg"><circle cx="43" cy="4" r="2" fill="none" stroke="currentColor" stroke-width="1.3" /><path d="M53 4.5a3.6 3.6 0 1 0 0 5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" /></g>}
    </svg>
  )
}
