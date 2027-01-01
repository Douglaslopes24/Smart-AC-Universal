import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Panel, Status } from '@/components/ui'
import { groupOf, kindName, kindOf, speedText, useDetection } from '@/lib/detection'
import { HAZARDS, hazards } from '@/lib/environment'
import { length, number } from '@/lib/format'
import { useLive, useRealtime } from '@/lib/realtime'
import { useCan } from '@/lib/session'
import type { HazardSearch, SeenTrack, TrackFrame } from '@/lib/types'
import { AnalysisLabel } from './analysis-look'

/** Parada por menos tempo do que isso é só um passo entre duas passadas. */
const STILL_SECONDS = 5
const SILENCE_MS = 5000

/** Quem está em cena, com as informações renovadas uma vez por segundo. */
function useScene(cameraId: string): { at: number; tracks: SeenTrack[] } | null {
  const { watch } = useRealtime()
  const latest = useRef<{ frame: TrackFrame; arrived: number } | null>(null)
  const [scene, setScene] = useState<{ at: number; tracks: SeenTrack[] } | null>(null)
  useEffect(() => watch(cameraId), [cameraId, watch])
  useLive<TrackFrame>('track.frame', (frame) => {
    if (frame.camera === cameraId) latest.current = { frame, arrived: Date.now() }
  })
  useEffect(() => {
    latest.current = null
    setScene(null)
    const timer = setInterval(() => {
      const last = latest.current
      const fresh = last && last.frame.tracks.length > 0 && Date.now() - last.arrived < SILENCE_MS
      setScene(fresh ? { at: last.frame.at, tracks: last.frame.tracks } : null)
    }, 1000)
    return () => clearInterval(timer)
  }, [cameraId])
  return scene
}

function doing({ kind, still, speed }: SeenTrack): string {
  if (still >= STILL_SECONDS) return `${kindOf(kind).she ? 'Parada' : 'Parado'} há ${length(still)}`
  return speed >= 0.3 ? `Em movimento, cerca de ${speedText(speed)}` : 'Quase sem sair do lugar'
}

/** "fogo, fumaça e água no chão" */
function lookedFor({ peaks }: HazardSearch): string {
  const names = HAZARDS.filter((key) => peaks[key] !== undefined).map((key) => hazards[key].label.toLowerCase())
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} e ${names.at(-1)}` : (names[0] ?? 'fogo, fumaça ou água')
}

/** Se a câmera também é vigiada contra os perigos do ambiente. Quem confia nisso precisa saber quando ela não está. */
function Around({ search }: { search: HazardSearch }) {
  return (
    <div className="mt-3 border-t border-line pt-3 text-sm">
      {search.state === 'active' ? (
        <p className="text-soft">Também procura {lookedFor(search)}.</p>
      ) : search.state === 'error' ? (
        <>
          <Status tone="critical">Sem procurar fogo e fumaça</Status>
          {search.detail && <p className="mt-0.5 text-soft">{search.detail}</p>}
        </>
      ) : (
        <p className="text-soft">Começando a procurar {lookedFor(search)}.</p>
      )}
    </div>
  )
}

/** O mesmo que as caixas sobre o vídeo mostram, em palavras, e o desempenho da análise desta câmera. */
export function NowPanel({ cameraId }: { cameraId: string }) {
  const can = useCan()
  const status = useDetection().of(cameraId)
  const scene = useScene(cameraId)
  if (!status) return null
  const working = status.state === 'active' || status.state === 'late'
  return (
    <Panel title="Agora na imagem" actions={<AnalysisLabel status={status} />}>
      {status.detail && <p className="mb-3 text-sm text-soft">{status.detail}</p>}
      {scene && working ? (
        <>
          <ul data-scene className="-my-1 max-h-80 divide-y divide-line overflow-y-auto">
            {scene.tracks
              .toSorted((a, b) => a.since - b.since)
              .map((track) => {
                const { icon: Icon } = groupOf(kindOf(track.kind).group)
                return (
                  <li key={track.id} className="flex items-start gap-3 py-2.5">
                    <Icon aria-hidden className="mt-0.5 size-5 shrink-0 text-soft" />
                    <div className="min-w-0">
                      <p>
                        <span className="font-semibold">
                          {kindName(track.kind)} {track.n}
                        </span>{' '}
                        <span className="text-sm text-soft">à vista há {length((scene.at - track.since) / 1000)}</span>
                      </p>
                      <p className="text-sm text-soft">{doing(track)}</p>
                    </div>
                  </li>
                )
              })}
          </ul>
          <p className="mt-3 text-sm text-soft">O número é temporário: quem sai e volta recebe outro. Velocidades são aproximadas.</p>
        </>
      ) : (
        working && <p className="text-[0.95rem] text-soft">Ninguém e nada em cena.</p>
      )}
      {status.state === 'off' && (
        <p className="text-[0.95rem] text-soft">
          Nesta câmera, pessoas e veículos não são reconhecidos.{' '}
          {can('cameras.manage') && (
            <Link to={`/configuracoes/cameras/${cameraId}`} className="font-medium text-lens underline underline-offset-4">
              Ver os ajustes
            </Link>
          )}
        </p>
      )}
      {status.around && <Around search={status.around} />}
      {working && status.ms !== null && (
        <p className="mt-3 border-t border-line pt-3 text-sm text-soft">
          {number(status.fps ?? 0, 1)} imagens por segundo, {number(status.analysed ?? 0, 1)} analisadas pela IA em {number(status.ms)} ms cada.
        </p>
      )}
    </Panel>
  )
}
