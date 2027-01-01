import { Building2, Cctv, HardDrive, ScanSearch, UsersRound } from 'lucide-react'
import { NavLink, Outlet } from 'react-router-dom'
import { PageHeader } from '@/components/ui'
import { cx } from '@/lib/cx'
import { useCan } from '@/lib/session'

/** Seções das configurações. Cada fase acrescenta as suas aqui. */
export const settingsSections = [
  { to: 'cameras', label: 'Câmeras', icon: Cctv, permission: 'cameras.manage' },
  { to: 'ia', label: 'Inteligência artificial', icon: ScanSearch, permission: 'settings.manage' },
  { to: 'armazenamento', label: 'Armazenamento', icon: HardDrive, permission: 'settings.manage' },
  { to: 'local', label: 'Local', icon: Building2, permission: 'settings.manage' },
  { to: 'usuarios', label: 'Usuários', icon: UsersRound, permission: 'users.manage' },
]

export function SettingsPage() {
  const can = useCan()
  return (
    <>
      <PageHeader title="Configurações" />
      <div className="grid gap-5 lg:grid-cols-[13rem_minmax(0,1fr)] lg:gap-8">
        <nav aria-label="Seções" className="-mx-4 flex gap-1 overflow-x-auto px-4 [scrollbar-width:none] lg:mx-0 lg:grid lg:content-start lg:px-0">
          {settingsSections
            .filter((section) => can(section.permission))
            .map(({ to, label, icon: Icon }) => (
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
