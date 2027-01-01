/**
 * Dados que chegam por dois caminhos: a busca periódica e os avisos ao vivo.
 *
 * A biblioteca recomeça a contagem da busca sempre que os dados mudam. Com avisos várias vezes por minuto, a busca
 * nunca aconteceria, e o que só ela traz ficaria velho na tela. Aqui a contagem parte da última busca.
 */

import type { QueryClient, QueryKey } from '@tanstack/react-query'

/** Para `refetchInterval`: busca de novo `ms` depois da última busca, com ou sem avisos no meio. */
export const every =
  (ms: number) =>
  ({ state }: { state: { dataUpdatedAt: number; errorUpdatedAt: number } }) =>
    Math.max(1000, ms - (Date.now() - Math.max(state.dataUpdatedAt, state.errorUpdatedAt)))

/** Aplica um aviso ao que já foi buscado, sem contar como uma busca. Antes da primeira busca, não faz nada. */
export function patch<T>(client: QueryClient, key: QueryKey, change: (old: T) => T): void {
  client.setQueryData<T>(key, (old) => old && change(old), { updatedAt: client.getQueryState(key)?.dataUpdatedAt })
}

/**
 * Refaz as buscas que já estavam a caminho quando um aviso chegou: elas trariam o estado de antes dele.
 * Só para avisos raros. Com muitos por segundo, nenhuma busca chegaria ao fim.
 */
export const overtake = (client: QueryClient, key: QueryKey) =>
  client.invalidateQueries({ queryKey: key, predicate: (query) => query.state.fetchStatus === 'fetching' })
