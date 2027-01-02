import { ArrowLeft, Link2, Radar, Tags, type LucideIcon } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { cx } from '@/lib/cx'
import { AddressForm } from './AddressForm'
import { BrandForm, type BrandPrefill } from './BrandForm'
import { NetworkSearch } from './NetworkSearch'

type Way = 'network' | 'brand' | 'address'
const ways: { value: Way; label: string; hint: string; icon: LucideIcon }[] = [
  { value: 'network', label: 'Procurar na rede', hint: 'O sistema encontra os equipamentos sozinho.', icon: Radar },
  { value: 'brand', label: 'Pela marca', hint: 'Câmera IP, DVR ou NVR com IP, usuário e senha.', icon: Tags },
  { value: 'address', label: 'Pelo endereço RTSP', hint: 'Para quem já tem o endereço do vídeo.', icon: Link2 },
]

export function AddCameraPage() {
  const [way, setWay] = useState<Way>('network')
  const [prefill, setPrefill] = useState<BrandPrefill>({})
  return (
    <>
      <header className="mb-4 flex items-center gap-2">
        <Link
          to="/configuracoes/cameras"
          aria-label="Voltar para as câmeras"
          className="-ml-2 inline-grid size-11 place-items-center rounded-field text-soft hover:bg-raised hover:text-ink"
        >
          <ArrowLeft aria-hidden className="size-5" />
        </Link>
        <h2 className="text-xl font-semibold">Adicionar câmera</h2>
      </header>
      <div role="group" aria-label="Como adicionar" className="mb-4 grid gap-2 sm:grid-cols-3">
        {ways.map(({ value, label, hint, icon: Icon }) => (
          <button
            key={value}
            type="button"
            aria-pressed={way === value}
            onClick={() => {
              setPrefill({})
              setWay(value)
            }}
            className={cx(
              'flex items-start gap-3 rounded-card border p-3.5 text-left transition-colors',
              way === value ? 'border-lens bg-lens-wash' : 'border-line bg-panel hover:border-faint',
            )}
          >
            <Icon aria-hidden className={cx('mt-0.5 size-5 shrink-0', way === value ? 'text-lens' : 'text-soft')} />
            <span>
              <span className="block font-semibold">{label}</span>
              <span className="block text-sm text-soft">{hint}</span>
            </span>
          </button>
        ))}
      </div>
      {way === 'network' && (
        <NetworkSearch
          onBrand={(value) => {
            setPrefill(value)
            setWay('brand')
          }}
        />
      )}
      {way === 'brand' && <BrandForm key={prefill.host} prefill={prefill} />}
      {way === 'address' && <AddressForm />}
    </>
  )
}
