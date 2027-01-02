import { describe, expect, it } from 'vitest'
import { describeAudit } from '@/features/system/audit-text'
import { describeDevice } from '@/features/account/device'
import { ago, bitrate, bytes, dateTime, duration, percent, setTimezone } from '@/lib/format'

describe('formatos em português', () => {
  it('mostra datas no fuso do local, e não no do aparelho', () => {
    setTimezone('America/Sao_Paulo')
    expect(dateTime('2026-01-10T02:34:00Z')).toBe('09/01/2026, 23:34')
    setTimezone('America/Manaus')
    expect(dateTime('2026-01-10T02:34:00Z')).toBe('09/01/2026, 22:34')
  })
  it('usa a base certa para disco e memória', () => {
    expect(bytes(4e12)).toBe('4 TB')
    expect(bytes(16 * 1024 ** 3, 1024)).toBe('16 GB')
    expect(bytes(1.5e12)).toBe('1,5 TB')
    expect(bytes(0)).toBe('0 B')
  })
  it('escreve durações como as pessoas falam', () => {
    expect(duration(59)).toBe('59 s')
    expect(duration(3600)).toBe('1 h')
    expect(duration(5400)).toBe('1 h 30 min')
    expect(duration(86400 + 7200)).toBe('1 dia e 2 h')
    expect(ago('2026-01-10T10:00:00Z', Date.parse('2026-01-10T10:00:20Z'))).toBe('agora')
    expect(ago('2026-01-10T10:00:00Z', Date.parse('2026-01-10T10:05:00Z'))).toBe('há 5 min')
  })
  it('diferencia zero de ausência de medição', () => {
    expect(percent(0)).toBe('0%')
    expect(percent(null)).toBe('sem dado')
  })
  it('mostra taxas de rede', () => {
    expect(bitrate(4_300_000)).toBe('4,3 Mbps')
    expect(bitrate(12_000)).toBe('12 kbps')
  })
})

describe('textos', () => {
  const base = { id: '1', at: '', entity: null, entity_id: null, ip: null }
  it('traduz a auditoria e nunca esconde uma ação desconhecida', () => {
    expect(describeAudit({ ...base, username: 'ana', action: 'user.created', details: { username: 'rui', role: 'viewer' } })).toBe(
      'ana criou o usuário rui (visualizador)',
    )
    expect(describeAudit({ ...base, username: 'ana', action: 'coisa.nova', details: {} })).toBe('ana: coisa.nova')
  })
  it('reconhece aparelhos comuns', () => {
    expect(describeDevice('Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit Version/18.0 Safari/604.1')).toBe('Safari no iPhone')
    expect(describeDevice('Mozilla/5.0 (Windows NT 10.0) Chrome/140.0 Safari/537.36 Edg/140.0')).toBe('Edge no Windows')
    expect(describeDevice(null)).toBe('Aparelho desconhecido')
  })
})
