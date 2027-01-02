import { LoaderCircle } from 'lucide-react'
import type { ReactNode } from 'react'
import { cx } from '@/lib/cx'
import type { StreamTest } from '@/lib/types'
import { describeStream } from '../../cameras/camera-status'

export interface ChannelChoice {
  number: number
  name: string
  selected: boolean
  test?: StreamTest | 'testing'
}

/** Canais de um equipamento, com foto para a pessoa reconhecer cada um. */
export function ChannelList({ channels, onChange, detail }: {
  channels: ChannelChoice[]
  onChange: (channels: ChannelChoice[]) => void
  detail?: (channel: ChannelChoice) => ReactNode
}) {
  const update = (number: number, change: Partial<ChannelChoice>) =>
    onChange(channels.map((channel) => (channel.number === number ? { ...channel, ...change } : channel)))
  return (
    <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {channels.map((channel) => {
        const { number, name, selected, test } = channel
        const failed = test && test !== 'testing' && !test.ok
        return (
          <li key={number} className={cx('overflow-hidden rounded-card border bg-deep', selected ? 'border-lens' : 'border-line')}>
            <div className="relative grid aspect-video place-items-center bg-black text-sm text-white/80">
              {test === 'testing' && <LoaderCircle aria-label="Testando" className="size-6 animate-spin" />}
              {test && test !== 'testing' && test.image && <img src={test.image} alt={`Imagem do canal ${number}`} className="absolute inset-0 size-full object-contain" />}
              {failed && <p className="px-4 text-center text-balance">{test.message}</p>}
            </div>
            <div className="grid gap-2 p-3">
              <label className="flex min-h-9 cursor-pointer items-center gap-2.5 text-sm font-medium">
                <input type="checkbox" className="size-5 accent-lens" checked={selected} onChange={(event) => update(number, { selected: event.target.checked })} />
                Canal {number}
              </label>
              <input
                aria-label={`Nome do canal ${number}`}
                value={name}
                maxLength={120}
                disabled={!selected}
                onChange={(event) => update(number, { name: event.target.value })}
                className="min-h-10 w-full rounded-field border border-line bg-panel px-3 text-base disabled:opacity-50"
              />
              <p className="text-xs text-soft">
                {test && test !== 'testing' && test.info ? describeStream(test.info) : detail?.(channel)}
              </p>
            </div>
          </li>
        )
      })}
    </ul>
  )
}
