import type { AcState, Fan, Feature, Mode, SwingH, SwingV } from './types.ts'
export const MODE_NAME: Record<Mode, string> = { auto: 'Automático', cool: 'Resfriar', heat: 'Aquecer', dry: 'Desumidificar', fan: 'Ventilar' }
export const MODE_SHORT: Record<Mode, string> = { auto: 'Auto', cool: 'Resfriar', heat: 'Aquecer', dry: 'Secar', fan: 'Ventilar' }
export const FAN_NAME: Record<Fan, string> = { auto: 'Automática', min: 'Mínima', low: 'Baixa', medium: 'Média', mediumHigh: 'Média-alta', high: 'Alta', max: 'Máxima' }
export const SWING_V_NAME: Record<SwingV, string> = { off: 'Parada', auto: 'Oscilando', highest: 'Topo', high: 'Alta', upperMiddle: 'Meio-alta', middle: 'Meio', low: 'Baixa', lowest: 'Fundo' }
export const SWING_H_NAME: Record<SwingH, string> = { off: 'Parada', auto: 'Oscilando', leftMax: 'Toda à esquerda', left: 'Esquerda', middle: 'Centro', right: 'Direita', rightMax: 'Toda à direita', wide: 'Aberta' }
export const FEATURE_NAME: Record<Feature, string> = {
  sleep: 'Sleep', turbo: 'Turbo', eco: 'Eco', quiet: 'Silencioso', light: 'Luz do painel', ionizer: 'Ionizador', clean: 'Limpeza', beep: 'Bipe', followMe: 'Follow Me', windFree: 'WindFree',
}
export const fmtTemp = (t: number) => `${Number.isInteger(t) ? t : t.toFixed(1).replace('.', ',')} °C`

/** Texto do que mudou, para o histórico e o "último comando". */
export function describeChange(prev: AcState, next: AcState): string {
  if (!next.power) return prev.power ? 'Desligar' : 'Reenviar desligado'
  const out: string[] = []
  if (!prev.power) out.push('Ligar')
  if (prev.mode !== next.mode || !prev.power) out.push(MODE_NAME[next.mode])
  if (prev.temp !== next.temp || !prev.power) out.push(fmtTemp(next.temp))
  if (prev.fan !== next.fan) out.push(`Ventilação ${FAN_NAME[next.fan].toLowerCase()}`)
  if (prev.swingV !== next.swingV) out.push(`Aleta vertical: ${SWING_V_NAME[next.swingV].toLowerCase()}`)
  if (prev.swingH !== next.swingH) out.push(`Aleta horizontal: ${SWING_H_NAME[next.swingH].toLowerCase()}`)
  for (const f of Object.keys(FEATURE_NAME) as Feature[]) if (prev[f] !== next[f]) out.push(`${FEATURE_NAME[f]} ${next[f] ? 'ligado' : 'desligado'}`)
  return out.join(', ') || 'Reenviar estado'
}
