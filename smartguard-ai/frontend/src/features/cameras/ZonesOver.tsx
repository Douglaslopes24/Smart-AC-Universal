import type { RefObject } from 'react'
import { ImageArea, useVideoRatio, ZoneLayer } from '@/features/zones/ZoneLayer'
import type { Camera, StreamKind, Zone } from '@/lib/types'

/** Zonas sobre o vídeo ao vivo. ``busy`` são as que têm algo acontecendo agora. */
export function ZonesOver({ camera, stream, video, zones, busy }: {
  camera: Camera
  stream: StreamKind
  video: RefObject<HTMLVideoElement | null>
  zones: Zone[]
  busy: Set<string>
}) {
  const ratio = useVideoRatio(video, camera.streams[stream] ?? camera.streams.main)
  return (
    <ImageArea ratio={ratio}>
      <ZoneLayer zones={zones.filter((zone) => zone.enabled)} ratio={ratio} strong={busy} />
    </ImageArea>
  )
}
