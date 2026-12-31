import type { UseQueryResult } from '@tanstack/react-query'
import { Hourglass } from 'lucide-react'
import type { ReactNode } from 'react'
import { Legend, Meter, TimeChart } from '@/components/charts'
import { Empty, LoadError, Loading, Panel, Status } from '@/components/ui'
import { ago, bitrate, bytes, duration, number, percent } from '@/lib/format'
import type { Metrics, Overview } from '@/lib/types'
import { useNow } from '@/lib/use-now'
import { useMetricsHistory } from './use-overview'

type Query = UseQueryResult<Overview>

/** Medições param de chegar quando o monitor cai: passado este prazo elas não são mais "atuais". */
const STALE_MS = 20_000

function Measure({ label, value, detail, meter }: { label: string; value: string; detail: ReactNode; meter?: ReactNode }) {
  return (
    <div className="grid content-start gap-2">
      <p className="text-sm text-soft">{label}</p>
      <p className="text-2xl font-semibold">{value}</p>
      {meter}
      <p className="text-sm text-soft">{detail}</p>
    </div>
  )
}

function Measures({ metrics }: { metrics: Metrics }) {
  const { cpu, memory, disk, gpus, network } = metrics
  return (
    <div className="grid grid-cols-2 gap-x-5 gap-y-6 md:grid-cols-4">
      <Measure
        label="Processador"
        value={percent(cpu.percent)}
        meter={<Meter value={cpu.percent} label="Uso do processador" />}
        detail={`${cpu.cores} núcleos${cpu.temperature ? `, ${number(cpu.temperature)} °C` : ''}`}
      />
      <Measure
        label="Memória"
        value={percent(memory.percent)}
        meter={<Meter value={memory.percent} label="Uso da memória" />}
        detail={`${bytes(memory.used, 1024)} de ${bytes(memory.total, 1024)}`}
      />
      {gpus.length === 0 ? (
        <Measure label="Placa de vídeo" value="Não há" detail="A análise vai usar o processador" />
      ) : (
        gpus.map((gpu) => (
          <Measure
            key={gpu.index}
            label={gpus.length > 1 ? `Placa de vídeo ${gpu.index + 1}` : 'Placa de vídeo'}
            value={percent(gpu.percent)}
            meter={gpu.percent !== null && <Meter value={gpu.percent} label={`Uso de ${gpu.name}`} />}
            detail={`${gpu.name}${gpu.temperature ? `, ${number(gpu.temperature)} °C` : ''}`}
          />
        ))
      )}
      {disk ? (
        <Measure
          label="Armazenamento"
          value={percent(disk.percent)}
          meter={<Meter value={disk.percent} label="Uso do armazenamento" warn={85} />}
          detail={`${bytes(disk.free)} livres de ${bytes(disk.total)}`}
        />
      ) : (
        <Measure label="Armazenamento" value="Sem acesso" detail="A pasta das gravações não foi encontrada" />
      )}
      <p className="col-span-full flex flex-wrap gap-x-6 gap-y-1 border-t border-line pt-4 text-sm text-soft">
        <span>Servidor ligado há {duration(metrics.uptime_seconds)}</span>
        {network && (
          <span>
            Rede: {bitrate(network.recv_bps)} recebendo, {bitrate(network.sent_bps)} enviando
          </span>
        )}
      </p>
    </div>
  )
}

function History() {
  const { data } = useMetricsHistory()
  if (!data) return null
  if (data.length < 4)
    return (
      <Empty icon={Hourglass} title="O histórico está começando">
        O gráfico aparece depois do primeiro minuto de medições.
      </Empty>
    )
  const series = [
    { key: 'cpu', label: 'Processador', color: 'var(--series-1)', values: data.map((p) => p.cpu) },
    { key: 'memory', label: 'Memória', color: 'var(--series-2)', values: data.map((p) => p.memory) },
    ...(data.some((p) => p.gpu !== null)
      ? [{ key: 'gpu', label: 'Placa de vídeo', color: 'var(--series-3)', values: data.map((p) => p.gpu) }]
      : []),
  ]
  const peak = (values: (number | null)[]) => percent(Math.max(...values.map((value) => value ?? 0)))
  return (
    <div className="mt-6 border-t border-line pt-5">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <h3 className="font-semibold">Última hora</h3>
        <Legend items={series.map(({ label, color, values }) => ({ label: `${label}, pico de`, color, value: peak(values) }))} />
      </div>
      <TimeChart
        times={data.map((p) => new Date(p.ts).getTime())}
        series={series}
        max={100}
        format={percent}
        gapMs={90_000}
        label="Uso do servidor na última hora, em porcentagem"
      />
    </div>
  )
}

export function ServerPanel({ overview }: { overview: Query }) {
  const now = useNow(5000)
  const { data, error, refetch } = overview
  const metrics = data?.metrics
  const stale = metrics ? now - new Date(metrics.ts).getTime() > STALE_MS : false
  return (
    <Panel
      title="Servidor"
      actions={metrics && stale && <Status tone="attention">Última medição {ago(metrics.ts, now)}</Status>}
    >
      {!data && error && <LoadError error={error} retry={() => void refetch()} />}
      {!data && !error && <Loading />}
      {data && !metrics && (
        <Empty icon={Hourglass} title="Aguardando a primeira medição">
          O monitor do sistema mede o servidor a cada 3 segundos.
        </Empty>
      )}
      {metrics && (
        <div className={stale ? 'opacity-60' : undefined}>
          <Measures metrics={metrics} />
        </div>
      )}
      {metrics && <History />}
    </Panel>
  )
}

export function ServicesPanel({ overview }: { overview: Query }) {
  const now = useNow()
  const services = overview.data?.services ?? []
  const down = services.filter((service) => service.status !== 'online').length
  if (!services.length) return null
  return (
    <Panel
      title="Serviços"
      actions={
        down ? (
          <Status tone="critical">{down === 1 ? '1 fora do ar' : `${down} fora do ar`}</Status>
        ) : (
          <Status tone="ok">Todos funcionando</Status>
        )
      }
    >
      <ul className="-my-1 divide-y divide-line">
        {services.map((service) => (
          <li key={service.name} className="flex items-center justify-between gap-3 py-2.5">
            <div className="min-w-0">
              <p className="font-medium">{service.label}</p>
              <p className="text-sm text-soft">
                {service.version ? `Versão ${service.version}, ` : ''}
                {service.status === 'online' ? 'ativo' : 'parado'} {ago(service.since, now)}
              </p>
            </div>
            {service.status === 'online' ? <Status tone="ok">Ativo</Status> : <Status tone="critical">Fora do ar</Status>}
          </li>
        ))}
      </ul>
    </Panel>
  )
}
