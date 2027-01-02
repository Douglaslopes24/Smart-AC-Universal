import type { LucideIcon } from 'lucide-react'
import { cx } from '@/lib/cx'
import { usePhoto } from '@/lib/use-photo'

interface StillPhotoProps {
  src: string | null
  /** Desenho do que foi visto. Ocupa o lugar enquanto a foto não chega, ou se ela não existe. */
  icon: LucideIcon
  /** Mostra a foto inteira, com faixas dos lados. Sem isto, ela preenche o espaço e perde as bordas. */
  whole?: boolean
  /** O ponto que não pode ficar de fora, de 0 a 1. Sem ele, vale o alto da foto: em uma pessoa, é o que ajuda a reconhecer. */
  focus?: [number, number]
  /** A foto pode estar a caminho: se ela ainda não existe, vale procurar de novo. */
  coming?: boolean
  className: string
}

export function StillPhoto({ src, icon: Icon, whole, focus = [0.5, 0.12], coming, className }: StillPhotoProps) {
  const photo = usePhoto(src, coming)
  return (
    <span className={cx('relative grid place-items-center overflow-hidden bg-black', className)}>
      {!photo.open && <Icon aria-hidden className="size-1/2 max-h-10 text-white/45" strokeWidth={1.25} />}
      {photo.url && !photo.missing && (
        <img
          {...photo.image}
          alt=""
          loading="lazy"
          style={whole ? undefined : { objectPosition: `${focus[0] * 100}% ${focus[1] * 100}%` }}
          className={cx('absolute inset-0 size-full', whole ? 'object-contain' : 'object-cover', !photo.open && 'opacity-0')}
        />
      )}
    </span>
  )
}
