import type { AcState, Capabilities, Fan, Mode } from '../state/types.ts'
import { CommError, type HttpRequest, type HttpResponse } from '../platform/types.ts'

/** API local HTTP dos adaptadores Daikin BRP069A/B e compatíveis. */
type Http = (r: HttpRequest) => Promise<HttpResponse>
export type DaikinValues = Record<string, string>

export function parseDaikin(body: string): DaikinValues {
  const out: DaikinValues = {}
  for (const m of body.matchAll(/(\w+)=([^=]*)(?:,|$)/g)) out[m[1]] = m[2]
  if (!out.ret) throw new CommError('protocol', 'Resposta inesperada do aparelho Daikin')
  if (out.ret !== 'OK') throw new CommError('refused', `O aparelho recusou o pedido (${out.ret})`)
  if (out.name) { try { out.name = decodeURIComponent(out.name) } catch { /* nome fora do padrão */ } }
  return out
}
const MODE_OUT: Record<Mode, string> = { auto: '0', dry: '2', cool: '3', heat: '4', fan: '6' }
const MODE_IN: Record<string, Mode> = { 0: 'auto', 1: 'auto', 7: 'auto', 2: 'dry', 3: 'cool', 4: 'heat', 6: 'fan' }
const FAN_OUT: Record<Fan, string> = { auto: 'A', min: '3', low: '4', medium: '5', mediumHigh: '6', high: '6', max: '7' }
const FAN_IN: Record<string, Fan> = { A: 'auto', B: 'auto', 3: 'min', 4: 'low', 5: 'medium', 6: 'high', 7: 'max' }

export const DAIKIN_CAPS: Capabilities = {
  modes: ['auto', 'cool', 'heat', 'dry', 'fan'], fans: ['auto', 'min', 'low', 'medium', 'high', 'max'],
  temp: { min: 16, max: 32, step: 0.5 }, swingV: ['off', 'auto'], swingH: ['off', 'auto'], features: ['turbo', 'eco', 'quiet'],
}

export class DaikinClient {
  readonly host: string
  private http: Http
  constructor(http: Http, host: string) { this.http = http; this.host = host }

  private async get(path: string, params?: Record<string, string>): Promise<DaikinValues> {
    const q = params ? '?' + Object.entries(params).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&') : ''
    const r = await this.http({ url: `http://${this.host}/${path}${q}`, timeoutMs: 5000 })
    if (r.status === 403) throw new CommError('auth', 'O adaptador Daikin exige autorização')
    if (r.status === 404) throw new CommError('unsupported', 'Este adaptador Daikin não tem controle local')
    if (r.status !== 200) throw new CommError('protocol', `O aparelho respondeu com o código ${r.status}`)
    return parseDaikin(r.body)
  }

  basicInfo() { return this.get('common/basic_info') }

  async capabilities(): Promise<Capabilities> {
    const m = await this.get('aircon/get_model_info').catch(() => ({}) as DaikinValues)
    const c = JSON.parse(JSON.stringify(DAIKIN_CAPS)) as typeof DAIKIN_CAPS
    if (m.en_frate === '0') c.fans = ['auto']
    if (m.en_fdir === '0') { c.swingV = []; c.swingH = [] }
    if (m.s_fdir === '1') c.swingH = []
    if (m.en_spmode === '0') c.features = ['quiet']
    return c
  }

  async read(): Promise<AcState> {
    const c = await this.get('aircon/get_control_info')
    const s = await this.get('aircon/get_sensor_info').catch(() => ({}) as DaikinValues)
    const room = parseFloat(s.htemp), temp = parseFloat(c.stemp), adv = (c.adv ?? '').split('/')
    return {
      power: c.pow === '1', mode: MODE_IN[c.mode] ?? 'auto', temp: Number.isFinite(temp) ? temp : 24, fan: FAN_IN[c.f_rate] ?? 'auto',
      swingV: c.f_dir === '1' || c.f_dir === '3' ? 'auto' : 'off', swingH: c.f_dir === '2' || c.f_dir === '3' ? 'auto' : 'off',
      quiet: c.f_rate === 'B', turbo: adv.includes('2'), eco: adv.includes('12'), sleep: false, light: true, ionizer: false, clean: false,
      beep: false, followMe: false, windFree: false, roomTemp: Number.isFinite(room) ? room : null,
    }
  }

  async write(next: AcState): Promise<void> {
    // O adaptador exige todos os campos; parte-se sempre do estado atual dele.
    const now = await this.get('aircon/get_control_info')
    const mode = MODE_IN[now.mode] === next.mode ? now.mode : MODE_OUT[next.mode]
    const noTemp = next.mode === 'dry' || next.mode === 'fan'
    const params: Record<string, string> = {
      pow: next.power ? '1' : '0', mode, stemp: noTemp ? (now[`dt${mode}`] ?? now.stemp) : next.temp.toFixed(1),
      shum: now[`dh${mode}`] ?? now.shum ?? '0',
    }
    if (now.f_rate !== undefined) params.f_rate = next.quiet ? 'B' : FAN_OUT[next.fan]
    if (now.f_dir !== undefined) params.f_dir = String((next.swingV !== 'off' ? 1 : 0) + (next.swingH !== 'off' ? 2 : 0))
    await this.get('aircon/set_control_info', params)
    const adv = (now.adv ?? '').split('/'), special: [string, boolean, boolean][] = [['1', adv.includes('2'), next.turbo], ['2', adv.includes('12'), next.eco]]
    for (const [kind, was, want] of special) if (was !== want && next.power) {
      await this.get('aircon/set_special_mode', { spmode_kind: kind, set_spmode: want ? '1' : '0' })
    }
  }
}
export const DAIKIN_UDP_PORT = 30050
export const DAIKIN_HELLO = new TextEncoder().encode('DAIKIN_UDP/common/basic_info')
