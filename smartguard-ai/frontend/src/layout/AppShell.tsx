import { CircleUserRound, Ellipsis, LogOut, Moon, Sun, WifiOff } from 'lucide-react'
import { Suspense, useEffect, useMemo, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { Wordmark } from '@/components/brand'
import { Dialog, Loading, useToast } from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import { cx } from '@/lib/cx'
import { useRiskNow } from '@/lib/incidents'
import { useRealtime } from '@/lib/realtime'
import { useCan, useMe, useSession } from '@/lib/session'
import { applyTheme, useTheme } from '@/lib/theme'
import { allowed, navigation, type NavItem } from './navigation'
import { NoticeBoard, NoticeList, NoticeStrip, useNotices } from './Notices'

const MOBILE_SLOTS = 4

const sideLink = ({ isActive }: { isActive: boolean }) =>
  cx(
    'flex min-h-11 items-center gap-3 rounded-field px-3 text-[0.95rem] font-medium transition-colors',
    isActive ? 'bg-lens-wash text-ink' : 'text-soft hover:bg-raised hover:text-ink',
  )

function useVisibleItems(): NavItem[] {
  const can = useCan()
  return useMemo(() => allowed(navigation, can), [can])
}

/** Quantos incidentes sérios esperam por quem pode conferir. Aparece ao lado do menu deles. */
function useWaiting(): string | null {
  const reviews = useCan()('incidents.review')
  // O painel inicial lê o mesmo dado para todos. Quem não confere incidentes não tem o que fazer com este número.
  const { data } = useRiskNow(reviews)
  const count = reviews ? data?.pending : 0
  return count ? (count > 99 ? '99+' : String(count)) : null
}

function Waiting({ count, className }: { count: string; className?: string }) {
  return (
    <span className={cx('rounded-full bg-lens text-center font-semibold text-lens-ink tabular-nums', className)}>
      {count}
      <span className="sr-only"> para conferir</span>
    </span>
  )
}

function useSignOut() {
  const { signedOut } = useSession()
  const toast = useToast()
  const navigate = useNavigate()
  return async () => {
    try {
      await api.post('/auth/logout')
      signedOut()
      void navigate('/', { replace: true })
    } catch (error) {
      toast(errorMessage(error), 'critical')
    }
  }
}

function AccountActions({ onNavigate }: { onNavigate?: () => void }) {
  const theme = useTheme()
  const signOut = useSignOut()
  const ThemeIcon = theme === 'dark' ? Sun : Moon
  const plain = 'flex min-h-11 w-full items-center gap-3 rounded-field px-3 text-[0.95rem] font-medium text-soft hover:bg-raised hover:text-ink'
  return (
    <>
      <NavLink to="/conta" className={sideLink} onClick={onNavigate}>
        <CircleUserRound aria-hidden className="size-5" />
        Minha conta
      </NavLink>
      <button type="button" className={plain} onClick={() => applyTheme(theme === 'dark' ? 'light' : 'dark')}>
        <ThemeIcon aria-hidden className="size-5" />
        {theme === 'dark' ? 'Usar tema claro' : 'Usar tema escuro'}
      </button>
      <button type="button" className={plain} onClick={() => void signOut()}>
        <LogOut aria-hidden className="size-5" />
        Sair
      </button>
    </>
  )
}

function ConnectionBanner() {
  const { connection } = useRealtime()
  // Quedas de um instante não merecem aviso.
  const [late, setLate] = useState(false)
  useEffect(() => {
    if (connection !== 'lost') {
      setLate(false)
      return
    }
    const timer = setTimeout(() => setLate(true), 2500)
    return () => clearTimeout(timer)
  }, [connection])
  if (!late) return null
  return (
    <p role="alert" className="flex items-center justify-center gap-2 bg-critical-wash px-4 py-2 text-sm font-medium">
      <WifiOff aria-hidden className="size-4 text-critical" />
      Sem conexão com o servidor. Os dados na tela podem estar desatualizados. Tentando de novo.
    </p>
  )
}

export function AppShell() {
  const me = useMe()
  const items = useVisibleItems()
  const { connection } = useRealtime()
  const { pathname } = useLocation()
  const [menuOpen, setMenuOpen] = useState(false)
  const notices = useNotices()
  const unseen = notices.notices.length
  const waiting = useWaiting()

  useEffect(() => {
    window.scrollTo(0, 0)
  }, [pathname])
  useEffect(() => {
    const current = items.find((item) => (item.to === '/' ? pathname === '/' : pathname.startsWith(item.to)))
    // O número na aba mostra que há avisos a quem está em outra página do navegador.
    document.title = `${unseen ? `(${unseen}) ` : ''}${current ? `${current.label} · ` : ''}${me.site_name}`
  }, [items, me.site_name, pathname, unseen])

  const bar = items.slice(0, MOBILE_SLOTS)
  const extra = items.slice(MOBILE_SLOTS)
  const barLink = 'flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 text-xs font-medium'

  return (
    <div className="min-h-full lg:grid lg:grid-cols-[15.5rem_minmax(0,1fr)]">
      <a
        href="#conteudo"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-field focus:bg-lens focus:px-4 focus:py-2 focus:text-lens-ink"
      >
        Ir para o conteúdo
      </a>

      <aside className="sticky top-0 hidden h-dvh flex-col gap-6 border-r border-line bg-deep p-4 lg:flex">
        <div className="px-2 pt-1">
          <Wordmark on={connection === 'open'} />
          <p className="mt-2 truncate text-sm text-soft" title={me.site_name}>
            {me.site_name}
          </p>
        </div>
        <nav aria-label="Principal" className="grid min-h-0 content-start gap-1 overflow-y-auto">
          {items.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} end={to === '/'} className={sideLink}>
              <Icon aria-hidden className="size-5" />
              {label}
              {to === '/incidentes' && waiting && <Waiting count={waiting} className="ml-auto min-w-6 px-1.5 text-sm" />}
            </NavLink>
          ))}
        </nav>
        <NoticeList {...notices} />
        <div className="grid gap-1 border-t border-line pt-3">
          <p className="truncate px-3 pb-1 text-sm text-soft">{me.user.full_name}</p>
          <AccountActions />
        </div>
      </aside>

      <div className="flex min-h-dvh min-w-0 flex-col">
        <ConnectionBanner />
        <header className="flex items-center justify-between gap-3 border-b border-line bg-deep px-4 py-2.5 lg:hidden">
          <Wordmark on={connection === 'open'} />
          <span className="truncate text-sm text-soft">{me.site_name}</span>
        </header>
        <main
          id="conteudo"
          tabIndex={-1}
          className="mx-auto w-full max-w-[105rem] flex-1 px-4 pt-5 pb-[calc(5.5rem+var(--strip,0rem)+env(safe-area-inset-bottom))] outline-none sm:px-6 lg:px-8 lg:pt-7 lg:pb-10"
        >
          <NoticeBoard value={notices}>
            <Suspense fallback={<Loading />}>
              <Outlet />
            </Suspense>
          </NoticeBoard>
        </main>
      </div>

      <div className="fixed inset-x-0 bottom-0 z-30 lg:hidden">
        <NoticeStrip {...notices} />
        <nav aria-label="Principal" className="flex border-t border-line bg-deep pb-[env(safe-area-inset-bottom)]">
          {bar.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} end={to === '/'} className={({ isActive }) => cx(barLink, isActive ? 'text-lens' : 'text-soft')}>
              <span className="relative">
                <Icon aria-hidden className="size-[1.35rem]" />
                {to === '/incidentes' && waiting && (
                  <Waiting count={waiting} className="absolute -top-1.5 left-3.5 min-w-4.5 px-1 text-[0.7rem] leading-4.5" />
                )}
              </span>
              {label}
            </NavLink>
          ))}
          <button type="button" className={cx(barLink, 'text-soft')} onClick={() => setMenuOpen(true)}>
            <Ellipsis aria-hidden className="size-[1.35rem]" />
            Mais
          </button>
        </nav>
      </div>

      <Dialog open={menuOpen} onClose={() => setMenuOpen(false)} title={me.user.full_name} description={me.site_name}>
        <div className="grid gap-1">
          {extra.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} className={sideLink} onClick={() => setMenuOpen(false)}>
              <Icon aria-hidden className="size-5" />
              {label}
            </NavLink>
          ))}
          <AccountActions onNavigate={() => setMenuOpen(false)} />
        </div>
      </Dialog>
    </div>
  )
}
