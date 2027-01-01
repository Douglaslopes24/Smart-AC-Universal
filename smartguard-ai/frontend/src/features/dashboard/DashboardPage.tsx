import { PageHeader } from '@/components/ui'
import { useMe } from '@/lib/session'
import { CamerasPanel } from './CamerasPanel'
import { MovementPanel } from './MovementPanel'
import { RecordingPanel } from './RecordingPanel'
import { ServerPanel, ServicesPanel } from './ServerPanel'
import { useOverview } from './use-overview'

export function DashboardPage() {
  const me = useMe()
  const overview = useOverview()
  return (
    <>
      <PageHeader title="Painel" description={`Situação atual de ${me.site_name}`} />
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(19rem,1fr)] xl:gap-5">
        <div className="grid gap-4 xl:gap-5">
          <CamerasPanel />
          <MovementPanel />
          <RecordingPanel />
          <ServerPanel overview={overview} />
        </div>
        <ServicesPanel overview={overview} />
      </div>
    </>
  )
}
