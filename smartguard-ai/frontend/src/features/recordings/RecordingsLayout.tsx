import { Clapperboard, History } from 'lucide-react'
import { TabbedPages } from '@/layout/TabbedPages'

const pages = [
  { to: '/gravacoes', label: 'Assistir', icon: History },
  { to: '/gravacoes/salvos', label: 'Vídeos salvos', icon: Clapperboard },
]

export const RecordingsLayout = () => <TabbedPages title="Gravações" pages={pages} />
