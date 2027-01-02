import { useSyncExternalStore } from 'react'

export type Theme = 'dark' | 'light'
const KEY = 'smartguard-tema'
const listeners = new Set<() => void>()

/** O tema escuro é o padrão. A escolha fica guardada só neste aparelho. */
function read(): Theme {
  try {
    return localStorage.getItem(KEY) === 'light' ? 'light' : 'dark'
  } catch {
    return 'dark'
  }
}

let current = read()

export function applyTheme(theme: Theme = current): void {
  current = theme
  document.documentElement.dataset.theme = theme
  document.querySelector('meta[name=theme-color]')?.setAttribute('content', theme === 'dark' ? '#111316' : '#f4f5f7')
  try {
    localStorage.setItem(KEY, theme)
  } catch {
    // Navegação privada: vale só até fechar.
  }
  listeners.forEach((listener) => listener())
}

export function useTheme(): Theme {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    () => current,
  )
}
