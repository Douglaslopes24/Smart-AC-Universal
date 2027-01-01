import { X } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { IconButton, toneIcon, toneText } from '@/components/ui'
import { sourceOf } from '@/features/behavior/event-look'
import { EVENT, levels, LEVELS } from '@/lib/behavior'
import { cx } from '@/lib/cx'
import { timeOfDay } from '@/lib/format'
import { useLive } from '@/lib/realtime'
import { useCan } from '@/lib/session'
import type { BehaviorEvent, BehaviorNews } from '@/lib/types'

/** Um aviso ainda não visto. O mesmo acontecimento na mesma câmera, ou no mesmo sensor, aumenta a conta, e não a lista. */
interface Notice {
  event: BehaviorEvent
  times: number
}

const MOST = 30
const severity = ({ event }: Notice) => LEVELS.indexOf(event.level)
/** Os mais graves primeiro e, entre iguais, os mais novos. A lista já chega do mais novo para o mais antigo. */
const byUrgency = (notices: Notice[]) => notices.toSorted((a, b) => severity(b) - severity(a))

/** O que foi marcado para avisar desde que o painel abriu e ninguém abriu ainda. */
export function useNotices() {
  const can = useCan()
  const [notices, setNotices] = useState<Notice[]>([])
  useLive<BehaviorNews>(EVENT, ({ news, event }) => {
    if (news !== 'new' || !event.notify || !can('incidents.view')) return
    setNotices((old) => {
      const known = old.find(
        (item) => item.event.camera_id === event.camera_id && item.event.sensor_id === event.sensor_id && item.event.title === event.title,
      )
      return [{ event, times: (known?.times ?? 0) + 1 }, ...old.filter((item) => item !== known)].slice(0, MOST)
    })
  })
  /** Sem dizer qual, todos. */
  const seen = (notice?: Notice) => setNotices((old) => (notice ? old.filter((item) => item !== notice) : []))
  return { notices, seen }
}

interface NoticesProps {
  notices: Notice[]
  seen: (notice?: Notice) => void
}

const address = ({ event }: Notice) => `/analise/comportamento?evento=${event.id}`

function LevelIcon({ notice, className }: { notice: Notice; className?: string }) {
  const { tone, label } = levels[notice.event.level]
  const Icon = toneIcon[tone]
  return <Icon role="img" aria-label={label} className={cx('size-5 shrink-0', toneText[tone], className)} />
}

/**
 * Avisos em um lugar só deles na barra lateral, até alguém abrir ou limpar. Sobre a página, em um local movimentado,
 * eles cobririam sempre algum botão. A altura da janela decide quantos aparecem.
 */
export function NoticeList({ notices, seen }: NoticesProps) {
  return (
    <div aria-live="polite" className="mt-auto">
      {notices.length > 0 && (
        <section aria-label="Avisos" className="overflow-hidden rounded-card border border-line bg-panel">
          <div className="flex items-center justify-between border-b border-line pl-3">
            <h2 className="text-sm font-semibold">
              Avisos <span className="font-normal text-soft tabular-nums">{notices.length}</span>
            </h2>
            <button type="button" onClick={() => seen()} className="min-h-9 rounded-field px-3 text-sm font-medium text-soft hover:text-ink">
              Limpar
            </button>
          </div>
          <ul className="divide-y divide-line [&>li:nth-child(n+4)]:hidden [@media(max-height:58rem)]:[&>li:nth-child(n+3)]:hidden [@media(max-height:50rem)]:[&>li:nth-child(n+2)]:hidden">
            {byUrgency(notices).map((notice) => {
              const { event, times } = notice
              return (
                // Com outro número, a linha nasce de novo e pisca de novo.
                <li key={event.id} className="animate-notice">
                  <Link to={address(notice)} onClick={() => seen(notice)} className="flex gap-2.5 px-3 py-2.5 hover:bg-raised">
                    <LevelIcon notice={notice} className="mt-px" />
                    <span className="min-w-0 text-sm">
                      <span className="line-clamp-3 leading-snug font-semibold">{event.title}</span>
                      <span className="block truncate text-soft">
                        {timeOfDay(event.occurred_at)}, {sourceOf(event)}
                      </span>
                      {times > 1 && <span className="block text-soft">{times} vezes</span>}
                    </span>
                  </Link>
                </li>
              )
            })}
          </ul>
        </section>
      )}
    </div>
  )
}

/** No celular, uma faixa fina acima do menu, com o mais urgente. A página ganha o mesmo espaço embaixo. */
export function NoticeStrip({ notices, seen }: NoticesProps) {
  const [first] = byUrgency(notices)
  return (
    <div aria-live="polite">
      {first && (
        <section key={first.event.id} aria-label="Aviso" data-strip className="flex h-13 animate-notice items-center border-t border-line bg-raised pr-1">
          <Link to={address(first)} onClick={() => seen(first)} className="flex h-full min-w-0 flex-1 items-center gap-2.5 pl-4">
            <LevelIcon notice={first} />
            <span className="truncate text-[0.95rem] font-semibold">{first.event.title}</span>
            <span className="shrink-0 text-sm text-soft">{notices.length > 1 ? `e mais ${notices.length - 1}` : sourceOf(first.event)}</span>
          </Link>
          <IconButton label="Dispensar os avisos" icon={X} onClick={() => seen()} />
        </section>
      )}
    </div>
  )
}
