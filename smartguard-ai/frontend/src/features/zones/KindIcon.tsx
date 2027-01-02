import type { ZoneKind } from '@/lib/types'
import { zoneKinds } from '@/lib/zones'

/** Desenho do tipo de zona, na mesma cor em que ela aparece sobre a imagem. */
export function KindIcon({ kind, className = 'size-5' }: { kind: ZoneKind; className?: string }) {
  const { icon: Icon, color } = zoneKinds[kind]
  return (
    // O fundo escuro é o mesmo da imagem: a cor da zona só tem contraste garantido sobre ele.
    <span className="grid size-9 shrink-0 place-items-center rounded-field bg-[#12141a]">
      <Icon aria-hidden className={className} style={{ color }} />
    </span>
  )
}
