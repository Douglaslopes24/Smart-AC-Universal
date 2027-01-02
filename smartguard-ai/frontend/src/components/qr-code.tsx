import { useMemo } from 'react'
import { encode } from 'uqr'

/** Um endereço para abrir com a câmera do celular. Sempre preto no branco, mesmo no tema escuro: invertido, muitos não leem. */
export function QrCode({ value, label, className }: { value: string; label: string; className?: string }) {
  const { size, path } = useMemo(() => {
    // A margem branca faz parte do código: sem ela o leitor não o encontra.
    const { size, data } = encode(value, { ecc: 'M', border: 4 })
    const path = data.flatMap((row, y) => row.flatMap((dark, x) => (dark ? [`M${x} ${y}h1v1h-1z`] : []))).join('')
    return { size, path }
  }, [value])
  return (
    <svg role="img" aria-label={label} viewBox={`0 0 ${size} ${size}`} shapeRendering="crispEdges" className={className}>
      <path fill="#fff" d={`M0 0h${size}v${size}H0z`} />
      <path fill="#000" d={path} />
    </svg>
  )
}
