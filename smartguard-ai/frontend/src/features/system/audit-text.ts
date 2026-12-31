import type { AuditEntry } from '@/lib/types'

const roles: Record<string, string> = { admin: 'administrador', operator: 'operador', viewer: 'visualizador' }

/** Frase para cada registro de auditoria. Uma ação desconhecida aparece pelo código, nunca some. */
export function describeAudit({ action, username, details }: AuditEntry): string {
  const who = username ?? 'Sistema'
  const target = typeof details.username === 'string' ? details.username : 'um usuário'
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
    default:
      return `${who}: ${action}`
  }
}
