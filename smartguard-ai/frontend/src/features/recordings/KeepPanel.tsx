import { useMutation, useQueryClient } from '@tanstack/react-query'
import { FileVideo, Lock, MapPin } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button, Panel, TextField, useToast } from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import { length } from '@/lib/format'
import { CLIPS_KEY, TIMELINE_KEY } from '@/lib/recordings'
import { useCan } from '@/lib/session'
import { clockField, instantAt, parseClock } from '@/lib/zoned'
import type { Selection } from './Timeline'

const DAY_SECONDS = 86_400

/** Período escolhido pelos dois horários. Um fim menor do que o começo é da madrugada seguinte. */
export function selectionOf(day: string, from: string, to: string): Selection | null {
  const [a, b] = [parseClock(from), parseClock(to)]
  if (a === null || b === null || a === b) return null
  return { from: instantAt(day, a), to: instantAt(day, b < a ? b + DAY_SECONDS : b) }
}

/** Guarda um trecho: em um vídeo separado, ou protegido da limpeza automática. */
export function KeepPanel({
  cameraId,
  day,
  instant,
  onSelection,
  className,
}: {
  cameraId: string
  day: string
  instant: () => number | null
  onSelection: (selection: Selection | null) => void
  className?: string
}) {
  const can = useCan()
  const client = useQueryClient()
  const toast = useToast()
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [title, setTitle] = useState('')
  const selection = selectionOf(day, from, to)
  const key = selection ? `${selection.from}-${selection.to}` : ''
  useEffect(() => {
    onSelection(selection)
    // A chave resume o período.
  }, [key])

  const send = useMutation({
    mutationFn: ({ path, note }: { path: string; note: 'title' | 'note' }) => {
      if (!selection) throw new Error('Escolha o começo e o fim.')
      return api.post(path, {
        camera_id: cameraId,
        started_at: new Date(selection.from).toISOString(),
        ended_at: new Date(selection.to).toISOString(),
        [note]: title || null,
      })
    },
    onSuccess: (_, { note }) => {
      void client.invalidateQueries({ queryKey: TIMELINE_KEY })
      void client.invalidateQueries({ queryKey: CLIPS_KEY })
      toast(note === 'title' ? 'O vídeo está sendo preparado. Ele aparece em Neste dia e em Vídeos salvos.' : 'Trecho protegido da limpeza automática')
      setFrom('')
      setTo('')
      setTitle('')
    },
    onError: (error) => toast(errorMessage(error), 'critical'),
  })
  const mark = (set: (value: string) => void) => {
    const at = instant()
    if (at === null) toast('Escolha antes um horário na linha do tempo.', 'attention')
    else set(clockField(at))
  }
  const [mayExport, mayProtect] = [can('recordings.export'), can('recordings.protect')]
  if (!mayExport && !mayProtect) return null
  return (
    <Panel title="Guardar um trecho" description="Marque o começo e o fim enquanto assiste, ou digite os horários." className={className}>
      <div className="grid gap-4">
        <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,17rem),1fr))] gap-4">
          {[
            { label: 'Começo', value: from, set: setFrom },
            { label: 'Fim', value: to, set: setTo },
          ].map(({ label, value, set }) => (
            <div key={label} className="flex items-end gap-2">
              <TextField label={label} type="time" step={1} value={value} onChange={(event) => set(event.target.value)} className="flex-1" />
              <Button icon={MapPin} onClick={() => mark(set)} aria-label={`Marcar o instante atual como ${label.toLowerCase()}`}>
                Marcar
              </Button>
            </div>
          ))}
          <TextField label="Nome (opcional)" value={title} maxLength={160} onChange={(event) => setTitle(event.target.value)} />
        </div>
        <div className="flex flex-wrap items-center justify-end gap-x-2 gap-y-3">
          <p className="mr-auto min-w-40 text-sm text-soft" aria-live="polite">
            {selection ? `Trecho de ${length((selection.to - selection.from) / 1000)}` : 'Nenhum trecho marcado'}
          </p>
          {mayProtect && (
            <Button
              icon={Lock}
              disabled={!selection}
              busy={send.isPending && send.variables.note === 'note'}
              onClick={() => send.mutate({ path: '/recordings/locks', note: 'note' })}
            >
              Proteger
            </Button>
          )}
          {mayExport && (
            <Button
              icon={FileVideo}
              variant="primary"
              disabled={!selection}
              busy={send.isPending && send.variables.note === 'title'}
              onClick={() => send.mutate({ path: '/clips', note: 'title' })}
            >
              Salvar em MP4
            </Button>
          )}
        </div>
      </div>
    </Panel>
  )
}
