import { CalendarClock, ChartColumn, TriangleAlert } from 'lucide-react'
import { Navigate } from 'react-router-dom'
import { allowed } from '@/layout/navigation'
import { TabbedPages } from '@/layout/TabbedPages'
import { useCan } from '@/lib/session'
import { AnalysisPage } from './AnalysisPage'

const pages = [
  { to: '/analise', label: 'Movimento', icon: ChartColumn, permissions: ['analytics.view'] },
  { to: '/analise/padroes', label: 'Padrões', icon: CalendarClock, permissions: ['analytics.view'] },
  { to: '/analise/comportamento', label: 'Acontecimentos', icon: TriangleAlert, permissions: ['incidents.view'] },
]

export const AnalysisLayout = () => <TabbedPages title="Análise" pages={allowed(pages, useCan())} />

/** Quem só acompanha acontecimentos abre direto neles. */
export const AnalysisIndex = () => (useCan()('analytics.view') ? <AnalysisPage /> : <Navigate to="/analise/comportamento" replace />)
