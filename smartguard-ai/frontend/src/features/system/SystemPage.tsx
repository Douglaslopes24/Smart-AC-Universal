import { useQueryClient } from '@tanstack/react-query'
import { ClipboardList, ScrollText, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Button, Empty, LoadError, Loading, PageHeader, Panel, SelectField, Status, Tabs } from '@/components/ui'
import { dateTime, timeWithSeconds } from '@/lib/format'
import type { AuditEntry, SystemLog } from '@/lib/types'
import { usePages } from '@/lib/use-pages'
import { describeAudit } from './audit-text'

const tabs = [
  { value: 'registros', label: 'Registros', icon: ScrollText },
  { value: 'auditoria', label: 'Auditoria', icon: ClipboardList },
] as const
type Tab = (typeof tabs)[number]['value']

const levels: Record<string, { label: string; tone: 'attention' | 'critical' }> = {
  WARNING: { label: 'Atenção', tone: 'attention' },
  ERROR: { label: 'Erro', tone: 'critical' },
  CRITICAL: { label: 'Grave', tone: 'critical' },
}

function More({ query }: { query: { hasNextPage: boolean; isFetchingNextPage: boolean; fetchNextPage: () => unknown } }) {
  if (!query.hasNextPage) return null
  return (
    <div className="mt-4 text-center">
      <Button busy={query.isFetchingNextPage} onClick={() => query.fetchNextPage()}>
        Carregar mais
      </Button>
    </div>
  )
}

function Logs() {
  const [level, setLevel] = useState('')
  const client = useQueryClient()
  const query = usePages<SystemLog>(['system', 'logs'], '/system/logs', { level: level || undefined })
  return (
    <Panel
      title="Registros do sistema"
      description="Falhas e alertas técnicos dos últimos 30 dias."
      actions={
        <div className="flex items-end gap-2">
          <SelectField label="Mostrar" value={level} onChange={(event) => setLevel(event.target.value)}>
            <option value="">Todos</option>
            <option value="WARNING">Atenção</option>
            <option value="ERROR">Erros</option>
            <option value="CRITICAL">Graves</option>
          </SelectField>
          <Button onClick={() => void client.invalidateQueries({ queryKey: ['system', 'logs'] })}>Atualizar</Button>
        </div>
      }
    >
      {query.isPending && <Loading />}
      {query.error && <LoadError error={query.error} retry={() => void query.refetch()} />}
      {query.data && !query.items.length && (
        <Empty icon={ShieldCheck} title="Nenhum registro">
          {level ? 'Nada com este nível no período.' : 'Nenhuma falha registrada nos últimos 30 dias.'}
        </Empty>
      )}
      <ul className="divide-y divide-line">
        {query.items.map((log) => {
          const kind = levels[log.level] ?? levels.WARNING!
          const details = { ...log.context, ...(log.exception && { erro: log.exception }) }
          return (
            <li key={log.id} className="grid gap-x-4 gap-y-1 py-3 md:grid-cols-[11rem_7rem_minmax(0,1fr)]">
              <time dateTime={log.at} className="text-sm text-soft tabular-nums">
                {dateTime(log.at).split(',')[0]} {timeWithSeconds(log.at)}
              </time>
              <Status tone={kind.tone}>{kind.label}</Status>
              <div className="min-w-0">
                <p className="break-words">{log.message}</p>
                <p className="text-sm text-soft">Serviço: {log.service}</p>
                {Object.keys(details).length > 0 && (
                  <details className="mt-1 text-sm">
                    <summary className="py-1 text-lens">Detalhes técnicos</summary>
                    <pre className="mt-1 max-h-72 overflow-auto rounded-field bg-deep p-3 text-xs">
                      {Object.entries(details)
                        .map(([key, value]) => `${key}: ${typeof value === 'string' ? value : JSON.stringify(value)}`)
                        .join('\n')}
                    </pre>
                  </details>
                )}
              </div>
            </li>
          )
        })}
      </ul>
      <More query={query} />
    </Panel>
  )
}

function Audit() {
  const query = usePages<AuditEntry>(['system', 'audit'], '/system/audit')
  return (
    <Panel title="Auditoria" description="Quem entrou, o que mudou e de onde. Guardada por um ano.">
      {query.isPending && <Loading />}
      {query.error && <LoadError error={query.error} retry={() => void query.refetch()} />}
      <ul className="divide-y divide-line">
        {query.items.map((entry) => (
          <li key={entry.id} className="grid gap-x-4 gap-y-0.5 py-3 md:grid-cols-[11rem_minmax(0,1fr)_10rem]">
            <time dateTime={entry.at} className="text-sm text-soft tabular-nums">
              {dateTime(entry.at)}
            </time>
            <p className="break-words">{describeAudit(entry)}</p>
            <p className="text-sm text-soft md:text-right">{entry.ip ?? 'no servidor'}</p>
          </li>
        ))}
      </ul>
      <More query={query} />
    </Panel>
  )
}

export function SystemPage() {
  const [params, setParams] = useSearchParams()
  const tab = (tabs.find((item) => item.value === params.get('aba'))?.value ?? 'registros') as Tab
  return (
    <>
      <PageHeader title="Sistema" />
      <Tabs label="Sistema" value={tab} onChange={(value) => setParams({ aba: value }, { replace: true })} items={[...tabs]} />
      {tab === 'registros' ? <Logs /> : <Audit />}
    </>
  )
}
