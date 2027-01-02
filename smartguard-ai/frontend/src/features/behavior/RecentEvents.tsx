import { useState } from 'react'
import { Link } from 'react-router-dom'
import { LoadError, Loading, Panel } from '@/components/ui'
import type { useEvents } from '@/lib/behavior'
import type { BehaviorEvent } from '@/lib/types'
import { EventDialog } from './EventDialog'
import { EventRow } from './EventRow'

/** Os últimos acontecimentos de uma lista, com a janela de detalhes. */
export function EventRows({ items, camera }: { items: BehaviorEvent[]; camera?: boolean }) {
  const [open, setOpen] = useState<string | null>(null)
  return (
    <>
      <ul data-events className="-my-3 divide-y divide-line">
        {items.map((event) => (
          <EventRow key={event.id} event={event} camera={camera} onOpen={() => setOpen(event.id)} />
        ))}
      </ul>
      <EventDialog id={open} known={items.find((event) => event.id === open)} onClose={() => setOpen(null)} />
    </>
  )
}

/** O que aconteceu há pouco em uma câmera. */
export function CameraEvents({ cameraId, events }: { cameraId: string; events: ReturnType<typeof useEvents> }) {
  const { items } = events
  return (
    <Panel
      title="Acontecimentos"
      actions={
        items.length > 0 && (
          <Link to={`/analise/comportamento?camera=${cameraId}&periodo=7`} className="font-medium text-lens underline underline-offset-4">
            Ver todos
          </Link>
        )
      }
    >
      {items.length ? (
        <EventRows items={items.slice(0, 4)} camera={false} />
      ) : events.error ? (
        <LoadError error={events.error} retry={() => void events.refetch()} />
      ) : events.isPending ? (
        <Loading />
      ) : (
        <p className="text-[0.95rem] text-soft">Nada foi percebido nesta câmera.</p>
      )}
    </Panel>
  )
}
