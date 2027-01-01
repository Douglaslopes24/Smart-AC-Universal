import type { RefObject } from 'react'
import { ImageArea, useVideoRatio } from '@/features/zones/ZoneLayer'
import { hazards, isHazard } from '@/lib/environment'
import type { BehaviorEvent, Camera, StreamKind } from '@/lib/types'

/** Acontecimentos do ambiente que têm um lugar na imagem agora. */
export const placedHazards = (events: BehaviorEvent[]) =>
  events.flatMap((event) => {
    const box = event.details.box ?? event.box
    return event.active && isHazard(event.rule) && box ? [{ id: event.id, title: event.title, look: hazards[event.rule], box }] : []
  })

/** Onde está o fogo, a fumaça ou a água, sobre o vídeo ao vivo. O texto do acontecimento diz o mesmo em palavras. */
export function HazardsOver({ camera, stream, video, found }: {
  camera: Camera
  stream: StreamKind
  video: RefObject<HTMLVideoElement | null>
  found: ReturnType<typeof placedHazards>
}) {
  const ratio = useVideoRatio(video, camera.streams[stream] ?? camera.streams.main)
  return (
    <ImageArea ratio={ratio}>
      <div aria-hidden data-hazards={found.length}>
        {found.map(({ id, title, look: { color, icon: Icon }, box: [x, y, w, h] }) => (
          <div
            key={id}
            className="absolute rounded-[5px] border-2 shadow-[0_0_0_2px_rgb(0_0_0/0.55),inset_0_0_0_2px_rgb(0_0_0/0.55)]"
            style={{ left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%`, borderColor: color }}
          >
            {/* O nome fica do lado de fora, e por dentro quando não há espaço em cima. */}
            <span
              className="absolute left-0 flex items-center gap-1 rounded-[5px] bg-[#0c0e12]/85 py-0.5 pr-1.5 pl-1 text-[11px] font-semibold whitespace-nowrap text-white sm:text-[13px]"
              style={y > 0.12 ? { bottom: 'calc(100% + 5px)' } : { top: 5, left: 5 }}
            >
              <Icon className="size-3.5 shrink-0" style={{ color }} />
              {title}
            </span>
          </div>
        ))}
      </div>
    </ImageArea>
  )
}
