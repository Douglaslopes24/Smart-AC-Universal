import { describe, expect, it } from 'vitest'
import { describeStream } from '@/features/cameras/camera-status'
import { moved } from '@/features/settings/cameras/CamerasSection'
import { countByState, groupCameras } from '@/lib/cameras'
import { catchUpRate, keepReserve } from '@/lib/live-player'
import type { Camera, CameraState, Environment } from '@/lib/types'

const camera = (id: string, environment: string | null, status: CameraState = 'online'): Camera => ({
  id,
  name: id,
  environment_id: environment,
  device_id: null,
  channel: null,
  position: 0,
  enabled: status !== 'disabled',
  is_simulation: false,
  manufacturer: null,
  model: null,
  streams: {},
  has_sub: false,
  status: { status, since: null, code: null, reason: null, kbps: null },
})
const place = (id: string): Environment => ({ id, name: id, position: 0, cameras: 0 })

describe('organização das câmeras', () => {
  it('agrupa por ambiente, esconde ambientes vazios e deixa as sem ambiente no fim', () => {
    const list = [camera('a', null), camera('b', 'rua'), camera('c', 'apagado'), camera('d', 'rua')]
    const groups = groupCameras(list, [place('vazio'), place('rua')])
    expect(groups.map((group) => [group.environment?.id, group.cameras.map((item) => item.id)])).toEqual([
      ['rua', ['b', 'd']],
      [undefined, ['a', 'c']],
    ])
  })
  it('não conta câmera desativada como ativa nem como fora do ar', () => {
    const list = [camera('a', null), camera('b', null, 'offline'), camera('c', null, 'disabled'), camera('d', null, 'connecting')]
    expect(countByState(list)).toEqual({ total: 3, online: 1, offline: 1 })
  })
  it('troca de lugar sem sair das bordas', () => {
    expect(moved(['a', 'b', 'c'], 1, 1)).toEqual(['a', 'c', 'b'])
    expect(moved(['a', 'b', 'c'], 0, -1)).toEqual(['a', 'b', 'c'])
    expect(moved(['a', 'b', 'c'], 2, 1)).toEqual(['a', 'b', 'c'])
  })
})

describe('vídeo', () => {
  it('descreve a imagem em palavras', () => {
    expect(describeStream({ codec: 'hevc', width: 2560, height: 1440, fps: 12.5, kbps: 2100 })).toBe(
      '2560 × 1440, 13 quadros por segundo, H.265, 2,1 Mbps',
    )
    expect(describeStream({ codec: 'h264', width: 640, height: 360, fps: null })).toBe('640 × 360, H.264')
  })
  it('acelera quando atrasa e desacelera quando a reserva acaba', () => {
    expect(catchUpRate(4)).toBeGreaterThan(catchUpRate(1.5))
    expect(catchUpRate(0.6)).toBe(1)
    expect(catchUpRate(0.05)).toBeLessThan(1)
  })
})

describe('abertura do vídeo ao vivo', () => {
  const box = (name: string, ...content: number[]) => {
    const size = 8 + content.length
    return [0, 0, size >> 8, size & 255, ...[...name].map((letter) => letter.charCodeAt(0)), ...content]
  }
  const zeros = (count: number) => Array<number>(count).fill(0)

  it('declara a duração que o servidor deixa em branco, sem mexer no resto', () => {
    // versão 0: datas, escala e duração com 32 bits
    const opening = [...box('ftyp', ...zeros(8)), ...box('moov', ...box('mvhd', ...zeros(100)), ...box('trak', 1, 2, 3))]
    const data = new Uint8Array(opening)
    keepReserve(data)
    const at = 16 + 8 + 8 + 16
    expect([...data.slice(at, at + 4)]).toEqual([255, 255, 255, 254])
    data.fill(0, at, at + 4)
    expect([...data]).toEqual(opening)
  })
  it('conhece a versão com datas de 64 bits', () => {
    const data = new Uint8Array(box('moov', ...box('mvhd', 1, ...zeros(111))))
    keepReserve(data)
    const at = 8 + 8 + 4 + 8 + 8 + 4
    expect([...data.slice(at, at + 8)]).toEqual([0, 0, 0, 0, 255, 255, 255, 254])
  })
  it('não toca nos pedaços de vídeo nem se perde com dados estranhos', () => {
    for (const bytes of [[...box('moof', ...zeros(20)), ...box('mdat', 109, 118, 104, 100)], zeros(40), [1, 2, 3], box('moov', ...box('mvhd'))]) {
      const data = new Uint8Array(bytes)
      keepReserve(data)
      expect([...data]).toEqual(bytes)
    }
  })
})
