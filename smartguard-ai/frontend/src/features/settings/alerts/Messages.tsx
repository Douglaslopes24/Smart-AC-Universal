import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Button, LoadError, Loading, Status, useToast } from '@/components/ui'
import { SimulationBadge } from '@/features/cameras/camera-status'
import { channels, MESSAGES, messageStatus, useMessages, type MessageFilters } from '@/lib/alerts'
import { api, errorMessage } from '@/lib/api'
import { sinceText } from '@/lib/format'
import type { SentMessage } from '@/lib/types'
import type { ReactNode } from 'react'

const attached = { photo: 'com foto', video: 'com vídeo' }

function Row({ message }: { message: SentMessage }) {
  const client = useQueryClient()
  const toast = useToast()
  const { channel, title, recipient_name: person, status, error, body, media, sent_at, created_at } = message
  const { icon: Icon, label } = channels[channel]
  const look = messageStatus(message)
  const again = useMutation({
    mutationFn: () => api.post<SentMessage>(`/notifications/${message.id}/retry`),
    onSuccess: () => toast('De volta na fila'),
    onError: (failure) => toast(errorMessage(failure), 'critical'),
    onSettled: () => void client.invalidateQueries({ queryKey: MESSAGES }),
  })
  return (
    <li data-message={message.kind} className="flex items-start gap-3 py-3">
      <Icon aria-hidden className="mt-0.5 size-5 shrink-0 text-soft" />
      <div className="min-w-0 flex-1">
        <h3 className="leading-snug font-semibold break-words">{message.kind === 'test' ? 'Mensagem de teste' : title}</h3>
        <p className="text-sm text-soft">
          Para {person}, pelo {label}, <span className="tabular-nums">{sinceText(sent_at ?? created_at)}</span>
          {status === 'sent' && media && `, ${attached[media]}`}
        </p>
        <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
          <Status tone={look.tone}>{look.text}</Status>
          {message.is_simulation && <SimulationBadge />}
        </p>
        {error && status !== 'sent' && <p className="mt-0.5 text-sm break-words text-soft">{error}</p>}
        {body && (
          <details className="mt-0.5 text-sm">
            <summary className="w-fit py-1 text-soft hover:text-ink">Ver o texto</summary>
            <p className="mt-1 rounded-field border border-line bg-deep p-3 break-words whitespace-pre-line">{body}</p>
          </details>
        )}
      </div>
      {status === 'failed' && message.recipient_id && (
        <Button small busy={again.isPending} onClick={() => again.mutate()}>
          Tentar de novo
        </Button>
      )}
    </li>
  )
}

/** O registro dos envios, com o que deu errado e por quê. */
export function Messages({ filters, empty }: { filters?: MessageFilters; empty: ReactNode }) {
  const messages = useMessages(filters)
  if (messages.error && !messages.data) return <LoadError error={messages.error} retry={() => void messages.refetch()} />
  if (messages.isPending) return <Loading />
  if (!messages.items.length) return empty
  return (
    <>
      <ul data-messages className="-my-3 divide-y divide-line">
        {messages.items.map((message) => (
          <Row key={message.id} message={message} />
        ))}
      </ul>
      {messages.hasNextPage && (
        <div className="mt-5 flex justify-center">
          <Button busy={messages.isFetchingNextPage} onClick={() => void messages.fetchNextPage()}>
            Carregar mais
          </Button>
        </div>
      )}
    </>
  )
}
