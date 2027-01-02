import { useEffect, useState } from 'react'

/** Relógio que renova a tela no intervalo pedido, para textos como "há 3 min". */
export function useNow(intervalMs = 15_000): number {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), intervalMs)
    return () => clearInterval(timer)
  }, [intervalMs])
  return now
}
