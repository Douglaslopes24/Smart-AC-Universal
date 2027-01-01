import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { DurationField, ScheduleField } from '@/components/time-fields'
import type { Point, Schedule, Zone, ZoneKind } from '@/lib/types'
import {
  bySize, lineSides, middles, namePlace, newZone, readyShape, scheduleText, shapeProblem, shifted, snapped, stepped, ZONE_KINDS,
} from '@/lib/zones'
import shared from './formas.json'
import { camera, fake, me, openPanel, reply, tell, usePanelServer } from './painel'

const square: Point[] = [[0.2, 0.2], [0.6, 0.2], [0.6, 0.6], [0.2, 0.6]]
const zone = (id: string, name: string, changes: Partial<Zone> = {}): Zone => ({
  ...newZone('protected'), id, camera_id: 'c1', name, points: square, ...changes,
})

describe('formas', () => {
  it.each(shared.formas)('o editor julga como o servidor: $nome', ({ tipo, pontos, erro }) => {
    expect(shapeProblem(tipo as ZoneKind, pontos as Point[])).toBe(erro)
  })
  it.each(shared.lados)('a letra A fica do lado que o servidor chama de A: $nome', ({ pontos, A, B }) => {
    const ratio = 16 / 9
    const { towardsA } = lineSides(pontos as Point[], ratio)
    const angle = (towardsA * Math.PI) / 180
    const ahead = ((A[0]! - B[0]!) * ratio) * Math.cos(angle) + (A[1]! - B[1]!) * Math.sin(angle)
    expect(ahead).toBeGreaterThan(0)
  })
  it('oferece uma forma pronta válida para cada tipo', () => {
    for (const kind of ZONE_KINDS) {
      expect(shapeProblem(kind, readyShape(kind))).toBeNull()
      expect(newZone(kind).objects.length).toBeGreaterThan(0)
    }
  })
  it('leva à borda um ponto quase nela, para não sobrar uma fresta', () => {
    expect(snapped([0.01, 0.995])).toEqual([0, 1])
    expect(snapped([0.123456, 0.5])).toEqual([0.1235, 0.5])
  })
  it('anda pelo teclado até a borda e consegue sair dela', () => {
    expect(stepped(0.5, 0.005)).toBe(0.505)
    expect(stepped(0.021, -0.005)).toBe(0)
    expect(stepped(0, 0.005)).toBe(0.02)
    expect(stepped(0.979, 0.005)).toBe(1)
    expect(stepped(1, -0.005)).toBe(0.98)
  })
  it('arrasta a forma toda sem deformar na borda', () => {
    const moved = shifted(square, 0.9, -0.9)
    expect(moved).toEqual([[0.6, 0], [1, 0], [1, 0.4], [0.6, 0.4]])
  })
  it('põe a menor zona por cima e o nome no meio da área', () => {
    const small: Point[] = [[0.3, 0.3], [0.4, 0.3], [0.4, 0.4], [0.3, 0.4]]
    expect(bySize([{ points: small }, { points: square }]).map((item) => item.points)).toEqual([square, small])
    const [x, y] = namePlace('watch', square)
    expect([x, y].map((value) => Number(value.toFixed(6)))).toEqual([0.4, 0.4])
  })
  it('só cria pontos entre vizinhos: uma linha não fecha', () => {
    expect(middles('line', square)).toHaveLength(3)
    expect(middles('watch', square)).toHaveLength(4)
  })
})

describe('horários e tempos', () => {
  const everyDay = [0, 1, 2, 3, 4, 5, 6]
  it('escreve os horários como alguém falaria', () => {
    expect(scheduleText([{ days: everyDay, start: '22:00', end: '06:00' }])).toBe('das 22:00 às 06:00, todos os dias')
    expect(scheduleText([{ days: [0, 1, 2, 3, 4], start: '08:00', end: '18:00' }, { days: [5, 6], start: '00:00', end: '12:00' }])).toBe(
      'das 08:00 às 18:00, de segunda a sexta; das 00:00 às 12:00, no fim de semana',
    )
    expect(scheduleText([{ days: [0, 6], start: '10:00', end: '11:00' }])).toBe('das 10:00 às 11:00, dom, seg')
  })

  it('mostra o tempo na maior unidade inteira e devolve segundos', () => {
    const change = vi.fn()
    render(<DurationField label="Limite" min={5} max={86_400} value={120} onChange={change} />)
    const number = screen.getByLabelText<HTMLInputElement>('Limite')
    expect([number.value, screen.getByLabelText<HTMLSelectElement>('Limite: unidade').value]).toEqual(['2', '60'])
    fireEvent.change(number, { target: { value: '3' } })
    fireEvent.change(screen.getByLabelText('Limite: unidade'), { target: { value: '3600' } })
    fireEvent.change(number, { target: { value: '' } })
    expect(change.mock.calls.flat()).toEqual([180, 10_800, null])
  })

  function Schedules({ start, onChange }: { start: Schedule[]; onChange: (value: Schedule[]) => void }) {
    const [value, setValue] = useState(start)
    return (
      <ScheduleField
        legend="Quando vale"
        value={value}
        onChange={(next) => {
          onChange(next)
          setValue(next)
        }}
      />
    )
  }
  it('marca horários que passam da meia-noite e nunca deixa uma faixa sem dia', () => {
    const change = vi.fn()
    render(<Schedules start={[]} onChange={change} />)
    expect(screen.queryByText('Termina no dia seguinte.')).toBeNull()
    fireEvent.click(screen.getByLabelText('Em horários marcados'))
    expect(screen.getByText('Termina no dia seguinte.')).toBeTruthy()
    const days = within(screen.getByRole('group', { name: 'Dias do horário 1' })).getAllByRole('button')
    for (const day of days) fireEvent.click(day)
    // O último dia marcado continua marcado.
    expect(change.mock.lastCall![0]).toEqual([{ days: [5], start: '22:00', end: '06:00' }])
    fireEvent.change(screen.getByLabelText('Fim do horário 1'), { target: { value: '23:30' } })
    expect(screen.queryByText('Termina no dia seguinte.')).toBeNull()

    // Mudar de ideia não perde o que já estava marcado.
    fireEvent.click(screen.getByLabelText('O tempo todo'))
    expect(change.mock.lastCall![0]).toEqual([])
    fireEvent.click(screen.getByLabelText('Em horários marcados'))
    expect(change.mock.lastCall![0]).toEqual([{ days: [5], start: '22:00', end: '23:30' }])
  })
})

describe('editor de zonas', () => {
  usePanelServer()
  let zones: Zone[]
  const saved = { observe: globalThis.ResizeObserver }

  beforeEach(() => {
    zones = [zone('z1', 'Jardim'), zone('z2', 'Calçada', { kind: 'watch', points: [[0.7, 0.7], [0.9, 0.7], [0.9, 0.9], [0.7, 0.9]] })]
    fake.routes['GET /api/v1/auth/me'] = reply({ ...me, permissions: ['live.view', 'zones.manage', 'system.view'] })
    fake.routes['GET /api/v1/cameras'] = reply([camera])
    fake.routes['GET /api/v1/zones'] = () => [200, zones]
    fake.routes['GET /api/v1/detection/status'] = reply({ engine: null, cameras: {}, unknown: { state: 'on' } })
    // O navegador de teste não mede nada: a imagem passa a ter 1000 por 500.
    vi.stubGlobal(
      'ResizeObserver',
      class extends saved.observe {
        constructor(private readonly tell: ResizeObserverCallback) {
          super(tell)
        }
        override observe() {
          this.tell([{ contentRect: { width: 1000, height: 500 } } as ResizeObserverEntry], this)
        }
      },
    )
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 1000, 500))
  })

  const mouse = { button: 0, pointerType: 'mouse', pointerId: 1 }
  const press = (at: Point) => {
    const paper = document.querySelector('[data-draw]')!
    const where = { ...mouse, clientX: at[0] * 1000, clientY: at[1] * 500 }
    fireEvent.pointerDown(paper, where)
    fireEvent.pointerUp(paper, where)
  }
  const draw = async (kind: string, points: Point[]) => {
    fireEvent.click(await screen.findByRole('button', { name: 'Nova zona' }))
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`^${kind}`) }))
    for (const point of points) press(point)
  }
  const save = () => fireEvent.click(screen.getByRole('button', { name: 'Salvar zona' }))

  it('desenha uma área, fecha no primeiro ponto e salva com os ajustes do tipo', async () => {
    fake.routes['POST /api/v1/cameras/c1/zones'] = (init) => {
      const made = { ...JSON.parse(String(init!.body)), id: 'z3', camera_id: 'c1' } as Zone
      zones = [...zones, made]
      return [201, made]
    }
    await openPanel('/cameras/c1/zonas')
    // O último toque fica a poucos pixels do primeiro ponto.
    await draw('Zona de acesso', [[0.1, 0.1], [0.3, 0.1], [0.3, 0.4], [0.101, 0.102]])
    fireEvent.change(screen.getByLabelText('Nome'), { target: { value: 'Portão' } })
    expect(screen.getByLabelText<HTMLInputElement>('Avisar quando alguém ficar ali mais de').value).toBe('30')
    save()
    expect(await screen.findByText('Zona “Portão” salva')).toBeTruthy()
    expect(fake.sent).toEqual([
      {
        call: 'POST /api/v1/cameras/c1/zones',
        body: { ...newZone('access'), name: 'Portão', points: [[0.1, 0.1], [0.3, 0.1], [0.3, 0.4]] },
      },
    ])
    expect(await screen.findByText('3 zonas')).toBeTruthy()
  })

  it('termina uma linha com dois toques no mesmo lugar e mostra só o que vale para ela', async () => {
    await openPanel('/cameras/c1/zonas')
    await draw('Linha virtual', [[0.1, 0.5], [0.8, 0.5], [0.8, 0.5]])
    expect(screen.getByText('Sentido permitido')).toBeTruthy()
    expect(screen.queryByText('Direção permitida')).toBeNull()
    expect(screen.queryByLabelText('Tipo')).toBeNull()
  })

  it('não salva uma forma que se cruza e deixa desfazer', async () => {
    await openPanel('/cameras/c1/zonas')
    await draw('Zona protegida', [[0.1, 0.1], [0.5, 0.5], [0.5, 0.1], [0.1, 0.5], [0.1, 0.1]])
    expect(screen.getByText('Os lados da área se cruzam. Mova um dos pontos.')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Nome'), { target: { value: 'Torta' } })
    save()
    expect(fake.sent).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Desfazer' }))
    expect(screen.queryByText('Os lados da área se cruzam. Mova um dos pontos.')).toBeNull()
  })

  it('muda uma zona pelo teclado e mostra no campo o erro do servidor', async () => {
    fake.routes['PUT /api/v1/zones/z1'] = reply({ error: { code: 'invalid', message: 'Confira os campos.', fields: { name: 'Já existe uma zona com este nome.' } } }, 422)
    await openPanel('/cameras/c1/zonas?zona=z1')
    const point = await screen.findByRole('button', { name: /^Ponto 1 de 4/ })
    fireEvent.keyDown(point, { key: 'ArrowRight' })
    fireEvent.keyDown(point, { key: 'ArrowDown', shiftKey: true })
    save()
    expect(await screen.findByText('Já existe uma zona com este nome.')).toBeTruthy()
    const { id: _, camera_id: __, ...before } = zones[0]!
    expect(fake.sent[0]!.body).toEqual({ ...before, points: [[0.205, 0.23], ...square.slice(1)] })
  })

  it('pede confirmação antes de perder o que foi mudado', async () => {
    await openPanel('/cameras/c1/zonas?zona=z1')
    fireEvent.change(await screen.findByLabelText('Nome'), { target: { value: 'Outro nome' } })
    fireEvent.click(screen.getByRole('link', { name: 'Voltar para Quintal' }))
    expect(await screen.findByText('Sair sem salvar a zona?')).toBeTruthy()
    fireEvent.click(within(screen.getByText('Sair sem salvar a zona?').closest('dialog')!).getByRole('button', { name: 'Cancelar' }))
    expect(screen.getByLabelText<HTMLInputElement>('Nome').value).toBe('Outro nome')
    expect(location.pathname).toBe('/cameras/c1/zonas')
  })

  it('liga e desliga pela lista, e acompanha o que outra pessoa muda', async () => {
    fake.routes['PUT /api/v1/zones/z2'] = (init) => {
      zones = zones.map((item) => (item.id === 'z2' ? { ...item, ...JSON.parse(String(init!.body)) } : item))
      return [200, zones[1]]
    }
    await openPanel('/cameras/c1/zonas')
    fireEvent.click(await screen.findByRole('switch', { name: 'Zona Calçada ativa' }))
    await waitFor(() => expect(screen.getByRole<HTMLInputElement>('switch', { name: 'Zona Calçada ativa' }).getAttribute('aria-checked')).toBe('false'))
    zones = zones.slice(1)
    tell('zone.changed', { id: 'z1', camera_id: 'c1' })
    expect(await screen.findByText('1 zona')).toBeTruthy()
  })

  it('explica a quem não pode mudar zonas', async () => {
    fake.routes['GET /api/v1/auth/me'] = reply({ ...me, permissions: ['live.view'] })
    await openPanel('/cameras/c1/zonas')
    expect(await screen.findByText('Sua conta não pode mudar zonas')).toBeTruthy()
  })
})
