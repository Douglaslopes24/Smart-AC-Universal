import type { AuditEntry } from '@/lib/types'

const roles: Record<string, string> = { admin: 'administrador', operator: 'operador', viewer: 'visualizador' }

const services: Record<string, string> = { home_assistant: 'Home Assistant', telegram: 'Telegram', whatsapp: 'WhatsApp' }

const conclusions: Record<string, string> = { confirmed: 'confirmado', harmless: 'sem risco', mistaken: 'alarme falso' }

/** Frase para cada registro de auditoria. Uma ação desconhecida aparece pelo código, nunca some. */
export function describeAudit({ action, username, entity_id, details }: AuditEntry): string {
  const who = username ?? 'Sistema'
  const target = typeof details.username === 'string' ? details.username : 'um usuário'
  const name = `"${typeof details.name === 'string' ? details.name : ''}"`
  const service = services[entity_id ?? ''] ?? entity_id
  const place = typeof details.camera === 'string' ? ` na câmera "${details.camera}"` : ''
  switch (action) {
    case 'setup.completed':
      return `${who} fez a configuração inicial`
    case 'login.success':
      return `${who} entrou`
    case 'login.failed':
      return `Tentativa de entrada com senha errada, usuário "${who}"`
    case 'logout':
      return `${who} saiu`
    case 'password.changed':
      return `${who} trocou a própria senha`
    case 'session.ended':
      return `${who} encerrou uma sessão aberta em outro aparelho`
    case 'user.created':
      return `${who} criou o usuário ${target}${details.role ? ` (${roles[String(details.role)] ?? details.role})` : ''}`
    case 'user.updated':
      return `${who} alterou o usuário ${target}`
    case 'user.password_reset':
      return `${who} criou uma senha provisória para ${target}`
    case 'user.deleted':
      return `${who} excluiu o usuário ${target}`
    case 'settings.updated':
      return `${who} alterou as configurações`
    case 'camera.created':
      return `${who} cadastrou a câmera ${name}`
    case 'camera.updated':
      return `${who} alterou a câmera ${name}`
    case 'camera.deleted':
      return `${who} excluiu a câmera ${name}`
    case 'device.created':
      return `${who} cadastrou o equipamento ${name} com ${details.cameras === 1 ? '1 câmera' : `${details.cameras} câmeras`}`
    case 'device.updated':
      return `${who} alterou o equipamento ${name}`
    case 'device.deleted':
      return `${who} excluiu o equipamento ${name}`
    case 'environment.created':
      return `${who} criou o ambiente ${name}`
    case 'environment.updated':
      return `${who} renomeou o ambiente ${name}`
    case 'environment.deleted':
      return `${who} excluiu o ambiente ${name}`
    case 'camera.recording_updated':
      return `${who} mudou a gravação da câmera ${name}`
    case 'camera.detection_updated':
      return `${who} mudou a análise de imagens da câmera ${name}`
    case 'camera.behavior_updated':
      return `${who} mudou o que é observado na câmera ${name}`
    case 'camera.risk_updated':
      return `${who} mudou o ajuste de risco da câmera ${name}`
    case 'incident.reviewed':
      return details.review === 'pending'
        ? `${who} deixou o incidente ${name} para conferir depois`
        : `${who} marcou o incidente ${name} como ${conclusions[String(details.review)] ?? details.review}`
    case 'camera.environment_updated':
      return `${who} mudou a busca por fogo, fumaça e água na câmera ${name}`
    case 'integration.updated':
      return details.enabled === false ? `${who} desligou a conexão com o ${service}` : `${who} configurou a conexão com o ${service}`
    case 'integration.deleted':
      return `${who} apagou a conexão com o ${service}`
    case 'integration.templates':
      return `${who} pediu à Meta a aprovação dos modelos de mensagem`
    case 'recipient.created':
      return `${who} cadastrou ${name} para receber alertas`
    case 'recipient.updated':
      return `${who} alterou os alertas de ${name}`
    case 'recipient.deleted':
      return `${who} tirou ${name} de quem recebe alertas`
    case 'recipient.tested':
      return `${who} enviou um teste para ${name}`
    case 'recipient.paused':
      return details.until ? `${who} silenciou os alertas de ${name}` : `${who} voltou a enviar alertas para ${name}`
    case 'sensor.created':
      return `${who} cadastrou o sensor ${name}`
    case 'sensor.updated':
      return `${who} alterou o sensor ${name}`
    case 'sensor.deleted':
      return `${who} excluiu o sensor ${name}`
    case 'zone.created':
      return `${who} criou a zona ${name}${place}`
    case 'zone.updated':
      return `${who} alterou a zona ${name}${place}`
    case 'zone.deleted':
      return `${who} excluiu a zona ${name}${place}`
    case 'recording.viewed':
      return `${who} assistiu a gravações da câmera ${name}`
    case 'recording.locked':
      return `${who} protegeu um trecho da câmera ${name}`
    case 'recording.unlocked':
      return `${who} liberou um trecho protegido da câmera ${name}`
    case 'recording.lost_deleted':
      return `${who} mandou apagar as gravações sem câmera`
    case 'clip.created':
      return `${who} salvou um vídeo da câmera ${name}`
    case 'clip.downloaded':
      return `${who} baixou um vídeo da câmera ${name}`
    case 'clip.deleted':
      return `${who} excluiu um vídeo da câmera ${name}`
    case 'clip.protected':
      return `${who} protegeu um vídeo da câmera ${name}`
    case 'clip.released':
      return `${who} liberou um vídeo protegido da câmera ${name}`
    case 'network.scanned':
      return `${who} procurou câmeras na rede`
    default:
      return `${who}: ${action}`
  }
}
