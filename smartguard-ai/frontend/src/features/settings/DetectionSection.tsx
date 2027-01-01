import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { Meter } from '@/components/charts'
import { Button, LoadError, Loading, Notice, Panel, SelectField, Switch, TextField, useToast } from '@/components/ui'
import { AnalysisLabel } from '@/features/cameras/analysis-look'
import { useCameras } from '@/lib/cameras'
import { useDetection } from '@/lib/detection'
import { number, percent } from '@/lib/format'
import type { AnalysisEngine, AnalysisStatus, DetectionSettings } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { useSettings } from '@/lib/use-settings'

const devices = { cpu: 'Processador', intel: 'Placa de vídeo Intel', nvidia: 'Placa de vídeo NVIDIA' } as const

function Engine({ engine }: { engine: AnalysisEngine }) {
  const model = engine.models.find((item) => item.name === engine.model)
  const load = engine.load === null ? null : Math.min(100, engine.load * 100)
  return (
    <Panel title="Motor de análise">
      <div className="grid gap-4">
        {engine.problem && <Notice tone="critical" title={engine.problem} />}
        {engine.warning && <Notice tone="attention" title={engine.warning} />}
        {!engine.enabled && <Notice tone="attention" title="A análise está desligada em todas as câmeras" />}
        <dl className="grid gap-4 sm:grid-cols-3">
          <div>
            <dt className="text-sm text-soft">Modelo em uso</dt>
            <dd className="text-lg font-semibold">{model?.title ?? 'Nenhum'}</dd>
            {model && <dd className="text-sm text-soft">Licença {model.license}</dd>}
          </div>
          <div>
            <dt className="text-sm text-soft">Equipamento</dt>
            <dd className="text-lg font-semibold">{engine.device ? devices[engine.device] : 'Nenhum'}</dd>
            {engine.library && (
              <dd className="text-sm text-soft">
                {engine.library}, {engine.workers === 1 ? '1 análise por vez' : `${engine.workers} análises ao mesmo tempo`}
              </dd>
            )}
          </div>
          <div>
            <dt className="text-sm text-soft">Capacidade em uso</dt>
            <dd className="text-lg font-semibold">{percent(load)}</dd>
            {load !== null && (
              <dd className="mt-1.5">
                <Meter value={load} label="Capacidade de análise em uso" />
              </dd>
            )}
          </div>
          {engine.frigate && (
            <div>
              <dt className="text-sm text-soft">Frigate</dt>
              <dd className="text-lg font-semibold">{engine.frigate.online ? 'Funcionando' : 'Sem resposta'}</dd>
              {engine.frigate.version && <dd className="text-sm text-soft">Versão {engine.frigate.version}</dd>}
            </div>
          )}
        </dl>
      </div>
    </Panel>
  )
}

function Form({ saved, engine, save }: { saved: DetectionSettings; engine: AnalysisEngine | null; save: ReturnType<typeof useSettings<DetectionSettings>>['save'] }) {
  const toast = useToast()
  const errors = useFormErrors()
  const [draft, setDraft] = useState({ ...saved, history_days: String(saved.history_days) })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    save.mutate(
      { ...draft, history_days: Number(draft.history_days) },
      { onSuccess: () => toast('Configurações salvas'), onError: errors.capture },
    )
  }
  const models = engine?.models ?? []
  const missing = draft.model !== 'auto' && !models.some((item) => item.name === draft.model)
  return (
    <Panel title="Ajustes gerais" description="O que procurar e com quanto detalhe se escolhe em cada câmera.">
      <form onSubmit={submit} className="grid gap-5">
        {errors.message && <Notice tone="critical" title={errors.message} />}
        <Switch
          label="Analisar as imagens"
          hint="Desligada, nenhuma câmera reconhece pessoas ou veículos. A gravação continua."
          checked={draft.enabled}
          onChange={(enabled) => setDraft({ ...draft, enabled })}
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField
            label="Modelo"
            hint="Modelos maiores acertam mais e pedem um computador mais forte."
            value={draft.model}
            error={errors.fields.model}
            onChange={(event) => setDraft({ ...draft, model: event.target.value })}
          >
            <option value="auto">Automático, o mais leve</option>
            {models.map((item) => (
              <option key={item.name} value={item.name}>
                {item.title}
              </option>
            ))}
            {missing && <option value={draft.model}>{draft.model}, não instalado</option>}
          </SelectField>
          <SelectField
            label="Equipamento"
            hint="No automático, uma placa de vídeo compatível é usada quando existe."
            value={draft.device}
            error={errors.fields.device}
            onChange={(event) => setDraft({ ...draft, device: event.target.value as DetectionSettings['device'] })}
          >
            <option value="auto">Automático</option>
            {Object.entries(devices).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </SelectField>
          <TextField
            label="Guardar as passagens por (dias)"
            hint="Fotos e trajetos são dados pessoais. A contagem por hora, sem imagens, fica por cerca de 2 anos."
            type="number"
            inputMode="numeric"
            required
            min={1}
            max={365}
            value={draft.history_days}
            error={errors.fields.history_days}
            onChange={(event) => setDraft({ ...draft, history_days: event.target.value })}
          />
        </div>
        <div>
          <Button type="submit" variant="primary" busy={save.isPending}>
            Salvar
          </Button>
        </div>
      </form>
    </Panel>
  )
}

/** Desempenho de cada câmera: é o que diz se o computador dá conta. */
function Performance({ status }: { status: AnalysisStatus }) {
  const cameras = useCameras().data?.filter((camera) => camera.enabled) ?? []
  if (!cameras.length) return null
  const cell = 'py-2.5 pr-4 align-top'
  const measured = (value: number | null, unit = '', digits = 1) => (value === null ? 'sem dado' : `${number(value, digits)}${unit}`)
  return (
    <Panel title="Câmeras" description="A IA só olha as imagens em que algo mudou. Por isso analisa menos do que recebe.">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[36rem] text-left text-[0.95rem]">
          <thead className="text-sm text-soft">
            <tr className="border-b border-line">
              <th className="py-2 pr-4 font-medium">Câmera</th>
              <th className="py-2 pr-4 font-medium">Situação</th>
              <th className="py-2 pr-4 text-right font-medium">Recebidas por segundo</th>
              <th className="py-2 pr-4 text-right font-medium">Analisadas por segundo</th>
              <th className="py-2 text-right font-medium">Tempo de cada</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {cameras.map((camera) => {
              const own = status.cameras[camera.id] ?? status.unknown
              return (
                <tr key={camera.id}>
                  <td className={cell}>
                    <Link to={`/configuracoes/cameras/${camera.id}`} className="font-medium text-lens underline underline-offset-4">
                      {camera.name}
                    </Link>
                  </td>
                  <td className={cell}>
                    <AnalysisLabel status={own} reason />
                  </td>
                  <td className={`${cell} text-right tabular-nums`}>{measured(own.fps)}</td>
                  <td className={`${cell} text-right tabular-nums`}>{measured(own.analysed)}</td>
                  <td className="py-2.5 text-right align-top tabular-nums">{measured(own.ms, ' ms', 0)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </Panel>
  )
}

export function DetectionSection() {
  const { query, save } = useSettings<DetectionSettings>('detection')
  const detection = useDetection()
  const error = query.error ?? detection.error
  if (error)
    return (
      <LoadError
        error={error}
        retry={() => {
          void query.refetch()
          void detection.refetch()
        }}
      />
    )
  if (!query.data || !detection.data) return <Loading />
  const { engine } = detection.data
  return (
    <div className="grid gap-4">
      {engine ? (
        <Engine engine={engine} />
      ) : (
        <Notice tone="critical" title="O serviço de análise não está respondendo">
          A gravação e as imagens ao vivo continuam. Se isso durar mais de um minuto, confira o serviço Análise de imagens no Painel.
        </Notice>
      )}
      <Form saved={query.data} engine={engine} save={save} />
      <Performance status={detection.data} />
    </div>
  )
}
