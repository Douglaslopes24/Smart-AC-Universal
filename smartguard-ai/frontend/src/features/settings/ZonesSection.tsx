import { Cctv, ImageOff } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Empty, LoadError, Loading } from '@/components/ui'
import { groupCameras, useCameras, useEnvironments } from '@/lib/cameras'
import type { Camera, Zone } from '@/lib/types'
import { useZones } from '@/lib/zones'
import { SimulationBadge } from '../cameras/camera-status'
import { ImageArea, ZoneLayer } from '../zones/ZoneLayer'

const counted = (zones: Zone[]) => {
  if (!zones.length) return 'Nenhuma zona'
  const off = zones.filter((zone) => !zone.enabled).length
  return `${zones.length === 1 ? '1 zona' : `${zones.length} zonas`}${off ? `, ${off === 1 ? '1 desativada' : `${off} desativadas`}` : ''}`
}

/** A imagem da câmera com as zonas dela em cima. Tocar abre o editor. */
function Card({ camera, zones }: { camera: Camera; zones: Zone[] }) {
  const { main } = camera.streams
  const [ratio, setRatio] = useState(main ? main.width / main.height : 16 / 9)
  const [photo, setPhoto] = useState<'opening' | 'open' | 'missing'>('opening')
  return (
    <Link
      to={`/cameras/${camera.id}/zonas`}
      className="block min-w-0 overflow-hidden rounded-card border border-line bg-panel hover:border-faint"
    >
      <div className="relative aspect-video bg-black">
        {photo !== 'open' && (
          <span className="absolute inset-0 grid place-content-center justify-items-center gap-1 text-sm text-white/80">
            {photo === 'missing' && <ImageOff aria-hidden className="size-6" />}
            {photo === 'missing' ? 'Sem imagem agora' : 'Abrindo a imagem'}
          </span>
        )}
        {photo !== 'missing' && (
          <img
            src={`/api/v1/cameras/${camera.id}/snapshot.jpg?stream=sub`}
            alt=""
            loading="lazy"
            onLoad={({ currentTarget: { naturalWidth, naturalHeight } }) => {
              if (naturalWidth) setRatio(naturalWidth / naturalHeight)
              setPhoto('open')
            }}
            onError={() => setPhoto('missing')}
            className="size-full object-contain"
          />
        )}
        {photo !== 'opening' && (
          <ImageArea ratio={ratio}>
            <ZoneLayer zones={zones} ratio={ratio} names={false} />
          </ImageArea>
        )}
        {camera.is_simulation && <SimulationBadge className="absolute top-2 right-2" />}
      </div>
      <div className="p-3">
        <h3 className="truncate font-semibold">{camera.name}</h3>
        <p className="text-sm text-soft">{counted(zones)}</p>
      </div>
    </Link>
  )
}

/** Porta de entrada do editor de zonas, com o que cada câmera já tem. */
export function ZonesSection() {
  const cameras = useCameras()
  const environments = useEnvironments()
  const zones = useZones()
  const error = cameras.error ?? zones.error
  if (error && !(cameras.data && zones.data))
    return (
      <LoadError
        error={error}
        retry={() => {
          void cameras.refetch()
          void zones.refetch()
        }}
      />
    )
  if (!cameras.data || !zones.data) return <Loading />
  if (!cameras.data.length)
    return (
      <div className="rounded-card border border-line bg-panel">
        <Empty icon={Cctv} title="Nenhuma câmera cadastrada">
          As zonas são desenhadas sobre a imagem de uma câmera. Cadastre a primeira para começar.
        </Empty>
      </div>
    )
  const groups = groupCameras(cameras.data, environments.data ?? [])
  return (
    <div className="grid gap-6">
      <p className="max-w-prose text-soft">
        Uma zona diz ao sistema o que importa em cada parte da imagem. Escolha uma câmera para desenhar ou mudar as dela.
      </p>
      {groups.map((group) => (
        <section key={group.environment?.id ?? 'sem'}>
          {/* Com um grupo só, sem nome, o título não acrescenta nada à tela. */}
          <h2 className={groups.length > 1 || group.environment ? 'mb-3 text-lg font-semibold' : 'sr-only'}>
            {group.environment?.name ?? (groups.length > 1 ? 'Sem ambiente' : 'Câmeras')}
          </h2>
          <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,15rem),1fr))] gap-4">
            {group.cameras.map((camera) => (
              <Card key={camera.id} camera={camera} zones={zones.data.filter((zone) => zone.camera_id === camera.id)} />
            ))}
          </div>
        </section>
      ))}
    </div>
  )
}
