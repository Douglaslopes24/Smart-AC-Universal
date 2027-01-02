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
 * Mostra a resposta de quem acabou de salvar e confere em seguida. O serviço pode reagir tão depressa que o aviso
 * dele chega antes desta resposta, e ela traria de volta a situação anterior.
 */
export function settle<T>(client: QueryClient, key: QueryKey, value: T): void {
  client.setQueryData<T>(key, value)
  void client.invalidateQueries({ queryKey: key })
}

/**
 * Refaz as buscas que já estavam a caminho quando um aviso chegou: elas trariam o estado de antes dele.
 * Só para avisos raros. Com muitos por segundo, nenhuma busca chegaria ao fim.
 */
export const overtake = (client: QueryClient, key: QueryKey) =>
  client.invalidateQueries({ queryKey: key, predicate: (query) => query.state.fetchStatus === 'fetching' })
