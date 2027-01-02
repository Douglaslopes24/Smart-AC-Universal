/**
 * Casa as posições vindas da análise com o quadro que está na tela.
 *
 * O vídeo ao vivo aparece com um pouco de atraso, e a análise de cada imagem chega por outro caminho, com outro
 * atraso. Desenhar a última posição recebida deixaria as caixas à frente das pessoas. Por isso as posições ficam
 * guardadas por alguns segundos, com o horário da imagem, e são desenhadas as do quadro mostrado.
 */

import type { SeenTrack, TrackFrame } from './types'

/** Sem notícia por este tempo, a caixa some. Uma cena parada é conferida a cada 3 segundos. */
const HOLD_MS = 4500
/** Quem está escondido é desenhado onde deve estar. Depois deste tempo, isso já seria um palpite. */
const LOST_MS = 3000
const KEEP_MS = 15_000
const TRAIL_MS = 6000
const SAMPLES = 60

export interface Drawn extends SeenTrack {
  /** Por onde passou nos últimos segundos: pontos no chão, do mais antigo ao atual. */
  trail: [number, number][]
}

interface Moment {
  stamp: number
  tracks: Map<string, SeenTrack>
}

const mix = (a: number, b: number, part: number) => a + (b - a) * part
/** Altura dos pés: a base da caixa, ou um pouco abaixo quando as pernas estão escondidas. */
const ground = ({ box, foot }: SeenTrack): number => foot ?? box[1] + box[3]
const step = (track: SeenTrack): [number, number] => [track.box[0] + track.box[2] / 2, ground(track)]

export class TrackHistory {
  private moments: Moment[] = []
  private delays: number[] = []

  /** ``arrived`` é o relógio do navegador na chegada do aviso. */
  add(frame: TrackFrame, arrived: number): void {
    // Diferença entre os dois relógios mais o tempo de viagem. A menor das últimas é a que teve menos espera na rede.
    this.delays = [...this.delays.slice(1 - SAMPLES), arrived - frame.at - frame.age]
    const last = this.moments.at(-1)?.stamp ?? -Infinity
    const stamp = Math.max(frame.at + Math.min(...this.delays), last + 1)
    this.moments = this.moments.filter((moment) => moment.stamp > stamp - KEEP_MS)
    this.moments.push({ stamp, tracks: new Map(frame.tracks.map((track) => [track.id, track])) })
  }

  /** O que desenhar sobre a imagem feita no instante ``time``, pelo relógio do navegador. */
  at(time: number): Drawn[] {
    let index = this.moments.length - 1
    while (index >= 0 && this.moments[index]!.stamp > time) index--
    const now = this.moments[index]
    if (!now) return []
    const next = this.moments[index + 1]
    if (!next && time - now.stamp > HOLD_MS) return []
    const part = next ? (time - now.stamp) / (next.stamp - now.stamp) : 0
    const past = this.moments.slice(0, index + 1)
    return [...now.tracks.values()].flatMap((track) => {
      if (!track.seen) {
        const last = past.findLast((moment) => moment.tracks.get(track.id)?.seen)
        if (!last || time - last.stamp > LOST_MS) return []
      }
      const after = next?.tracks.get(track.id)
      const box = after ? (track.box.map((value, side) => mix(value, after.box[side]!, part)) as SeenTrack['box']) : track.box
      const current = { ...track, box, foot: after ? mix(ground(track), ground(after), part) : ground(track) }
      const trail = past
        .filter((moment) => moment.stamp > time - TRAIL_MS)
        .flatMap((moment) => (moment.tracks.has(track.id) ? [step(moment.tracks.get(track.id)!)] : []))
      return [{ ...current, trail: [...trail, step(current)] }]
    })
  }

  clear(): void {
    this.moments = []
  }
}

/** Descobre em que instante foi feita a imagem que o vídeo ao vivo está mostrando. */
export class LiveClock {
  private offset: number | null = null
  private frame: number | null = null
  private length = 0

  /** O navegador trocou o quadro na tela. ``time`` é o horário dele, em segundos do vídeo. */
  presented(time: number): void {
    const step = this.frame === null ? 0 : time - this.frame
    this.frame = time
    // Quadros pulados fazem o intervalo parecer maior. Vale o menor, que sobe devagar se a câmera mudar de ritmo.
    if (step > 0 && step < 1) this.length = this.length && step > this.length ? this.length + (step - this.length) * 0.02 : step
  }

  /** ``edge`` é o fim do que já chegou e ``position`` o ponto que está na tela, em segundos do vídeo. */
  shown(now: number, edge: number, position: number): number {
    const seen = now - edge * 1000
    // O fim do vídeo avança aos pulos. A menor diferença é a do pedaço que acabou de chegar. Ela sobe devagar
    // para acompanhar os relógios, e recomeça quando o vídeo é reaberto.
    if (this.offset === null || seen < this.offset || seen > this.offset + 1500) this.offset = seen
    else this.offset += (seen - this.offset) * 0.002
    // Um quadro fica na tela enquanto dura, mas foi feito em um instante só. Como ele chega inteiro e o vídeo cresce
    // com ele, o instante é o do fim da sua duração.
    const frame = this.frame !== null && Math.abs(position - this.frame) < 1 ? this.frame + this.length : position
    return frame * 1000 + this.offset
  }
}

export interface Area {
  x: number
  y: number
  w: number
  h: number
}

/** Primeiro lugar livre para o nome: acima da caixa, abaixo ou por dentro. Sem lugar, a caixa fica sem nome. */
export function placeTag(box: Area, width: number, height: number, view: Area, taken: Area[]): Area | null {
  const x = Math.max(view.x, Math.min(box.x - 1, view.x + view.w - width))
  for (const y of [box.y - height - 2, box.y + box.h + 2, box.y + 2]) {
    if (y < view.y || y + height > view.y + view.h) continue
    if (taken.every((other) => x >= other.x + other.w || other.x >= x + width || y >= other.y + other.h || other.y >= y + height))
      return { x, y, w: width, h: height }
  }
  return null
}

/** Área ocupada pela imagem dentro do elemento de vídeo, sem as faixas pretas. */
export function contentBox(width: number, height: number, videoWidth: number, videoHeight: number): Area {
  const scale = Math.min(width / videoWidth, height / videoHeight)
  const [w, h] = [videoWidth * scale, videoHeight * scale]
  return { x: (width - w) / 2, y: (height - h) / 2, w, h }
}
