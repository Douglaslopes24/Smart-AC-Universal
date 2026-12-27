/** Conversões entre formatos de sinal infravermelho. Durações em microssegundos: marca, espaço, marca... */
export interface IrSignal { frequency: number; pulses: number[] }

const TICK = 32.84 // unidade de tempo do Broadlink

export function signalToBroadlink({ pulses }: IrSignal, repeat = 0): Uint8Array {
  const body: number[] = []
  // Precisa terminar em espaço para o emissor desligar o LED.
  const list = pulses.length % 2 ? [...pulses, 100000] : pulses
  for (const p of list) {
    const t = Math.max(1, Math.min(0xffff, Math.round(p / TICK)))
    if (t > 255) body.push(0, t >> 8)
    body.push(t & 0xff)
  }
  return Uint8Array.from([0x26, repeat, body.length & 0xff, body.length >> 8, ...body])
}

export function broadlinkToSignal(data: Uint8Array): IrSignal {
  if (data[0] !== 0x26) throw new Error('O código não é infravermelho')
  const end = Math.min(data.length, 4 + data[2] + data[3] * 256)
  const pulses: number[] = []
  for (let i = 4; i < end; ) {
    let t = data[i++]
    if (t === 0) { t = data[i] * 256 + data[i + 1]; i += 2 }
    if (!Number.isFinite(t)) break
    pulses.push(Math.round(t * TICK))
  }
  return { frequency: 38000, pulses }
}

export const fromBase64 = (s: string) => Uint8Array.from(atob(s.replace(/\s/g, '')), (c) => c.charCodeAt(0))
export const toBase64 = (b: Uint8Array) => {
  let s = ''
  for (const x of b) s += String.fromCharCode(x)
  return btoa(s)
}

/** Aceita "[9000,-4500,...]" ou "9000 4500 ..." (ESPHome, Xiaomi, LIRC). */
export function rawToSignal(raw: string | number[], frequency = 38000): IrSignal {
  const list = Array.isArray(raw) ? raw : (raw.match(/-?\d+/g) ?? []).map(Number)
  return { frequency, pulses: list.map((n) => Math.abs(n)).filter((n) => n > 0) }
}

/** Código Pronto (hexadecimal, tipo 0000). */
export function prontoToSignal(hex: string): IrSignal {
  const w = hex.trim().split(/\s+/).map((x) => parseInt(x, 16))
  if (w[0] !== 0 || w.length < 6 || w.some(Number.isNaN)) throw new Error('Código Pronto inválido')
  const unit = w[1] * 0.241246
  const count = (w[2] || w[3]) * 2
  return { frequency: Math.round(1e6 / unit), pulses: w.slice(4, 4 + count).map((n) => Math.round(n * unit)) }
}

/** Android recusa padrões acima de 2 s e exige inteiros positivos. */
export const signalDuration = (s: IrSignal) => s.pulses.reduce((a, b) => a + b, 0)
