import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { every, overtake, patch } from '@/lib/refresh'

afterEach(() => vi.useRealTimers())

describe('busca periódica junto com avisos ao vivo', () => {
  it('acontece no prazo mesmo com avisos a cada segundo', async () => {
    vi.useFakeTimers()
    const client = new QueryClient()
    let searches = 0
    function Show() {
      const { data } = useQuery({
        queryKey: ['x'],
        queryFn: () => Promise.resolve({ searches: ++searches, live: 0 }),
        refetchInterval: every(20_000),
      })
      return <p>{data ? `busca ${data.searches}, aviso ${data.live}` : 'nada'}</p>
    }
    render(
      <QueryClientProvider client={client}>
        <Show />
      </QueryClientProvider>,
    )
    await act(() => vi.advanceTimersByTimeAsync(10))
    for (let second = 1; second <= 19; second++) {
      act(() => patch<{ searches: number; live: number }>(client, ['x'], (old) => ({ ...old, live: second })))
      await act(() => vi.advanceTimersByTimeAsync(1000))
    }
    expect(screen.getByText('busca 1, aviso 19')).toBeTruthy()
    await act(() => vi.advanceTimersByTimeAsync(1500))
    expect(screen.getByText('busca 2, aviso 0')).toBeTruthy()
    for (let second = 1; second <= 60; second++) {
      act(() => patch<{ searches: number; live: number }>(client, ['x'], (old) => ({ ...old, live: second })))
      await act(() => vi.advanceTimersByTimeAsync(1000))
    }
    expect(searches).toBe(5)
    client.clear()
  })
  it('depois de uma falha, espera o prazo inteiro em vez de insistir', () => {
    const now = Date.now()
    expect(every(20_000)({ state: { dataUpdatedAt: now - 60_000, errorUpdatedAt: now - 5000 } })).toBeGreaterThan(14_000)
    expect(every(20_000)({ state: { dataUpdatedAt: now - 60_000, errorUpdatedAt: 0 } })).toBe(1000)
  })
  it('uma busca que já estava a caminho não desfaz o que um aviso trouxe', async () => {
    vi.useFakeTimers()
    const client = new QueryClient()
    let now = 'em andamento'
    const search = () => {
      const seen = now
      return new Promise<string>((done) => setTimeout(() => done(seen), 100))
    }
    const Show = () => <p>{useQuery({ queryKey: ['z'], queryFn: search }).data ?? 'nada'}</p>
    render(
      <QueryClientProvider client={client}>
        <Show />
      </QueryClientProvider>,
    )
    await act(() => vi.advanceTimersByTimeAsync(50))
    act(() => {
      now = 'terminou'
      client.setQueryData(['z'], now)
      void overtake(client, ['z'])
    })
    await act(() => vi.advanceTimersByTimeAsync(200))
    expect(screen.getByText('terminou')).toBeTruthy()
    // Sem nada a caminho, um aviso não causa outra busca.
    const fetched = client.getQueryState(['z'])!.dataUpdateCount
    await act(() => overtake(client, ['z']))
    await act(() => vi.advanceTimersByTimeAsync(200))
    expect(client.getQueryState(['z'])!.dataUpdateCount).toBe(fetched)
    client.clear()
  })
  it('um aviso antes da primeira busca não inventa dados', () => {
    const client = new QueryClient()
    patch<number[]>(client, ['y'], (old) => [...old, 1])
    expect(client.getQueryData(['y'])).toBeUndefined()
  })
})
