/** Alertas no celular: por onde saem, quem recebe e o que já foi enviado. */

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { MessageCircle, Send, type LucideIcon } from 'lucide-react'
import type { Tone } from '@/components/ui'
import { api } from './api'
import { sinceText } from './format'
import { useLive } from './realtime'
import { every, overtake, patch, settle } from './refresh'
import type { AlertTopic, Channel, ChannelState, ChannelStatus, MessageTemplate, Recipient, SentMessage, TelegramChat } from './types'
import { usePages } from './use-pages'

export const channels: Record<Channel, { label: string; icon: LucideIcon; settings: string }> = {
  telegram: { label: 'Telegram', icon: Send, settings: '/configuracoes/telegram' },
  whatsapp: { label: 'WhatsApp', icon: MessageCircle, settings: '/configuracoes/whatsapp' },
}
export const CHANNELS = Object.keys(channels) as Channel[]

export const topics: Record<AlertTopic, { label: string; hint: string }> = {
  cameras: { label: 'Câmera sem imagem', hint: 'Quando uma câmera cai, e quando ela volta.' },
  storage: { label: 'Disco cheio', hint: 'Quando a gravação para ou começa a apagar antes do prazo.' },
  server: { label: 'Falha no servidor', hint: 'Uma parte do sistema parou, ou o servidor ficou desligado.' },
}
export const TOPICS = Object.keys(topics) as AlertTopic[]

/** "@casa_bot" ou "+55 11 90000-0000, Casa" */
export const identity = ({ info }: ChannelStatus): string =>
  info.username ? `@${info.username}` : [info.phone, info.name].filter(Boolean).join(', ')

/**
 * Até onde uma mensagem chegou. "Entregue" não aparece em lugar nenhum: o WhatsApp só conta isso a servidores abertos
 * na internet, e o Telegram não conta a ninguém.
 */
export function messageStatus({ status, channel, attempts, next_at }: SentMessage): { tone: Tone; text: string } {
  switch (status) {
    case 'waiting':
      return attempts ? { tone: 'attention', text: `Nova tentativa às ${sinceText(next_at)}` } : { tone: 'neutral', text: 'Na fila' }
    case 'sending':
      return { tone: 'neutral', text: 'Enviando' }
    case 'sent':
      return { tone: 'ok', text: channel === 'whatsapp' ? 'Aceita pelo WhatsApp' : 'Enviada' }
    case 'failed':
      return { tone: 'critical', text: 'Não saiu' }
    case 'canceled':
      return { tone: 'neutral', text: 'Não foi enviada' }
  }
}

// ---------------------------------------------------------------- servidor

const STATES = ['alert-channels']
const CHATS = ['telegram-chats']
export const TEMPLATES = ['whatsapp-templates']
export const RECIPIENTS = ['recipients']
export const MESSAGES = ['messages']
export const channelUrl = (channel: Channel) => `/integrations/${channel}`
const SENT = 'notification.updated'

type StatusNews = ChannelStatus & { key: string }

/** Os aplicativos e como vai a conexão de cada um. */
export function useChannels(enabled = true) {
  const client = useQueryClient()
  useLive<StatusNews>('integration.status', ({ key, ...status }) => {
    patch<ChannelState[]>(client, STATES, (old) => old.map((item) => (item.channel === key ? { ...item, status } : item)))
    void overtake(client, STATES)
  })
  // Os avisos só são ouvidos com esta parte da tela aberta. Ao abrir, a situação guardada pode ser antiga.
  return useQuery({ queryKey: STATES, queryFn: () => api.get<ChannelState[]>('/notifications/channels'), refetchInterval: every(15_000), staleTime: 0, enabled })
}

/** Um aplicativo, com o que foi configurado nele. */
export function useChannel<T extends ChannelState>(channel: Channel) {
  const client = useQueryClient()
  const key = ['channel', channel]
  useLive<StatusNews>('integration.status', ({ key: changed, ...status }) => {
    if (changed !== channel) return
    patch<T>(client, key, (old) => ({ ...old, status }))
    void overtake(client, key)
    if (channel === 'whatsapp') void client.invalidateQueries({ queryKey: TEMPLATES })
  })
  const query = useQuery({ queryKey: key, queryFn: () => api.get<T>(channelUrl(channel)), refetchInterval: every(15_000), staleTime: 0 })
  return { ...query, set: (value: T) => settle(client, key, value), refresh: () => client.invalidateQueries({ queryKey: key }) }
}

export const useTemplates = () =>
  useQuery({ queryKey: TEMPLATES, queryFn: () => api.get<MessageTemplate[]>(`${channelUrl('whatsapp')}/templates`), refetchInterval: every(30_000), staleTime: 0 })

/** Quem escreveu para o robô há pouco. Aparece na hora em que a pessoa toca em Iniciar. */
export function useTelegramChats() {
  const client = useQueryClient()
  useLive('notification.chat', () => void client.invalidateQueries({ queryKey: CHATS }))
  return useQuery({
    queryKey: CHATS, queryFn: () => api.get<TelegramChat[]>(`${channelUrl('telegram')}/chats`), refetchInterval: every(5000), staleTime: 0,
  })
}

export function useRecipients(enabled = true) {
  const client = useQueryClient()
  const refresh = () => void client.invalidateQueries({ queryKey: RECIPIENTS })
  useLive('notification.recipient', refresh)
  useLive<{ status: SentMessage['status'] }>(SENT, ({ status }) => {
    if (status === 'sent') refresh()
  })
  return useQuery({ queryKey: RECIPIENTS, queryFn: () => api.get<Recipient[]>('/notifications/recipients'), refetchInterval: every(30_000), staleTime: 0, enabled })
}

function useMessageNews() {
  const client = useQueryClient()
  useLive(SENT, () => void client.invalidateQueries({ queryKey: MESSAGES }))
}

export interface MessageFilters {
  recipient_id?: string
  incident_id?: string
  status?: string
  limit?: number
}

/** O que foi enviado, do mais novo para o mais antigo. */
export function useMessages(filters: MessageFilters = {}) {
  useMessageNews()
  return usePages<SentMessage>(MESSAGES, '/notifications', { limit: 20, ...filters }, 30_000)
}

/** Acompanha uma mensagem de teste até ela sair ou falhar. */
export function useTestMessage(recipientId: string, id: string | null) {
  useMessageNews()
  return useQuery({
    queryKey: [...MESSAGES, 'test', id],
    queryFn: async () => {
      const { items } = await api.get<{ items: SentMessage[] }>('/notifications', { recipient_id: recipientId, limit: 20 })
      return items.find((item) => item.id === id) ?? null
    },
    enabled: id !== null,
    refetchInterval: ({ state }) => (state.data && !['waiting', 'sending'].includes(state.data.status) ? false : 2000),
  })
}
