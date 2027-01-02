import { Cctv, ChartColumn, History, LayoutDashboard, ServerCog, Siren, SlidersHorizontal, type LucideIcon } from 'lucide-react'

export interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  /** Basta uma delas. */
  permissions?: string[]
}

/** O que quem entrou pode abrir. */
export const allowed = <T extends { permissions?: string[] }>(items: T[], can: (permission: string) => boolean): T[] =>
  items.filter(({ permissions }) => !permissions || permissions.some(can))

/** Só entram aqui páginas que já funcionam. A ordem define o que aparece primeiro no celular. */
export const navigation: NavItem[] = [
  { to: '/', label: 'Painel', icon: LayoutDashboard },
  { to: '/cameras', label: 'Câmeras', icon: Cctv, permissions: ['live.view'] },
  { to: '/incidentes', label: 'Incidentes', icon: Siren, permissions: ['incidents.view'] },
  { to: '/gravacoes', label: 'Gravações', icon: History, permissions: ['recordings.view'] },
  { to: '/analise', label: 'Análise', icon: ChartColumn, permissions: ['analytics.view', 'incidents.view'] },
  { to: '/sistema', label: 'Sistema', icon: ServerCog, permissions: ['audit.view'] },
  {
    to: '/configuracoes', label: 'Configurações', icon: SlidersHorizontal,
    permissions: ['cameras.manage', 'zones.manage', 'alerts.manage', 'settings.manage', 'users.manage'],
  },
]
