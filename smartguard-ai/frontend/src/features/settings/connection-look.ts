import type { Tone } from '@/components/ui'
import type { IntegrationStatus } from '@/lib/types'

/** Como vai a ligação com um serviço de fora: o Home Assistant, o Telegram, o WhatsApp. */
export const connections: Record<IntegrationStatus['state'], { tone: Tone; label: string }> = {
  online: { tone: 'ok', label: 'Conectado' },
  connecting: { tone: 'neutral', label: 'Conectando' },
  off: { tone: 'neutral', label: 'Desligado' },
  error: { tone: 'critical', label: 'Sem conexão' },
  unknown: { tone: 'attention', label: 'Serviço sem resposta' },
}
