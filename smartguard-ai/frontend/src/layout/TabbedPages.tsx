import type { LucideIcon } from 'lucide-react'
import { NavLink, Outlet } from 'react-router-dom'
import { cx } from '@/lib/cx'

/** Páginas irmãs, com o título e as abas em cima. */
export function TabbedPages({ title, pages }: { title: string; pages: { to: string; label: string; icon: LucideIcon }[] }) {
  return (
    <>
      <div className="mb-5 flex flex-wrap items-end gap-x-8 border-b border-line">
        <h1 className="pb-2 text-2xl font-bold tracking-tight sm:text-[1.75rem]">{title}</h1>
        <nav aria-label={title} className="flex gap-1 overflow-x-auto [scrollbar-width:none]">
          {pages.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end
              className={({ isActive }) =>
                cx(
                  '-mb-px flex min-h-11 items-center gap-2 border-b-2 px-3 text-[0.95rem] font-medium whitespace-nowrap',
                  isActive ? 'border-lens text-ink' : 'border-transparent text-soft hover:text-ink',
                )
              }
            >
              {/* No celular o nome basta. Com o desenho, a última aba ficaria fora da tela. */}
              <Icon aria-hidden className="size-4 max-sm:hidden" />
              {label}
            </NavLink>
          ))}
        </nav>
      </div>
      <Outlet />
    </>
  )
}
