import {
  BellRing, Building2, Cctv, Flame, Gauge, HardDrive, HouseWifi, MessageCircle, ScanSearch, Send, Shapes, TriangleAlert, UsersRound,
} from 'lucide-react'
import { Navigate, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { PageHeader, SelectField } from '@/components/ui'
import { allowed } from '@/layout/navigation'
import { cx } from '@/lib/cx'
import { useCan } from '@/lib/session'

/** Seções das configurações. Cada fase acrescenta as suas aqui. */
const sections = [
  { to: 'cameras', label: 'Câmeras', icon: Cctv, permissions: ['cameras.manage'] },
  { to: 'zonas', label: 'Zonas', icon: Shapes, permissions: ['zones.manage'] },
  { to: 'ia', label: 'Inteligência artificial', icon: ScanSearch, permissions: ['settings.manage'] },
  { to: 'comportamento', label: 'Comportamento', icon: TriangleAlert, permissions: ['settings.manage'] },
  { to: 'risco', label: 'Nota de risco', icon: Gauge, permissions: ['settings.manage'] },
  { to: 'ambiente', label: 'Fogo, fumaça e água', icon: Flame, permissions: ['settings.manage'] },
  { to: 'alertas', label: 'Alertas', icon: BellRing, permissions: ['alerts.manage'] },
  { to: 'telegram', label: 'Telegram', icon: Send, permissions: ['settings.manage'] },
  { to: 'whatsapp', label: 'WhatsApp', icon: MessageCircle, permissions: ['settings.manage'] },
  { to: 'home-assistant', label: 'Home Assistant', icon: HouseWifi, permissions: ['settings.manage'] },
  { to: 'armazenamento', label: 'Armazenamento', icon: HardDrive, permissions: ['settings.manage'] },
  { to: 'local', label: 'Local', icon: Building2, permissions: ['settings.manage'] },
  { to: 'usuarios', label: 'Usuários', icon: UsersRound, permissions: ['users.manage'] },
]

/** Abre na primeira seção que a conta pode ver. */
export function SettingsIndex() {
  const first = allowed(sections, useCan())[0]
  return <Navigate to={first ? first.to : '/'} replace />
}

export function SettingsPage() {
  const shown = allowed(sections, useCan())
  const { pathname } = useLocation()
  const navigate = useNavigate()
  return (
    <>
      <PageHeader title="Configurações" />
      <div className="grid gap-5 lg:grid-cols-[13rem_minmax(0,1fr)] lg:gap-8">
        {/* Em telas estreitas são seções demais para abas: a lista do próprio aparelho mostra todas de uma vez. */}
        <SelectField
          label="Seção"
          className="lg:hidden"
          value={shown.find(({ to }) => pathname.split('/')[2] === to)?.to ?? ''}
          onChange={(event) => void navigate(`/configuracoes/${event.target.value}`)}
        >
          {shown.map(({ to, label }) => (
            <option key={to} value={to}>
              {label}
            </option>
          ))}
        </SelectField>
        <nav aria-label="Seções" className="hidden gap-1 lg:grid lg:content-start">
          {shown.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                cx(
                  'flex min-h-11 items-center gap-2.5 rounded-field px-3 text-[0.95rem] font-medium whitespace-nowrap',
                  isActive ? 'bg-lens-wash text-ink' : 'text-soft hover:bg-raised hover:text-ink',
                )
              }
            >
              <Icon aria-hidden className="size-[1.15rem]" />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="min-w-0 max-w-4xl">
          <Outlet />
        </div>
      </div>
    </>
  )
}
