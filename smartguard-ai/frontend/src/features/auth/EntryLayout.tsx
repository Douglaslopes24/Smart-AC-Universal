import type { ReactNode } from 'react'
import { Lens } from '@/components/brand'

/** Moldura das telas de fora: primeiro acesso, entrada e troca de senha. */
export function EntryLayout({ title, description, children }: { title: string; description?: ReactNode; children: ReactNode }) {
  return (
    <main className="grid min-h-dvh place-items-center bg-deep px-4 py-8">
      <div className="w-full max-w-md">
        <Lens className="mb-6 size-14" />
        <h1 className="text-3xl font-bold tracking-tight [font-stretch:108%]">{title}</h1>
        {description && <div className="mt-2 text-soft">{description}</div>}
        <div className="mt-7">{children}</div>
      </div>
    </main>
  )
}
