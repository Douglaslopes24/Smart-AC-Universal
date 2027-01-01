import type { LucideIcon } from 'lucide-react'
import { useState } from 'react'
import { cx } from '@/lib/cx'

interface StillPhotoProps {
  src: string | null
  /** Desenho do que foi visto. Ocupa o lugar enquanto a foto não chega, ou se ela não existe. */
  icon: LucideIcon
  /** Mostra a foto inteira, com faixas dos lados. Sem isto, ela preenche o espaço e perde as bordas. */
  whole?: boolean
  className: string
}

export function StillPhoto({ src, icon: Icon, whole, className }: StillPhotoProps) {
  const [ready, setReady] = useState<string>()
  const [missing, setMissing] = useState<string>()
  const shown = src !== null && ready === src
  return (
    <span className={cx('relative grid place-items-center overflow-hidden bg-black', className)}>
      {!shown && <Icon aria-hidden className="size-1/2 max-h-10 text-white/45" strokeWidth={1.25} />}
      {src && missing !== src && (
        <img
          src={src}
          alt=""
          loading="lazy"
          onLoad={() => setReady(src)}
          onError={() => setMissing(src)}
          className={cx(
            'absolute inset-0 size-full',
            // Em uma foto pequena, a parte de cima do corpo é a que ajuda a reconhecer.
            whole ? 'object-contain' : 'object-cover object-[50%_12%]',
            !shown && 'opacity-0',
          )}
        />
      )}
    </span>
  )
}
