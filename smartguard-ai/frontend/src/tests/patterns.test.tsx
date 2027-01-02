import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { patternSpans, timeColumns } from '@/features/analysis/spans'
import { setTimezone } from '@/lib/format'
import { averages, peakOf, stayLabel } from '@/lib/patterns'
import type { Repeats, Rhythm, Stays } from '@/lib/types'
import { dayOf, instantAt, shiftDay } from '@/lib/zoned'
import { camera, fake, me, openPanel, reply, usePanelServer } from './painel'

// O mesmo fuso do local de teste: os dias daqui e os do painel precisam ser os mesmos.
setTimezone('America/Sao_Paulo')

const rhythm = (changes: Partial<Rhythm> = {}): Rhythm => ({
  // 1º de janeiro de 2027 é uma sexta-feira.
  first: '2026-12-05', last: '2027-01-01', days: [4, 4, 4, 4, 4, 2, 0],
  slots: [
    { weekday: 0, hour: 18, kind: 'person', passages: 10 },
    { weekday: 0, hour: 18, kind: 'car', passages: 40 },
    { weekday: 5, hour: 9, kind: 'person', passages: 3 },
  ],
  ...changes,
})

describe('contas da página de padrões', () => {
  it('divide o movimento pelos dias que foram mesmo observados', () => {
    const people = averages(rhythm(), 'person')
    expect(people[0]![18]).toBe(2.5)
    expect(people[5]![9]).toBe(1.5)
    expect(people[0]![17]).toBe(0)
    // Nenhum domingo foi observado: não é a mesma coisa que nenhum movimento.
    expect(people[6]!.every((value) => value === null)).toBe(true)
    expect(averages(rhythm(), 'vehicle')[0]![18]).toBe(10)
    expect(peakOf(people)).toEqual({ weekday: 0, hour: 18, value: 2.5 })
    expect(peakOf(averages(rhythm(), 'animal'))).toBeUndefined()
  })

  it('escreve as faixas de tempo sem repetir a unidade', () => {
    const steps = [10, 30, 60, 180, 600, 1800]
    expect(steps.concat(0).map((_, index) => stayLabel(steps, index))).toEqual([
      'até 10 s', 'de 10 a 30 s', 'de 30 s a 1 min', 'de 1 a 3 min', 'de 3 a 10 min', 'de 10 a 30 min', 'mais de 30 min',
    ])
  })

  it('junta os dias em semanas quando o período é longo', () => {
    const at = (day: string) => new Date(instantAt(day, 0)).toISOString()
    const times = [
      { start: at('2027-01-01'), count: 2 }, { start: at('2026-12-26'), count: 3 }, { start: at('2026-12-25'), count: 5 },
    ]
    const weeks = timeColumns(patternSpans[2]!, '2027-01-01', times)
    expect(weeks).toHaveLength(13)
    expect(weeks.at(-1)).toMatchObject({ key: '2026-12-26', name: '26/12 a 01/01', value: 5 })
    expect(weeks.at(-2)!.value).toBe(5)
    const days = timeColumns(patternSpans[0]!, '2027-01-01', times)
    expect(days.map(({ label }) => label)).toEqual(['sáb', 'dom', 'seg', 'ter', 'qua', 'qui', 'sex'])
    expect(days.map(({ value }) => value)).toEqual([3, 0, 0, 0, 0, 0, 2])
  })
})

describe('página de padrões', () => {
  usePanelServer()
  const other = { ...camera, id: 'c2', name: 'Garagem' }
  const today = dayOf(Date.now())
  const stays: Stays = {
    kept_days: 30, steps: [10, 30, 60, 180, 600, 1800], counts: [3, 5, 1, 0, 0, 0, 1], median: 17.4,
    longest: [{
      id: 't1', camera_id: 'c1', engine: 'native', kind: 'person', score: 0.9, started_at: '2026-12-30T12:00:00Z', ended_at: '2026-12-30T12:45:30Z',
      active: false, still_ms: 0, distance: 3, top_speed: 1, heading: null, photo: false,
    } as unknown as Stays['longest'][number]],
  }
  const repeats: Repeats = {
    times: [{ start: new Date(instantAt(shiftDay(today, -2), 0)).toISOString(), count: 2 }],
    places: [
      { camera_id: 'c1', camera_name: 'Nome antigo', zone_id: 'z1', zone_name: 'Calçada', rule: 'repeated', events: 2, most: 7, interval: 150.4 },
    ],
  }
  const asked: URL[] = []
  const spy = (body: unknown) => (_: unknown, url: URL): [number, unknown] => {
    asked.push(url)
    return [200, body]
  }

  beforeEach(() => {
    asked.length = 0
    fake.routes['GET /api/v1/auth/me'] = reply({ ...me, permissions: ['live.view', 'analytics.view', 'incidents.view', 'settings.manage'] })
    fake.routes['GET /api/v1/cameras'] = reply([camera, other])
    fake.routes['GET /api/v1/analysis/rhythm'] = spy(rhythm())
    fake.routes['GET /api/v1/analysis/stays'] = spy(stays)
    fake.routes['GET /api/v1/analysis/repeats'] = spy(repeats)
    fake.routes['GET /api/v1/analysis/cameras'] = spy([
      { camera_id: 'c1', levels: { suspect: 2, critical: 1, info: 4 }, incidents: 3, watched: 1000, offline: 0, drops: 0 },
      { camera_id: 'c2', levels: {}, incidents: 0, watched: 1000, offline: 5400, drops: 2 },
    ])
    fake.routes['GET /api/v1/tracks/cameras'] = spy([{ camera_id: 'c1', kind: 'person', passages: 50, peak: 4, seconds: 100 }])
    fake.routes['GET /api/v1/behavior/rules'] = reply([{ key: 'repeated', label: 'Passagens repetidas', family: 'behavior' }])
  })

  it('diz qual é a hora de pico e abre o dia mais recente dela', async () => {
    await openPanel('/analise/padroes?camera=c1')
    expect(await screen.findByText(/O pico é às segundas, das 18h às 19h: 2,5 passagens de pessoas, em média/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'segunda-feira, 18h às 19h: 2,5 passagens' }))
    // A última segunda antes de 1º de janeiro de 2027.
    const link = new URL(screen.getByRole('link', { name: 'Ver em 28/12/2026' }).getAttribute('href')!, 'http://painel')
    expect(link.pathname).toBe('/analise')
    expect(link.searchParams.get('dia')).toBe('2026-12-28')
    expect(link.searchParams.get('camera')).toBe('c1')
    expect(new Date(Number(link.searchParams.get('hora'))).toISOString()).toBe('2026-12-28T21:00:00.000Z')
    expect(screen.getByRole('button', { name: 'domingo, 3h às 4h: sem registro' })).toBeTruthy()
  })

  it('anda pelas horas com as setas do teclado', async () => {
    await openPanel('/analise/padroes')
    const first = await screen.findByRole('button', { name: 'segunda-feira, 0h às 1h: 0 passagens' })
    first.focus()
    fireEvent.keyDown(first, { key: 'ArrowRight' })
    expect(document.activeElement?.getAttribute('aria-label')).toBe('segunda-feira, 1h às 2h: 0 passagens')
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowDown' })
    expect(document.activeElement?.getAttribute('aria-label')).toBe('terça-feira, 1h às 2h: 0 passagens')
  })

  it('mostra quem ficou mais tempo e avisa quando o período é maior do que o guardado', async () => {
    fake.routes['GET /api/v1/tracks/t1'] = reply({ ...stays.longest[0], path: [], zones: [], events: [] })
    await openPanel('/analise/padroes')
    expect(await screen.findByText(/Metade não passou de 17 s/)).toBeTruthy()
    expect(screen.queryByText(/ainda estão guardadas/)).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: '45 min 30 s' }))
    expect(within(await screen.findByRole('dialog')).getByText('Certeza da IA')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '3 meses' }))
    expect(await screen.findByText(/Só as passagens dos últimos 30 dias ainda estão guardadas/)).toBeTruthy()
    expect(location.search).toBe('?periodo=90')
  })

  it('leva dos lugares onde alguém voltou para os acontecimentos daqueles dias', async () => {
    await openPanel('/analise/padroes')
    expect(await screen.findByText('até 7 passagens, uma a cada 2 min 30 s')).toBeTruthy()
    // O nome atual da câmera vale mais do que o da época.
    expect(screen.getByText('Calçada, Quintal')).toBeTruthy()
    const day = shiftDay(today, -2)
    asked.length = 0
    fireEvent.click(screen.getByRole('button', { name: /: 2 vezes$/ }))
    await waitFor(() => expect(asked.some(({ pathname }) => pathname.endsWith('/repeats'))).toBe(true))
    const { searchParams } = asked.find(({ pathname }) => pathname.endsWith('/repeats'))!
    expect(Date.parse(searchParams.get('from')!)).toBe(instantAt(day, 0))
    expect(Date.parse(searchParams.get('to')!)).toBe(instantAt(shiftDay(day, 1), 0))
    const link = await screen.findByRole('link', { name: 'Passagens repetidas' })
    expect(link.getAttribute('href')).toBe(`/analise/comportamento?tipo=repeated&camera=c1&zona=z1&de=${day}&ate=${day}`)

    fake.routes['GET /api/v1/zones'] = reply([])
    fake.routes['GET /api/v1/behavior/events'] = spy({ items: [], next: null })
    fireEvent.click(link)
    const clear = await screen.findByRole('button', { name: /^Tirar o filtro de/ })
    const first = asked.find(({ pathname }) => pathname.endsWith('/events'))!
    expect(Date.parse(first.searchParams.get('since')!)).toBe(instantAt(day, 0))
    expect(Date.parse(first.searchParams.get('until')!)).toBe(instantAt(shiftDay(day, 1), 0))
    fireEvent.click(clear)
    await waitFor(() => expect(asked.at(-1)!.searchParams.has('until')).toBe(false))
    expect(location.search).toBe('?tipo=repeated&camera=c1&zona=z1')
  })

  it('compara as câmeras e põe na frente a que ficou mais tempo fora do ar', async () => {
    await openPanel('/analise/padroes')
    const rows = () => screen.getAllByRole('row').slice(1).map((row) => row.textContent)
    await waitFor(() => expect(rows()).toHaveLength(2))
    expect(rows()[0]).toContain('Quintal')
    expect(rows()[0]).toContain('1 crítico e 2 suspeitos')
    expect(rows()[0]).toContain('até 4 ao mesmo tempo')
    fireEvent.change(screen.getByLabelText('Ordenar por'), { target: { value: 'offline' } })
    expect(rows()[0]).toContain('Garagem')
    expect(rows()[0]).toContain('1 h 30 min2 quedas')
  })

  it('não aparece para quem só acompanha acontecimentos', async () => {
    fake.routes['GET /api/v1/auth/me'] = reply({ ...me, permissions: ['live.view', 'incidents.view'] })
    fake.routes['GET /api/v1/behavior/events'] = reply({ items: [], next: null })
    await openPanel('/analise')
    expect(await screen.findByRole('link', { name: 'Acontecimentos' })).toBeTruthy()
    expect(screen.queryByRole('link', { name: 'Padrões' })).toBeNull()
  })
})
