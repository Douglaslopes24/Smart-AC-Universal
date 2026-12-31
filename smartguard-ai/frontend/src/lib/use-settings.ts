import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './api'

/** Lê e grava uma seção de configurações do servidor. */
export function useSettings<T>(section: string) {
  const client = useQueryClient()
  const key = ['settings', section]
  const query = useQuery({ queryKey: key, queryFn: () => api.get<T>(`/system/settings/${section}`) })
  const save = useMutation({
    mutationFn: (value: T) => api.put<T>(`/system/settings/${section}`, value),
    onSuccess: (value) => client.setQueryData(key, value),
  })
  return { query, save }
}
