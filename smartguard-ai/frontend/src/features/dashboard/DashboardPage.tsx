import { PageHeader } from '@/components/ui'
import { useCan, useMe } from '@/lib/session'
import { CamerasPanel } from './CamerasPanel'
import { EventsPanel } from './EventsPanel'
import { FirstSteps } from './FirstSteps'
import { HealthPanel } from './HealthPanel'
import { MovementPanel } from './MovementPanel'
import { RecordingPanel } from './RecordingPanel'
import { RiskPanel } from './RiskPanel'
import { SensorsPanel } from './SensorsPanel'
import { ServerPanel, ServicesPanel } from './ServerPanel'
import { useOverview } from './use-overview'

export function DashboardPage() {
  const me = useMe()
  const can = useCan()
  const overview = useOverview()
  return (
    <>
      <PageHeader title="Painel" description={`Situação atual de ${me.site_name}`} />
      <HealthPanel />
      <FirstSteps />
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(19rem,1fr)] xl:gap-5">
        <div className="grid gap-4 xl:gap-5">
          {can('incidents.view') && <RiskPanel />}
          <CamerasPanel />
          {can('incidents.view') && <EventsPanel />}
          {can('live.view') && <SensorsPanel />}
          <MovementPanel />
          <RecordingPanel />
          <ServerPanel overview={overview} />
        </div>
        <ServicesPanel overview={overview} />
      </div>
    </>
  )
}
