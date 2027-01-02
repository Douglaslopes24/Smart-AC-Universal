import { useEffect, useState } from 'react'

const TRIES = 20
const AGAIN_MS = 2000

/** A foto de um acontecimento fica pronta alguns segundos depois dele. Passado isto, se ela não veio, não existe. */
export const photoComing = (at: string) => Date.now() - Date.parse(at) < 90_000

/**
 * Abre uma foto que pode ainda não existir: quem vê um acontecimento na hora chega antes dela.
 * Com ``coming``, procura de novo a cada dois segundos, até ela aparecer.
 */
export function usePhoto(src: string | null, coming = false) {
  const [tries, setTries] = useState({ src, count: 0 })
  const count = tries.src === src ? tries.count : 0
  // O navegador não pede de novo um endereço que acabou de falhar.
  const url = src && count ? `${src}${src.includes('?') ? '&' : '?'}de-novo=${count}` : src
  const [seen, setSeen] = useState<{ url: string | null; open: boolean }>()
  const state: 'opening' | 'open' | 'missing' = seen?.url !== url ? 'opening' : seen.open ? 'open' : 'missing'
  const again = state === 'missing' && coming && count < TRIES
  useEffect(() => {
    if (!again) return
    const clock = setTimeout(() => setTries({ src, count: count + 1 }), AGAIN_MS)
    return () => clearTimeout(clock)
  }, [again, src, count])
  return {
    url,
    open: state === 'open',
    /** Não existe, e não adianta esperar. */
    missing: state === 'missing' && !again,
    image: { src: url ?? undefined, onLoad: () => setSeen({ url, open: true }), onError: () => setSeen({ url, open: false }) },
  }
}
