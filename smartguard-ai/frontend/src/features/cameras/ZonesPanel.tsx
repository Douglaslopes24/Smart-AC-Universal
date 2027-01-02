import { MapPinPlus, Pencil } from 'lucide-react'
import { Link } from 'react-router-dom'
import { LoadError, Panel } from '@/components/ui'
import { KindIcon } from '@/features/zones/KindIcon'
import { useCan } from '@/lib/session'
import type { Zone } from '@/lib/types'
import { scheduleText, zoneKinds } from '@/lib/zones'

/** As zonas desta câmera, em palavras. É a legenda do que aparece sobre o vídeo. */
export function ZonesPanel({ cameraId, zones, error, retry }: { cameraId: string; zones: Zone[] | undefined; error: Error | null; retry: () => void }) {
  const can = useCan()
  const edit = can('zones.manage')
  if (error && !zones) return <LoadError error={error} retry={retry} />
  if (!zones || (!zones.length && !edit)) return null
  const Icon = zones.length ? Pencil : MapPinPlus
  return (
    <Panel
      title="Zonas"
      actions={
        edit && (
          <Link
            to={`/cameras/${cameraId}/zonas`}
            className="inline-flex min-h-9 items-center gap-2 rounded-field border border-line bg-raised px-3 text-sm font-semibold hover:border-faint"
          >
            <Icon aria-hidden className="size-4" />
            {zones.length ? 'Editar' : 'Desenhar'}
          </Link>
        )
      }
    >
      {zones.length ? (
        <ul className="-my-1 grid max-h-[26rem] gap-x-6 overflow-y-auto sm:grid-cols-2">
          {zones.map(({ id, name, kind, enabled, schedules }) => (
            <li key={id} className="flex items-center gap-3 py-2">
              {/* Em um vídeo pequeno só o desenho cabe sobre a imagem. Aqui ele ganha nome. */}
              <KindIcon kind={kind} />
              <div className="min-w-0">
                <p className="leading-snug font-semibold">{name}</p>
                <p className="text-sm text-soft">
                  {zoneKinds[kind].label}
                  {!enabled ? ', desativada' : schedules.length > 0 && `, ${scheduleText(schedules)}`}
                </p>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-[0.95rem] text-soft">Nenhuma. Com zonas, o sistema sabe onde ninguém deve entrar e o que observar em cada lugar.</p>
      )}
    </Panel>
  )
}
