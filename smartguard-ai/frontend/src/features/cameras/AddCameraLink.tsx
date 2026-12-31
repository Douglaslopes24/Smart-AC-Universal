import { Plus } from 'lucide-react'
import { Link } from 'react-router-dom'

export function AddCameraLink() {
  return (
    <Link
      to="/configuracoes/cameras/nova"
      className="inline-flex min-h-11 items-center justify-center gap-2 rounded-field bg-lens px-4 text-[0.95rem] font-semibold text-lens-ink hover:brightness-110"
    >
      <Plus aria-hidden className="size-4" />
      Adicionar câmera
    </Link>
  )
}
