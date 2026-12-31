import { useEffect, useState, type RefObject } from 'react'

/** Verdadeiro enquanto o elemento está na tela e a página está sendo vista. Economiza rede e processador. */
export function useOnScreen(ref: RefObject<HTMLElement | null>): boolean {
  const [near, setNear] = useState(false)
  const [open, setOpen] = useState(() => document.visibilityState === 'visible')

  useEffect(() => {
    const node = ref.current
    if (!node || !('IntersectionObserver' in window)) {
      setNear(true)
      return
    }
    const observer = new IntersectionObserver(([entry]) => setNear(Boolean(entry?.isIntersecting)), { rootMargin: '150px' })
    observer.observe(node)
    return () => observer.disconnect()
  }, [ref])

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    const update = () => {
      clearTimeout(timer)
      if (document.visibilityState === 'visible') setOpen(true)
      // Trocar de aba por um instante não derruba o vídeo.
      else timer = setTimeout(() => setOpen(false), 10_000)
    }
    document.addEventListener('visibilitychange', update)
    return () => {
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', update)
    }
  }, [])

  return near && open
}
