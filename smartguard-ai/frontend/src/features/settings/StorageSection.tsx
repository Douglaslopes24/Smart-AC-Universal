import { useState, type FormEvent } from 'react'
import { Meter } from '@/components/charts'
import { Button, LoadError, Loading, Notice, Panel, TextField, useConfirm, useToast } from '@/components/ui'
import { useCameras } from '@/lib/cameras'
import { bytes, dayCount, percent, shortDate } from '@/lib/format'
import { useRemoveLost, useStorage } from '@/lib/recordings'
import type { RecordingSettings, StorageStatus } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { useSettings } from '@/lib/use-settings'
import { storageMessages } from './storage-messages'

function Lost({ lost }: { lost: NonNullable<StorageStatus['lost']> }) {
  const confirm = useConfirm()
  const toast = useToast()
  const remove = useRemoveLost()
  const size = bytes(lost.bytes)
  const ask = async () => {
    const sure = await confirm({
      title: 'Excluir as gravações sem câmera?',
      body: `São ${size}. Depois de excluídas, não há como recuperar.`,
      confirm: 'Excluir gravações',
      danger: true,
    })
    if (sure) remove.mutate(undefined, { onError: (error) => toast(error.message, 'critical') })
  }
  return (
    <Notice
      tone="attention"
      title={`${size} de gravações sem câmera`}
      action={
        <Button small busy={remove.isPending || lost.removing} onClick={() => void ask()}>
          {lost.removing ? 'Excluindo' : 'Excluir'}
        </Button>
      }
    >
      Sobraram de uma instalação anterior. Elas não aparecem em Gravações e não são apagadas sozinhas.
    </Notice>
  )
}

function Usage({ storage, retention }: { storage: StorageStatus; retention: number }) {
  const cameras = useCameras()
  const names = new Map(cameras.data?.map((camera) => [camera.id, camera.name]))
  const rows = [...storage.cameras].sort((a, b) => b.bytes - a.bytes)
  const others = Math.max(0, storage.used - (storage.recordings ?? 0) - (storage.clips ?? 0))
  const measured = (value: number | null) => (value === null ? 'medindo' : bytes(value))
  const short = storage.fits_days !== null && storage.fits_days < retention
  return (
    <Panel title="Uso do disco">
      <div className="grid gap-4">
        {storage.code && (
          <Notice tone={storage.level === 'critical' ? 'critical' : 'attention'} title={storageMessages[storage.code].title}>
            {storageMessages[storage.code].text}
          </Notice>
        )}
        {storage.lost && <Lost lost={storage.lost} />}
        <div className="grid gap-2">
          <p className="flex flex-wrap items-baseline justify-between gap-x-4">
            <span className="text-2xl font-semibold">{percent(storage.percent)} em uso</span>
            <span className="text-sm text-soft">
              {bytes(storage.free)} livres de {bytes(storage.total)}
            </span>
          </p>
          <Meter value={storage.percent} label="Uso do disco" warn={85} />
        </div>
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          {[
            ['Gravação contínua', measured(storage.recordings)],
            ['Vídeos salvos', measured(storage.clips)],
            ['Outros arquivos', storage.recordings === null ? 'medindo' : bytes(others)],
            ['Gravação por dia', measured(storage.per_day)],
          ].map(([label, value]) => (
            <div key={label}>
              <dt className="text-sm text-soft">{label}</dt>
              <dd className="text-lg font-semibold">{value}</dd>
            </div>
          ))}
        </dl>
        {storage.fits_days !== null && (
          <p className={short ? 'text-[0.95rem] font-medium text-attention' : 'text-[0.95rem] text-soft'}>
            {short
              ? `No ritmo atual, o disco guarda ${dayCount(storage.fits_days)} de gravação, e o prazo é de ${dayCount(retention)}. As imagens mais antigas saem antes.`
              : `No ritmo atual, o disco guarda ${dayCount(storage.fits_days)} de gravação.`}
          </p>
        )}
        {rows.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[0.95rem]">
              <thead className="text-sm text-soft">
                <tr className="border-b border-line">
                  <th className="py-2 pr-4 font-medium">Câmera</th>
                  <th className="py-2 pr-4 text-right font-medium">Ocupa</th>
                  <th className="py-2 text-right font-medium">Imagem mais antiga</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {rows.map((row) => (
                  <tr key={row.id}>
                    <td className="py-2 pr-4">{names.get(row.id) ?? 'Câmera excluída'}</td>
                    <td className="py-2 pr-4 text-right tabular-nums">{bytes(row.bytes)}</td>
                    <td className="py-2 text-right tabular-nums">{shortDate(row.oldest)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Panel>
  )
}

const groups: { title: string; hint: string; fields: { key: keyof RecordingSettings; label: string; min: number; max: number }[] }[] = [
  {
    title: 'Por quanto tempo guardar',
    hint: 'Guarde só pelo tempo necessário: imagens de pessoas são dados pessoais. Trechos protegidos não são apagados.',
    fields: [
      { key: 'retention_days', label: 'Gravação contínua (dias)', min: 1, max: 3650 },
      { key: 'clip_retention_days', label: 'Vídeos de eventos e momentos (dias)', min: 1, max: 3650 },
    ],
  },
  {
    title: 'Vídeo de cada evento',
    hint: 'Quanto mostrar antes e depois do que aconteceu. Cada câmera pode ter o seu próprio ajuste.',
    fields: [
      { key: 'pre_seconds', label: 'Antes do evento (segundos)', min: 0, max: 300 },
      { key: 'post_seconds', label: 'Depois do evento (segundos)', min: 5, max: 600 },
    ],
  },
  {
    title: 'Limite do disco',
    hint: 'No limite, as gravações mais antigas são apagadas antes do prazo, para a gravação nunca parar.',
    fields: [
      { key: 'warn_percent', label: 'Avisar ao chegar em (%)', min: 50, max: 97 },
      { key: 'limit_percent', label: 'Apagar as antigas ao chegar em (%)', min: 55, max: 98 },
    ],
  },
]

export function StorageSection() {
  const { query, save } = useSettings<RecordingSettings>('recording')
  const storage = useStorage()
  const errors = useFormErrors()
  const toast = useToast()
  const [draft, setDraft] = useState<Partial<Record<keyof RecordingSettings, string>>>({})
  if (query.error) return <LoadError error={query.error} retry={() => void query.refetch()} />
  if (!query.data) return <Loading />
  const saved = query.data
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    const changes = Object.fromEntries(Object.entries(draft).map(([key, value]) => [key, Number(value)]))
    save.mutate(
      { ...saved, ...changes },
      {
        onSuccess: () => {
          setDraft({})
          toast('Configurações salvas')
        },
        onError: errors.capture,
      },
    )
  }
  return (
    <div className="grid gap-4">
      {storage.data ? (
        <Usage storage={storage.data} retention={saved.retention_days} />
      ) : storage.isPending ? (
        <Loading />
      ) : (
        <Notice tone="attention" title="O gravador não está informando o uso do disco">
          Se isso continuar por mais de um minuto, confira o serviço Gravador em Sistema.
        </Notice>
      )}
      <Panel title="Gravação" description="Valem para todas as câmeras que não têm ajuste próprio.">
        <form onSubmit={submit} className="grid gap-6">
          {errors.message && <Notice tone="critical" title={errors.message} />}
          {groups.map(({ title, hint, fields }) => (
            <fieldset key={title} className="grid gap-3">
              <legend className="mb-1 font-semibold">{title}</legend>
              <p className="-mt-2 max-w-prose text-sm text-soft">{hint}</p>
              <div className="grid gap-4 sm:grid-cols-2">
                {fields.map(({ key, label, min, max }) => (
                  <TextField
                    key={key}
                    label={label}
                    type="number"
                    inputMode="numeric"
                    required
                    min={min}
                    max={max}
                    value={draft[key] ?? String(saved[key])}
                    error={errors.fields[key]}
                    onChange={(event) => setDraft({ ...draft, [key]: event.target.value })}
                  />
                ))}
              </div>
            </fieldset>
          ))}
          <div>
            <Button type="submit" variant="primary" busy={save.isPending} disabled={!Object.keys(draft).length}>
              Salvar
            </Button>
          </div>
        </form>
      </Panel>
    </div>
  )
}
