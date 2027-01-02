import { cx } from '@/lib/cx'

/** Marca: uma lente. A luz da lente acende quando o servidor está respondendo. */
export function Lens({ className, on = true }: { className?: string; on?: boolean }) {
  return (
    <svg viewBox="0 0 64 64" aria-hidden className={cx('shrink-0', className)}>
      <circle cx="32" cy="32" r="28" className="fill-lens-wash stroke-line" strokeWidth="3" />
      <circle cx="32" cy="32" r="14.5" className={cx('transition-colors', on ? 'fill-lens' : 'fill-faint')} />
      <circle cx="25.5" cy="25" r="4.4" fill="#fff" />
    </svg>
  )
}

export function Wordmark({ on }: { on?: boolean }) {
  return (
    <span className="flex items-center gap-2.5">
      <Lens className="size-8" on={on} />
      <span className="text-[1.05rem] font-bold tracking-tight [font-stretch:112%]">SmartGuard AI</span>
    </span>
  )
}
