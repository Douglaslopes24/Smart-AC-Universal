import { PencilLine } from 'lucide-react'
import { useState } from 'react'
import { Button, Panel, TextAreaField, toneText, useToast } from '@/components/ui'
import { errorMessage } from '@/lib/api'
import { cx } from '@/lib/cx'
import { dateTime } from '@/lib/format'
import { reviews, useReview } from '@/lib/incidents'
import { useCan } from '@/lib/session'
import type { Incident, Review } from '@/lib/types'
import { ReviewLabel } from './incident-look'

const ANSWERS: Review[] = ['confirmed', 'harmless', 'mistaken']

/** O que uma pessoa concluiu depois de olhar. Um toque já guarda. */
export function ReviewPanel({ incident }: { incident: Incident }) {
  const can = useCan()
  const toast = useToast()
  const save = useReview(incident.id)
  const { review } = incident
  const [changing, setChanging] = useState(false)
  const [note, setNote] = useState('')
  const answer = (value: Review) =>
    save.mutate(
      { review: value, note: note.trim() || null },
      {
        onSuccess: () => {
          setChanging(false)
          toast(value === 'pending' ? 'O incidente voltou para a lista de conferir' : `Marcado como ${reviews[value].label.toLowerCase()}`)
        },
        onError: (error) => toast(errorMessage(error), 'critical'),
      },
    )
  if (!can('incidents.review') && review === 'pending')
    return (
      <Panel title="Conferência">
        <p className="text-soft">Ninguém conferiu este incidente ainda.</p>
      </Panel>
    )
  if (review !== 'pending' && !changing)
    return (
      <Panel
        title="Conferência"
        actions={
          can('incidents.review') && (
            <Button
              small
              icon={PencilLine}
              onClick={() => {
                setNote(incident.note ?? '')
                setChanging(true)
              }}
            >
              Mudar
            </Button>
          )
        }
      >
        <p>
          <ReviewLabel review={review} className="text-base" />
        </p>
        <p className="mt-1 text-sm text-soft">{reviews[review].hint}</p>
        {incident.note && <p className="mt-3 whitespace-pre-line [overflow-wrap:anywhere]">{incident.note}</p>}
        {incident.reviewed_at && (
          <p className="mt-3 text-sm text-soft">
            {incident.reviewer ?? 'Usuário excluído'}, {dateTime(incident.reviewed_at)}
          </p>
        )}
      </Panel>
    )
  return (
    <Panel title="O que foi isso?" description="Olhe o vídeo e responda. Quem usa o sistema com você vê a resposta.">
      <div className="grid gap-4">
        <div className="grid gap-2 sm:grid-cols-3">
          {ANSWERS.map((value) => {
            const { action, hint, icon: Icon, tone } = reviews[value]
            return (
              <button
                key={value}
                type="button"
                disabled={save.isPending}
                aria-pressed={review === value}
                onClick={() => answer(value)}
                className={cx(
                  'flex items-start gap-3 rounded-field border p-3 text-left disabled:opacity-60',
                  review === value ? 'border-lens bg-lens-wash' : 'border-line bg-raised hover:border-faint',
                )}
              >
                <Icon aria-hidden className={cx('mt-0.5 size-5 shrink-0', toneText[tone])} />
                <span>
                  <span className="block leading-snug font-semibold">{action}</span>
                  <span className="mt-0.5 block text-sm text-soft">{hint}</span>
                </span>
              </button>
            )
          })}
        </div>
        <TextAreaField
          label="Observação (opcional)"
          hint="Ela é guardada junto com a resposta."
          value={note}
          maxLength={1000}
          onChange={(event) => setNote(event.target.value)}
        />
        {changing && (
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="ghost" onClick={() => setChanging(false)}>
              Cancelar
            </Button>
            <Button busy={save.isPending} onClick={() => answer('pending')}>
              Conferir depois
            </Button>
          </div>
        )}
      </div>
    </Panel>
  )
}
