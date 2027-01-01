import { Cctv, ChartColumn, History, LayoutDashboard, ServerCog, SlidersHorizontal, type LucideIcon } from 'lucide-react'

export interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  permission?: string
}

/** Só entram aqui páginas que já funcionam. A ordem define o que aparece primeiro no celular. */
export const navigation: NavItem[] = [
  { to: '/', label: 'Painel', icon: LayoutDashboard },
  { to: '/cameras', label: 'Câmeras', icon: Cctv, permission: 'live.view' },
  { to: '/gravacoes', label: 'Gravações', icon: History, permission: 'recordings.view' },
  { to: '/analise', label: 'Análise', icon: ChartColumn, permission: 'analytics.view' },
  { to: '/sistema', label: 'Sistema', icon: ServerCog, permission: 'audit.view' },
  { to: '/configuracoes', label: 'Configurações', icon: SlidersHorizontal, permission: 'settings.manage' },
]
