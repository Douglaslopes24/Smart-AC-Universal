import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ColumnChart, niceTop } from '@/components/charts'
import { busiest, dayColumns, hourColumns, rangeOf, sum } from '@/features/analysis/movement'
import { joinMarks, jumpTarget, startsOf, Timeline } from '@/features/recordings/Timeline'
import { describeCounts, directionText, kindName, speedText } from '@/lib/detection'
import { number, setTimezone } from '@/lib/format'
import { contentBox, LiveClock, placeTag, TrackHistory } from '@/lib/track-view'
import type { MovementBucket, SeenTrack, TrackFrame } from '@/lib/types'

const at = (iso: string) => Date.parse(iso)
const HOUR = 3_600_000
beforeEach(() => setTimezone('America/Sao_Paulo'))

describe('nomes do que a IA reconhece', () => {
  it('descreve as quantidades em português, com as pessoas primeiro', () => {
    expect(describeCounts({ car: 1, person: 2 })).toBe('2 pessoas e 1 carro')
    expect(describeCounts({ dog: 1, truck: 2, person: 1 })).toBe('1 pessoa, 2 caminhões e 1 cachorro')
    expect(describeCounts({ person: 0 })).toBe('')
  })
  it('escreve direção e velocidade', () => {
    expect([0, 44, 90, 180, 270, 359].map(directionText)).toEqual([
      'para a direita', 'para a direita', 'vindo para a câmera', 'para a esquerda', 'afastando-se da câmera', 'para a direita',
    ])
    expect(speedText(1.4)).toBe('5 km/h')
  })
  it('não inventa nome para um tipo desconhecido', () => expect(kindName('ufo')).toBe('Objeto'))
})

// ---------------------------------------------------------------- caixas sobre o vídeo

const seen = (id: string, x: number): SeenTrack => ({
  id, n: 1, kind: 'person', score: 0.9, box: [x, 0.2, 0.1, 0.4], seen: true, since: 0, speed: 1, still: 0,
})
const frame = (time: number, tracks: SeenTrack[], age = 80): TrackFrame => ({ camera: 'c', at: time, age, tracks, ended: [] })

describe('caixas sobre o vídeo', () => {
  /** Relógio do navegador 5 s adiantado em relação ao servidor, e 20 ms de rede. */
  const SKEW = 5000
  const send = (history: TrackHistory, message: TrackFrame, delay = 20) => history.add(message, message.at + message.age + delay + SKEW)

  it('mantém por pouco tempo quem está escondido', () => {
    const history = new TrackHistory()
    const show = (at: number, visible: boolean) =>
      history.add({ camera: 'c', at, age: 0, tracks: [{ ...seen('a', 0.5), seen: visible }], ended: [] }, at)
    show(0, true)
    for (const at of [1000, 2000, 3000, 4000, 5000]) show(at, false)
    expect(history.at(2500)).toHaveLength(1)
    expect(history.at(3500)).toHaveLength(0)
    show(6000, true)
    expect(history.at(6000)).toHaveLength(1)
  })
  it('desenha a posição do quadro que está na tela, e não a última recebida', () => {
    const history = new TrackHistory()
    for (let i = 0; i <= 5; i++) send(history, frame(1000 + i * 200, [seen('a', 0.1 + i * 0.02)]))
    // O vídeo mostra o instante entre a terceira e a quarta imagens.
    const [box] = history.at(1000 + 500 + 20 + SKEW)
    expect(box!.box[0]).toBeCloseTo(0.15, 5)
    expect(box!.box[2]).toBeCloseTo(0.1, 5)
    expect(box!.trail.at(-1)![0]).toBeCloseTo(0.2, 5)
  })
  it('um atraso passageiro na rede não desloca as caixas', () => {
    const history = new TrackHistory()
    for (let i = 0; i < 10; i++) send(history, frame(1000 + i * 200, [seen('a', i * 0.01)]), i === 9 ? 900 : 20)
    expect(history.at(1000 + 9 * 200 + 20 + SKEW)[0]!.box[0]).toBeCloseTo(0.09, 5)
  })
  it('quem saiu some na hora certa e quem entrou não aparece antes', () => {
    const history = new TrackHistory()
    send(history, frame(1000, [seen('a', 0.1)]))
    send(history, frame(1200, [seen('b', 0.5)]))
    send(history, frame(1400, []))
    const ids = (time: number) => history.at(time + 20 + SKEW).map((track) => track.id)
    expect([900, 1100, 1300, 1500].map(ids)).toEqual([[], ['a'], ['b'], []])
  })
  it('sem notícias, as caixas somem em poucos segundos', () => {
    const history = new TrackHistory()
    send(history, frame(1000, [seen('a', 0.1)]))
    expect(history.at(1000 + 4000 + SKEW)).toHaveLength(1)
    expect(history.at(1000 + 6000 + SKEW)).toHaveLength(0)
  })
  it('o relógio do vídeo anda liso mesmo com pedaços chegando aos pulos', () => {
    const clock = new LiveClock()
    const errors: number[] = []
    for (let now = 10_000; now < 14_000; now += 16) {
      const edge = Math.floor((now - 10_000) / 200) * 0.2 // um pedaço a cada 200 ms
      const position = Math.max(0, (now - 10_000) / 1000 - 0.5) // meio segundo de folga
      if (now > 12_000) errors.push(Math.abs(clock.shown(now, edge, position) - (now - 500)))
      else clock.shown(now, edge, position)
    }
    expect(Math.max(...errors)).toBeLessThan(40)
  })
  it('o instante é o da chegada do quadro, e não muda enquanto ele está na tela', () => {
    const clock = new LiveClock()
    const errors: number[] = []
    let last = -1
    // 10 quadros por segundo. O quadro ``n`` chega em ``n * 100`` ms e faz o vídeo crescer até ``(n + 1) * 0.1`` s.
    for (let now = 0; now < 4000; now += 16) {
      const position = Math.max(0, now / 1000 - 0.3)
      const number = Math.floor(position * 10 + 1e-6)
      if (number !== last) clock.presented(number / 10)
      last = number
      const shown = clock.shown(now, (Math.floor(now / 100) + 1) * 0.1, position)
      if (now > 1000) errors.push(Math.abs(shown - number * 100))
    }
    expect(Math.max(...errors)).toBeLessThan(20)
  })
  it('os nomes não ficam uns sobre os outros', () => {
    const view = { x: 0, y: 0, w: 400, h: 300 }
    const box = { x: 100, y: 100, w: 30, h: 80 }
    const first = placeTag(box, 80, 20, view, [])!
    expect(first.y).toBe(78)
    const second = placeTag({ ...box, x: 110 }, 80, 20, view, [first])!
    expect(second.y).toBe(182)
    const third = placeTag({ ...box, x: 120 }, 80, 20, view, [first, second])!
    expect(third.y).toBe(102)
    expect(placeTag({ ...box, x: 125 }, 80, 20, view, [first, second, third])).toBeNull()
    // No alto da imagem não cabe em cima. Na borda, o nome continua inteiro.
    expect(placeTag({ x: 380, y: 5, w: 20, h: 60 }, 80, 20, view, [])).toEqual({ x: 320, y: 67, w: 80, h: 20 })
  })
  it('recomeça quando o vídeo é reaberto do zero', () => {
    const clock = new LiveClock()
    clock.shown(100_000, 80, 79.5)
    expect(clock.shown(101_000, 0.2, 0)).toBeCloseTo(101_000 - 200, 0)
  })
  it('desconta as faixas pretas', () => {
    const { x, y, w, h } = contentBox(1000, 500, 640, 480)
    expect([x, Math.abs(y), w, h].map(Math.round)).toEqual([167, 0, 667, 500])
  })
})

// ---------------------------------------------------------------- análise

const bucket = (start: string, passages: number, kind = 'person', peak = 1): MovementBucket => ({ start, kind, passages, peak, seconds: passages * 10 })

describe('movimento por hora e por dia', () => {
  const rows = [
    bucket('2026-05-10T12:00:00Z', 3, 'person', 2),
    bucket('2026-05-10T20:00:00Z', 7),
    bucket('2026-05-10T20:00:00Z', 2, 'car'),
    bucket('2026-05-10T20:00:00Z', 1, 'truck'),
  ]
  it('uma coluna por hora do local, sem valor para o que ainda não aconteceu', () => {
    const columns = hourColumns('2026-05-10', rows, 'person', at('2026-05-10T20:30:00Z'))
    expect(columns).toHaveLength(24)
    expect(columns[9]).toMatchObject({ label: '9h', name: '9h às 10h', value: 3, detail: 'até 2 ao mesmo tempo' })
    expect(columns[17]!.value).toBe(7)
    expect(columns[18]!.value).toBeNull()
    expect(busiest(columns)?.name).toBe('17h às 18h')
    expect(columns[23]!.name).toBe('23h às 0h')
  })
  it('soma os tipos do mesmo grupo', () => {
    expect(sum(rows, 'vehicle')).toEqual({ passages: 3, peak: 1, seconds: 30 })
    expect(busiest(hourColumns('2026-05-10', [], 'person', Infinity))).toBeUndefined()
  })
  it('períodos maiores terminam no dia escolhido', () => {
    const columns = dayColumns('7', '2026-05-10', [bucket('2026-05-10T03:00:00Z', 4), bucket('2026-05-04T03:00:00Z', 1)], 'person')
    expect(columns.map((column) => column.value)).toEqual([1, 0, 0, 0, 0, 0, 4])
    const { from, to } = rangeOf('7', '2026-05-10')
    expect((to - from) / HOUR).toBe(7 * 24)
  })
  it('o eixo termina em um número redondo e par', () => {
    expect([0, 3, 5, 7, 11, 23, 87, 240].map(niceTop)).toEqual([4, 4, 6, 8, 20, 40, 100, 400])
  })
  it('as colunas funcionam com mouse e teclado', () => {
    const choose = vi.fn()
    const columns = hourColumns('2026-05-10', rows, 'person', at('2026-05-10T20:30:00Z'))
    render(<ColumnChart columns={columns} format={number} label="Passagens" selected={null} every={3} onSelect={choose} />)
    const five = screen.getByRole('button', { name: '17h às 18h: 7' })
    expect(five.tabIndex).toBe(0)
    act(() => five.focus())
    expect(screen.getByText('17h às 18h')).toBeTruthy()
    for (let i = 0; i < 8; i++) fireEvent.keyDown(document.activeElement!, { key: 'ArrowLeft' })
    expect(document.activeElement).toBe(screen.getByRole('button', { name: '9h às 10h: 3, até 2 ao mesmo tempo' }))
    fireEvent.click(document.activeElement!)
    expect(choose).toHaveBeenCalledWith(columns[9]!.key)
    expect(screen.getByRole<HTMLButtonElement>('button', { name: /^18h/ }).disabled).toBe(true)
  })
})

// ---------------------------------------------------------------- linha do tempo

describe('pessoas na linha do tempo', () => {
  const people: [number, number][] = [[10_000, 12_000], [13_000, 20_000], [60_000, 61_000]]
  it('junta o que não caberia na tela', () => {
    expect(joinMarks(people, 2000)).toEqual([[10_000, 20_000], [60_000, 61_000]])
    expect(joinMarks(people, 0)).toHaveLength(3)
  })
  it('vai de pessoa em pessoa', () => {
    const stops = startsOf(people, [[0, 100_000]])
    expect(stops).toEqual([8000, 11_000, 58_000])
    expect(jumpTarget(stops, null, 1)).toBe(8000)
    expect(jumpTarget(stops, null, -1)).toBe(58_000)
    expect(jumpTarget(stops, 8000, 1)).toBe(11_000)
    // Dois segundos depois de chegar em uma, "anterior" leva à de antes.
    expect(jumpTarget(stops, 60_000, -1)).toBe(11_000)
    expect(jumpTarget(stops, 59_000, 1)).toBeUndefined()
  })
  it('só para onde há gravação', () => {
    // Nada gravado até 15 s: a primeira pessoa fica de fora, e a segunda é vista a partir daí.
    expect(startsOf(people, [[15_000, 30_000]])).toEqual([15_000])
  })
  it('mostra as marcas e leva o vídeo até a próxima pessoa', () => {
    const seek = vi.fn()
    const start = '2026-05-10T12:00:00Z'
    render(
      <Timeline
        day="2026-05-10" data={{ spans: [{ started_at: '2026-05-10T11:00:00Z', ended_at: '2026-05-10T13:00:00Z' }], locks: [], clips: [] }} at={null} jumps={0} now={at('2026-05-10T20:00:00Z')} selection={null} onSeek={seek}
        marks={[
          { group: 'person', started_at: start, ended_at: '2026-05-10T12:00:30Z', count: 1 },
          { group: 'vehicle', started_at: start, ended_at: '2026-05-10T12:00:10Z', count: 1 },
        ]}
      />,
    )
    expect(document.querySelectorAll('[data-mark=person]')).toHaveLength(1)
    expect(document.querySelectorAll('[data-mark=other]')).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Próxima pessoa' }))
    expect(seek).toHaveBeenCalledWith(at(start) - 2000)
  })
})
