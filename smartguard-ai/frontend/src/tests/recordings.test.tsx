import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { DayPicker } from '@/features/recordings/DayPicker'
import { selectionOf } from '@/features/recordings/KeepPanel'
import { ticks, Timeline, windowAt } from '@/features/recordings/Timeline'
import { dayCount, dayName, length, setTimezone } from '@/lib/format'
import { photoName } from '@/lib/photo'
import { countRecording } from '@/lib/recordings'
import { instantOf, parsePlaylist, positionOf } from '@/lib/replay'
import type { Camera, RecordingStatus, RecordingTimeline } from '@/lib/types'
import { clockField, dayBounds, dayOf, instantAt, monthGrid, parseClock, secondsOfDay, shiftDay, shiftMonth } from '@/lib/zoned'

const at = (iso: string) => Date.parse(iso)
const HOUR = 3_600_000

beforeEach(() => setTimezone('America/Sao_Paulo'))

describe('horário do local', () => {
  it('usa o dia do local, e não o do servidor nem o do aparelho', () => {
    expect(dayOf(at('2026-05-10T02:59:59Z'))).toBe('2026-05-09')
    expect(dayBounds('2026-05-10').map((time) => new Date(time).toISOString())).toEqual([
      '2026-05-10T03:00:00.000Z',
      '2026-05-11T03:00:00.000Z',
    ])
    expect(clockField(at('2026-05-10T17:03:20Z'))).toBe('14:03:20')
    expect(secondsOfDay(at('2026-05-10T03:00:05Z'))).toBe(5)
  })
  it('acerta os dias de 23 e de 25 horas da mudança de horário', () => {
    setTimezone('America/New_York')
    const hours = (day: string) => {
      const [begin, end] = dayBounds(day)
      return (end - begin) / HOUR
    }
    expect(hours('2026-03-08')).toBe(23)
    expect(hours('2026-11-01')).toBe(25)
    expect(clockField(instantAt('2026-03-08', 14 * 3600))).toBe('14:00:00')
    expect(clockField(instantAt('2026-11-01', 14 * 3600))).toBe('14:00:00')
  })
  it('anda por dias e meses na virada do ano', () => {
    expect(shiftDay('2026-12-31', 1)).toBe('2027-01-01')
    expect(shiftMonth('2026-12', 1)).toBe('2027-01')
    expect(shiftMonth('2026-01', -1)).toBe('2025-12')
    expect(dayName('2026-12-31')).toBe('quinta-feira, 31 de dezembro')
  })
  it('monta o calendário em semanas que começam no domingo', () => {
    const weeks = monthGrid('2026-05')
    expect(weeks[0]!.map((cell) => cell?.number ?? null)).toEqual([null, null, null, null, null, 1, 2])
    expect(weeks.flat().filter(Boolean)).toHaveLength(31)
    expect(weeks.every((week) => week.length === 7)).toBe(true)
  })
  it('lê horários digitados', () => {
    expect(parseClock('02:34')).toBe(9240)
    expect(parseClock('23:59:59')).toBe(86_399)
    for (const text of ['', '24:00', '9h', '12:60']) expect(parseClock(text)).toBeNull()
  })
  it('escreve a duração de um trecho', () => {
    expect([0.4, 1, 1.2, 1.6, 15].map(dayCount)).toEqual(['menos de 1 dia', '1 dia', '1 dia', '2 dias', '15 dias'])
    expect([0, 5, 60, 65, 3600, 3725].map(length)).toEqual(['0 s', '5 s', '1 min', '1 min 5 s', '1 h', '1 h 2 min 5 s'])
  })
})

describe('reprodução pelo horário real', () => {
  // Dois pedaços seguidos, uma falha de 30 s na gravação e mais um pedaço.
  const pieces = parsePlaylist(
    `#EXTM3U
#EXT-X-PROGRAM-DATE-TIME:2026-05-10T12:00:00.000Z
#EXTINF:10.000,
/a.ts
#EXT-X-PROGRAM-DATE-TIME:2026-05-10T12:00:10.000Z
#EXTINF:10.000,
/b.ts
#EXT-X-DISCONTINUITY
#EXT-X-PROGRAM-DATE-TIME:2026-05-10T12:00:50.000Z
#EXTINF:8.500,
/c.ts
#EXT-X-ENDLIST`,
  )
  it('acha a posição no vídeo de cada instante', () => {
    expect(positionOf(pieces, at('2026-05-10T12:00:13Z'))).toBe(13)
    expect(positionOf(pieces, at('2026-05-10T12:00:52Z'))).toBe(22)
  })
  it('pula para a próxima imagem quando faltou gravação, e avisa quando não há mais nada', () => {
    expect(positionOf(pieces, at('2026-05-10T12:00:30Z'))).toBe(20)
    expect(positionOf(pieces, at('2026-05-10T11:59:00Z'))).toBe(0)
    expect(positionOf(pieces, at('2026-05-10T12:01:00Z'))).toBeNull()
    expect(positionOf([], 0)).toBeNull()
  })
  it('mostra o horário verdadeiro depois da falha', () => {
    expect(instantOf(pieces, 13)).toBe(at('2026-05-10T12:00:13Z'))
    expect(instantOf(pieces, 20.5)).toBe(at('2026-05-10T12:00:50.5Z'))
    expect(instantOf(pieces, 99)).toBe(at('2026-05-10T12:00:58.5Z'))
    expect(instantOf([], 1)).toBeNull()
  })
  it('dá à foto o nome da câmera e a hora da imagem', () => {
    expect(photoName('Portão da frente', new Date(2026, 4, 10, 14, 3, 20).getTime())).toBe('portao-da-frente_2026-05-10_14-03-20.jpg')
  })
})

describe('linha do tempo', () => {
  const day = '2026-05-10'
  const [begin, end] = [at('2026-05-10T03:00:00Z'), at('2026-05-11T03:00:00Z')]
  const data: RecordingTimeline = {
    spans: [
      { started_at: '2026-05-10T03:00:00Z', ended_at: '2026-05-10T09:00:00Z' },
      { started_at: '2026-05-10T15:00:00Z', ended_at: '2026-05-10T21:00:00Z' },
    ],
    locks: [],
    clips: [],
  }
  it('escolhe marcas redondas que cabem na largura', () => {
    expect(ticks(begin, end, begin, 12).step).toBe(2 * HOUR)
    expect(ticks(begin, end, begin, 5).step).toBe(6 * HOUR)
    const { step, times } = ticks(begin + 61_000, begin + 661_000, begin, 12)
    expect(step).toBe(60_000)
    expect(times[0]).toBe(begin + 120_000)
  })
  it('não deixa a janela sair do dia', () => {
    expect(windowAt(begin - HOUR, HOUR, [begin, end])).toBe(begin)
    expect(windowAt(end, HOUR, [begin, end])).toBe(end - HOUR)
  })
  it('anda pelo teclado e diz o horário a quem usa leitor de tela', () => {
    const seek = vi.fn()
    const cursor = at('2026-05-10T15:00:00Z')
    render(<Timeline day={day} data={data} at={cursor} jumps={0} now={end + HOUR} selection={null} onSeek={seek} />)
    const slider = screen.getByRole('slider', { name: 'Linha do tempo' })
    expect(slider.getAttribute('aria-valuetext')).toBe('12:00:00')
    for (const key of ['ArrowRight', 'PageDown', 'Home', 'End', 'a']) fireEvent.keyDown(slider, { key })
    expect(seek.mock.calls.flat()).toEqual([cursor + 10_000, cursor - 600_000, begin, at('2026-05-10T20:59:50Z')])
  })
  it('não desenha como falha o que ainda não aconteceu', () => {
    const { container } = render(
      <Timeline day={day} data={data} at={null} jumps={0} now={begin + 6 * HOUR} selection={null} onSeek={() => {}} />,
    )
    expect(container.querySelector<HTMLElement>('.bg-deep')!.style.width).toBe('25%')
    expect(screen.getByRole('slider').getAttribute('aria-valuetext')).toBe('Nenhum horário escolhido')
  })
})

describe('guardar um trecho', () => {
  it('entende um período que passa da meia-noite', () => {
    const chosen = selectionOf('2026-05-10', '23:50:00', '00:10:00')!
    expect((chosen.to - chosen.from) / 60_000).toBe(20)
    expect(new Date(chosen.from).toISOString()).toBe('2026-05-11T02:50:00.000Z')
  })
  it('espera os dois horários', () => {
    expect(selectionOf('2026-05-10', '10:00', '')).toBeNull()
    expect(selectionOf('2026-05-10', '10:00', '10:00')).toBeNull()
  })
})

describe('calendário', () => {
  it('só abre dias que têm gravação', () => {
    const change = vi.fn()
    render(<DayPicker day="2026-05-10" days={['2026-05-08', '2026-05-10']} onChange={change} />)
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Próximo dia' }).disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Dia anterior' }))
    fireEvent.click(screen.getByRole('button', { name: /Escolher outro dia/ }))
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'sábado, 9 de maio' }).disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'sexta-feira, 8 de maio' }))
    expect(change.mock.calls).toEqual([['2026-05-08'], ['2026-05-08']])
  })
})

describe('situação da gravação', () => {
  it('conta só as câmeras que deveriam gravar', () => {
    const camera = (id: string, enabled = true) => ({ id, enabled }) as Camera
    const status = (state: RecordingStatus['state'], mode: RecordingStatus['mode'] = 'continuous') => ({ state, mode }) as RecordingStatus
    const list = [camera('a'), camera('b'), camera('c'), camera('d', false), camera('nova')]
    const found = countRecording(list, {
      cameras: { a: status('recording'), b: status('waiting'), c: status('off', 'off') },
      unknown: status('unknown'),
    })
    expect([found.wanted, found.recording, found.stopped.map((item) => item.id)]).toEqual([3, 1, ['b', 'nova']])
  })
})
