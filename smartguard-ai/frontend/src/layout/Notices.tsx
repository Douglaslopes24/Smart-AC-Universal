import { X } from 'lucide-react'
import { createContext, useContext, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { IconButton, toneIcon, toneText } from '@/components/ui'
import { levels, LEVELS } from '@/lib/behavior'
import { cx } from '@/lib/cx'
import { timeOfDay } from '@/lib/format'
import { INCIDENT, incidentLink, isDismissed, sourcesText } from '@/lib/incidents'
import { useLive } from '@/lib/realtime'
import { useCan } from '@/lib/session'
import type { Incident, IncidentNews } from '@/lib/types'

/** Um aviso ainda não visto. Outro incidente igual, no mesmo lugar, aumenta a conta, e não a lista. */
interface Notice {
  incident: Incident
  times: number
  /** Muda quando o aviso precisa chamar a atenção de novo. */
  rung: number
}

const MOST = 30
const rank = ({ level }: Incident) => LEVELS.indexOf(level)
/** Os mais graves primeiro e, entre iguais, os mais novos. A lista já chega do mais novo para o mais antigo. */
const byUrgency = (notices: Notice[]) => notices.toSorted((a, b) => rank(b.incident) - rank(a.incident))
const alike = (a: Incident, b: Incident) => a.title === b.title && sourcesText(a) === sourcesText(b)

/**
 * O que foi marcado para avisar desde que o painel abriu e ninguém abriu ainda. É um aviso por incidente, por mais
 * coisas que aconteçam nele. Quem já viu só é avisado de novo se o nível subir.
 */
export function useNotices() {
  const can = useCan()
  const [notices, setNotices] = useState<Notice[]>([])
  // O nível em que cada incidente já foi avisado.
  const told = useRef(new Map<string, number>())
  const bell = useRef(0)
  useLive<IncidentNews>(INCIDENT, ({ incident }) => {
    if (!can('incidents.view')) return
    const { id } = incident
    if (isDismissed(incident)) {
      setNotices((old) => old.filter((item) => item.incident.id !== id))
      return
    }
    const worse = incident.notify && rank(incident) > (told.current.get(id) ?? -1)
    if (!worse) {
      // O nome e a hora podem ter mudado. O lugar na lista, não.
      setNotices((old) => old.map((item) => (item.incident.id === id ? { ...item, incident } : item)))
      return
    }
    told.current.set(id, rank(incident))
    const rung = ++bell.current
    setNotices((old) => {
      const known = old.find((item) => item.incident.id === id) ?? old.find((item) => alike(item.incident, incident))
      const times = known ? known.times + (known.incident.id === id ? 0 : 1) : 1
      return [{ incident, times, rung }, ...old.filter((item) => item !== known)].slice(0, MOST)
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

const Board = createContext<NoticesProps>({ notices: [], seen: () => undefined })
/** Os mesmos avisos da barra lateral, para quem precisa mostrá-los em outro lugar. */
export const NoticeBoard = Board.Provider

/** Em tela cheia o navegador só mostra o que está dentro do bloco ampliado. Os avisos precisam aparecer ali também. */
export const FullscreenNotices = ({ className }: { className?: string }) => (
  <div className={className}>
    <NoticeStrip {...useContext(Board)} />
  </div>
)

function LevelIcon({ notice, className }: { notice: Notice; className?: string }) {
  const { tone, label } = levels[notice.incident.level]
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
              const { incident, times, rung } = notice
              return (
                // Com outro número, a linha nasce de novo e pisca de novo.
                <li key={rung} className="animate-notice">
                  <Link to={incidentLink(incident.id)} onClick={() => seen(notice)} className="flex gap-2.5 px-3 py-2.5 hover:bg-raised">
                    <LevelIcon notice={notice} className="mt-px" />
                    <span className="min-w-0 text-sm">
                      <span className="line-clamp-3 leading-snug font-semibold">{incident.title}</span>
                      <span className="block truncate text-soft">
                        {timeOfDay(incident.started_at)}, {sourcesText(incident)}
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

/** Uma faixa fina com o mais urgente. No celular ela fica acima do menu, e a página ganha o mesmo espaço embaixo. */
export function NoticeStrip({ notices, seen }: NoticesProps) {
  const [first] = byUrgency(notices)
  const others = notices.length - 1
  return (
    <div aria-live="polite">
      {first && (
        <section key={first.rung} aria-label="Aviso" data-strip className="flex h-13 animate-notice items-center border-t border-line bg-raised pr-1">
          <Link to={incidentLink(first.incident.id)} onClick={() => seen(first)} className="flex h-full min-w-0 flex-1 items-center gap-2.5 pl-4">
            <LevelIcon notice={first} />
            <span className="truncate text-[0.95rem] font-semibold">{first.incident.title}</span>
            {/* No celular não cabe tudo: com vários avisos, saber que há outros vale mais do que o lugar do primeiro. */}
            <span className={cx('truncate text-sm text-soft', others ? 'max-sm:hidden' : 'max-sm:max-w-2/5')}>{sourcesText(first.incident)}</span>
            {others > 0 && <span className="shrink-0 text-sm text-soft">e mais {others}</span>}
          </Link>
          <IconButton label="Dispensar os avisos" icon={X} onClick={() => seen()} />
        </section>
      )}
    </div>
  )
}
