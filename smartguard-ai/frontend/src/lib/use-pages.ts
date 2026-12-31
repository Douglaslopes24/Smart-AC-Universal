import { useInfiniteQuery } from '@tanstack/react-query'
import { api } from './api'
import type { Page } from './types'

/** Lista longa lida em partes, com o botão "Carregar mais". */
export function usePages<T>(key: unknown[], path: string, params: Record<string, string | number | undefined> = {}) {
  const query = useInfiniteQuery({
    queryKey: [...key, params],
    queryFn: ({ pageParam, signal }) => api.get<Page<T>>(path, { ...params, cursor: pageParam }, signal),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next ?? undefined,
  })
  return { ...query, items: query.data?.pages.flatMap((page) => page.items) ?? [] }
}
