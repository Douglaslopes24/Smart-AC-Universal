import { useQuery } from '@tanstack/react-query'
import { ExternalLink, LoaderCircle, UserRound, UsersRound } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { QrCode } from '@/components/qr-code'
import { Button, Notice, TextField } from '@/components/ui'
import { channelUrl, channels, useTelegramChats } from '@/lib/alerts'
import { api } from '@/lib/api'
import { cx } from '@/lib/cx'
import { ago } from '@/lib/format'
import type { ChannelState, TelegramChat } from '@/lib/types'
import { useNow } from '@/lib/use-now'

/** O endereço vale por uma hora. Aberto por mais tempo, o formulário pede outro. */
const INVITE_MS = 50 * 60_000

const link = 'inline-flex min-h-9 items-center gap-1.5 text-sm font-medium text-lens underline underline-offset-4'

/** Abre o robô no celular de quem vai receber. Ele só pode escrever a quem escreveu primeiro. */
function Invite() {
  const { data } = useQuery({
    queryKey: ['telegram-invite'],
    queryFn: () => api.post<{ person: string; group: string }>(`${channelUrl('telegram')}/invite`),
    staleTime: INVITE_MS,
    refetchInterval: INVITE_MS,
  })
  if (!data) return null
  return (
    <div className="flex flex-wrap items-start gap-x-4 gap-y-3">
      <QrCode value={data.person} label="Código que abre o robô no celular" className="size-36 shrink-0 rounded-field" />
      <div className="min-w-0 flex-1 basis-56">
        <p className="text-[0.95rem]">No celular de quem vai receber, aponte a câmera para o código e toque em Iniciar. A conversa aparece aqui na hora.</p>
        <p className="mt-1 grid justify-items-start">
          <a href={data.person} target="_blank" rel="noreferrer" className={link}>
            <ExternalLink aria-hidden className="size-4" />
            Abrir o robô neste aparelho
          </a>
          <a href={data.group} target="_blank" rel="noreferrer" className={link}>
            <UsersRound aria-hidden className="size-4" />
            Pôr o robô em um grupo
          </a>
        </p>
      </div>
    </div>
  )
}

function Found({ value, onPick }: { value: string; onPick: (chat: TelegramChat) => void }) {
  const name = useId()
  const now = useNow()
  const { data } = useTelegramChats()
  const known = useRef<Map<string, string | null> | null>(null)
  const latest = useRef(onPick)
  useEffect(() => {
    latest.current = onPick
  })
  useEffect(() => {
    if (!data) return
    // Quem acaba de abrir o robô por este formulário é, quase sempre, quem está sendo cadastrado. Pode já ter aberto antes.
    const fresh = known.current && data.find((chat) => chat.invited_at && !chat.recipient_id && known.current!.get(chat.id) !== chat.invited_at)
    known.current = new Map(data.map((chat) => [chat.id, chat.invited_at]))
    if (fresh) latest.current(fresh)
  }, [data])
  if (!data?.length)
    return (
      <p role="status" className="flex items-center gap-2 text-sm text-soft">
        <LoaderCircle aria-hidden className="size-4 animate-spin" />
        Esperando alguém tocar em Iniciar
      </p>
    )
  return (
    <ul data-chats className="grid max-h-60 gap-1 overflow-y-auto">
      {data.map((chat) => {
        const Icon = chat.group ? UsersRound : UserRound
        const used = chat.recipient_id !== null && chat.id !== value
        return (
          <li key={chat.id}>
            <label
              className={cx(
                'flex min-h-11 items-center gap-3 rounded-field border px-3 py-2',
                chat.id === value ? 'border-lens bg-lens-wash' : 'border-line',
                used ? 'opacity-60' : 'cursor-pointer hover:border-faint',
              )}
            >
              <input type="radio" name={name} checked={chat.id === value} disabled={used} onChange={() => onPick(chat)} className="size-5 shrink-0 accent-lens" />
              <Icon aria-hidden className="size-5 shrink-0 text-soft" />
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{chat.name}</span>
                <span className="block text-sm text-soft">
                  {[chat.group ? 'grupo' : chat.username && `@${chat.username}`, used ? 'já está no cadastro' : `escreveu ${ago(chat.at, now)}`]
                    .filter(Boolean)
                    .join(', ')}
                </span>
              </span>
            </label>
          </li>
        )
      })}
    </ul>
  )
}

interface Props {
  value: string
  /** Nome de quem já está cadastrado nesta conversa. */
  current?: string
  error?: string
  channel: ChannelState | undefined
  onPick: (chat: TelegramChat) => void
  onType: (address: string) => void
}

/** Em que conversa do Telegram os alertas chegam. */
export function ChatPicker({ value, current, error, channel, onPick, onType }: Props) {
  const [changing, setChanging] = useState(!value)
  const [typing, setTyping] = useState(false)
  const online = channel?.status.state === 'online'
  if (!changing)
    return (
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-field border border-line px-3 py-2">
        <p className="min-w-0 break-words">
          {current ? `Conversa de ${current}` : 'Conversa'} <span className="text-sm text-soft">({value})</span>
        </p>
        <Button small onClick={() => setChanging(true)}>
          Trocar
        </Button>
      </div>
    )
  return (
    <div className="grid gap-4 rounded-field border border-line p-3 sm:p-4">
      {online ? (
        <>
          <Invite />
          <Found value={value} onPick={onPick} />
        </>
      ) : (
        <Notice
          tone="attention"
          title={channel?.has_token ? 'O robô não está conectado agora' : 'Conecte o robô primeiro'}
          action={
            <Link to={channels.telegram.settings} className="font-medium text-lens underline underline-offset-4">
              Abrir o Telegram
            </Link>
          }
        >
          {channel?.status.detail ?? 'Os alertas chegam por um robô seu, criado em poucos passos.'}
        </Notice>
      )}
      {typing ? (
        <TextField
          label="Número da conversa"
          hint="O robô responde com ele a quem escreve /start. O de um grupo começa com um traço."
          inputMode="text"
          autoComplete="off"
          maxLength={21}
          value={value}
          error={error}
          onChange={(event) => onType(event.target.value)}
        />
      ) : (
        <>
          {error && <p className="text-sm text-critical">{error}</p>}
          <div>
            <Button small variant="ghost" className="-ml-3" onClick={() => setTyping(true)}>
              Digitar o número da conversa
            </Button>
          </div>
        </>
      )}
    </div>
  )
}
