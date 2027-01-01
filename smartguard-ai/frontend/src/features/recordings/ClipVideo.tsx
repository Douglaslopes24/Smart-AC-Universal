import { useState } from 'react'
import { Notice } from '@/components/ui'
import { length } from '@/lib/format'
import { clipFile, clipPosition } from '@/lib/recordings'
import type { Clip } from '@/lib/types'

/** A margem de costume antes de um acontecimento. */
const LEAD_SECONDS = 15

/**
 * Vídeo pronto de um clipe. Com ``at``, começa pouco antes desse instante: um vídeo que mostra vários acontecimentos
 * seguidos pode ter começado bem antes. Um navegador que não abre o formato mostra a foto do momento.
 */
export function ClipVideo({ clip, at }: { clip: Clip; at?: string }) {
  const [failed, setFailed] = useState(false)
  const start = at ? clipPosition(clip, at) - LEAD_SECONDS : 0
  return (
    <div className="grid gap-3">
      {failed ? (
        <>
          <img src={clipFile(clip.id, 'photo.jpg')} alt={`Foto do momento em ${clip.camera_name}`} className="w-full rounded-field" />
          <Notice tone="attention" title="Este navegador não abre o formato deste vídeo">
            Baixe o arquivo e abra em um programa de vídeo.
          </Notice>
        </>
      ) : (
        <video
          src={`${clipFile(clip.id, 'video.mp4')}${start > 1 ? `#t=${start.toFixed(1)}` : ''}`}
          poster={clipFile(clip.id, 'photo.jpg')}
          controls
          autoPlay
          muted
          playsInline
          onError={() => setFailed(true)}
          className="aspect-video w-full rounded-field bg-black"
        />
      )}
      {clip.missing_ms > 0 && (
        <p className="text-sm text-soft">Faltam {length(clip.missing_ms / 1000)} de imagem neste período. A câmera não estava gravando.</p>
      )}
    </div>
  )
}
