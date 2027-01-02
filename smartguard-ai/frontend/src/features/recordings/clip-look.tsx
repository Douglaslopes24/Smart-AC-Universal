import { Bookmark, FileVideo, LoaderCircle, OctagonAlert, TriangleAlert, type LucideIcon } from 'lucide-react'
import { Status } from '@/components/ui'
import type { ClipKind, ClipStatus } from '@/lib/types'

export const clipKinds: Record<ClipKind, { label: string; icon: LucideIcon }> = {
  event: { label: 'Evento', icon: TriangleAlert },
  moment: { label: 'Momento salvo', icon: Bookmark },
  export: { label: 'Trecho salvo', icon: FileVideo },
}

/** Situação enquanto o vídeo não está pronto. */
export function ClipProgress({ status, error }: { status: ClipStatus; error?: string | null }) {
  if (status === 'ready') return null
  if (status === 'failed')
    return (
      <Status tone="critical" icon={OctagonAlert} className="whitespace-normal">
        {error ?? 'O vídeo não ficou pronto'}
      </Status>
    )
  return (
    <span role="status" className="inline-flex items-center gap-1.5 text-sm text-soft">
      <LoaderCircle aria-hidden className="size-4 animate-spin" />
      {status === 'waiting' ? 'Na fila' : 'Preparando'}
    </span>
  )
}
