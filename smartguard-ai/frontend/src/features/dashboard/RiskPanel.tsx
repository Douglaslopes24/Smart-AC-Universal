import { ShieldCheck } from 'lucide-react'
import { Link } from 'react-router-dom'
import { LoadError, Loading, Panel, Status } from '@/components/ui'
import { number } from '@/lib/format'
import { useIncidents, useRiskNow } from '@/lib/incidents'
import { RiskRuler } from '../incidents/incident-look'
import { IncidentRow } from '../incidents/IncidentRow'

function Figure({ label, value, to }: { label: string; value: number; to: string }) {
  return (
    <div>
      <dt className="text-sm text-soft">{label}</dt>
      <dd>
        <Link to={to} aria-label={`${label}: ${number(value)}`} className="text-2xl font-semibold hover:underline">
          {number(value)}
        </Link>
      </dd>
    </div>
  )
}

/** O risco deste momento, o que espera por alguém e os últimos incidentes. */
export function RiskPanel() {
  const now = useRiskNow()
  const latest = useIncidents({ limit: 3 })
  return (
    <Panel
      title="Incidentes"
      actions={
        <Link to="/incidentes" className="font-medium text-lens underline underline-offset-4">
          Ver todos
        </Link>
      }
    >
      {now.error && !now.data ? (
        <LoadError error={now.error} retry={() => void now.refetch()} />
      ) : !now.data ? (
        <Loading />
      ) : (
        <div className="grid gap-5">
          <div className="grid items-center gap-5 sm:grid-cols-2">
            {now.data.open ? (
              <div data-risk-now={now.data.score}>
                <p className="mb-2 text-sm text-soft">Risco agora</p>
                <RiskRuler score={now.data.score} level={now.data.level} />
              </div>
            ) : (
              <div data-risk-now={0}>
                <p className="mb-2 text-sm text-soft">Risco agora</p>
                <Status tone="ok" icon={ShieldCheck} className="text-base whitespace-normal">
                  Nenhum incidente em andamento
                </Status>
              </div>
            )}
            <dl className="grid grid-cols-3 items-end gap-4">
              <Figure label="Em andamento" value={now.data.open} to="/incidentes?situacao=aberto&periodo=tudo" />
              <Figure label="Para conferir" value={now.data.pending} to="/incidentes?situacao=pending&nivel=suspect&periodo=30" />
              <Figure label="Críticos hoje" value={now.data.critical_today} to="/incidentes?nivel=critical&periodo=hoje" />
            </dl>
          </div>
          {latest.items.length > 0 && (
            <div className="border-t border-line pt-3">
              <ul data-incidents className="-my-3 divide-y divide-line">
                {latest.items.map((incident) => (
                  <IncidentRow key={incident.id} incident={incident} />
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </Panel>
  )
}
