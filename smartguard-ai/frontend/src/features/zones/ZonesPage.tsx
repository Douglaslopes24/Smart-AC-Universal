import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Check, MapPinPlus, Plus, RefreshCw, Shapes, Trash2, Undo2, X } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useBlocker, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Button, Empty, LoadError, Loading, Notice, Panel, Switch, useConfirm, useToast } from '@/components/ui'
import { api, errorMessage } from '@/lib/api'
import { useCameras } from '@/lib/cameras'
import { cx } from '@/lib/cx'
import { useDetection } from '@/lib/detection'
import { useCan } from '@/lib/session'
import type { Camera, Point, Zone, ZoneDraft, ZoneKind } from '@/lib/types'
import { useFormErrors } from '@/lib/use-form'
import { fewestPoints, isLine, MOST_ZONES, newZone, readyShape, scheduleText, shapeProblem, useZones, ZONE_KINDS, zoneKinds, ZONES_KEY } from '@/lib/zones'
import { SimulationBadge } from '../cameras/camera-status'
import { KindIcon } from './KindIcon'
import { ZoneCanvas } from './ZoneCanvas'
import { ZoneForm } from './ZoneForm'

interface Editing {
  /** ``null`` enquanto a zona ainda não foi salva. */
  id: string | null
  draft: ZoneDraft
  drawing: boolean
  /** Formas anteriores, para desfazer. */
  past: Point[][]
}

const body = ({ id: _, camera_id: __, ...draft }: Zone): ZoneDraft => draft
const opened = (zone: Zone): Editing => ({ id: zone.id, draft: body(zone), drawing: false, past: [] })
const same = (a: ZoneDraft, b: ZoneDraft) => (Object.keys(a) as (keyof ZoneDraft)[]).every((key) => JSON.stringify(a[key]) === JSON.stringify(b[key]))

/** Com a imagem presa no topo, o navegador precisa saber quanto dela cobre ao levar a tela até um campo. */
function useCoveredTop() {
  const stage = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const page = document.documentElement
    const beside = window.matchMedia('(min-width: 80rem)')
    const measure = () => {
      page.style.scrollPaddingTop = beside.matches ? '' : `${stage.current?.offsetHeight ?? 0}px`
    }
    const observer = new ResizeObserver(measure)
    observer.observe(stage.current!)
    beside.addEventListener('change', measure)
    return () => {
      observer.disconnect()
      beside.removeEventListener('change', measure)
      page.style.scrollPaddingTop = ''
    }
  }, [])
  return stage
}

function KindPicker({ onPick, onCancel }: { onPick: (kind: ZoneKind) => void; onCancel: () => void }) {
  return (
    <Panel title="O que você quer marcar?" actions={<Button small icon={X} variant="ghost" onClick={onCancel}>Cancelar</Button>}>
      <ul className="-my-1 grid gap-1">
        {ZONE_KINDS.map((kind) => (
          <li key={kind}>
            <button type="button" onClick={() => onPick(kind)} className="flex w-full items-start gap-3 rounded-field border border-transparent p-2 text-left hover:border-line hover:bg-raised">
              <KindIcon kind={kind} />
              <span>
                <span className="font-semibold">{zoneKinds[kind].label}</span>
                <span className="block text-sm text-soft">{zoneKinds[kind].what}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

function ZoneList({ zones, onNew, onOpen }: { zones: Zone[]; onNew: () => void; onOpen: (zone: Zone) => void }) {
  const client = useQueryClient()
  const toast = useToast()
  const toggle = useMutation({
    mutationFn: ({ zone, enabled }: { zone: Zone; enabled: boolean }) => api.put<Zone>(`/zones/${zone.id}`, { ...body(zone), enabled }),
    onError: (error) => toast(errorMessage(error), 'critical'),
    onSettled: () => client.invalidateQueries({ queryKey: ZONES_KEY }),
  })
  if (!zones.length)
    return (
      <Panel>
        <Empty icon={Shapes} title="Nenhuma zona nesta câmera" action={<Button variant="primary" icon={MapPinPlus} onClick={onNew}>Desenhar a primeira</Button>}>
          Uma zona diz ao sistema o que importa em cada parte da imagem: onde ninguém deve entrar, que muro vigiar, onde alguém parado chama a
          atenção e que parte não observar.
        </Empty>
      </Panel>
    )
  const full = zones.length >= MOST_ZONES
  return (
    <Panel
      title={zones.length === 1 ? '1 zona' : `${zones.length} zonas`}
      actions={
        <Button small variant="primary" icon={Plus} disabled={full} onClick={onNew}>
          Nova zona
        </Button>
      }
    >
      {full && <p className="mb-3 text-sm text-soft">Cada câmera aceita até {MOST_ZONES} zonas.</p>}
      <ul data-zone-list className="-my-1.5 divide-y divide-line">
        {zones.map((zone) => (
          <li key={zone.id} className="flex items-center gap-2 py-1.5">
            <button type="button" onClick={() => onOpen(zone)} className={cx('flex min-w-0 flex-1 items-center gap-3 rounded-field py-1 pr-1 text-left hover:bg-raised', !zone.enabled && 'opacity-60')}>
              <KindIcon kind={zone.kind} />
              <span className="min-w-0">
                <span className="block truncate font-semibold">{zone.name}</span>
                <span className="block text-sm text-soft">
                  {zoneKinds[zone.kind].label}
                  {zone.schedules.length > 0 && `, ${scheduleText(zone.schedules)}`}
                </span>
              </span>
            </button>
            <Switch label={`Zona ${zone.name} ativa`} quiet checked={zone.enabled} disabled={toggle.isPending} onChange={(enabled) => toggle.mutate({ zone, enabled })} />
          </li>
        ))}
      </ul>
    </Panel>
  )
}

function Editor({ camera, zones }: { camera: Camera; zones: Zone[] }) {
  const client = useQueryClient()
  const toast = useToast()
  const confirm = useConfirm()
  const errors = useFormErrors()
  const analysis = useDetection().of(camera.id)
  const [photo, setPhoto] = useState(() => Date.now())
  const [picking, setPicking] = useState(false)
  // Quem vem de um acontecimento já chega com a zona dele aberta.
  const [params] = useSearchParams()
  const [editing, setEditing] = useState<Editing | null>(() => {
    const asked = zones.find((zone) => zone.id === params.get('zona'))
    return asked ? opened(asked) : null
  })
  const [chosen, setChosen] = useState<number | null>(null)
  const stage = useCoveredTop()

  const original = editing?.id ? zones.find((zone) => zone.id === editing.id) : undefined
  const changed = editing !== null && (original ? !same(editing.draft, body(original)) : editing.draft.points.length > 0)
  const problem = editing && !editing.drawing ? shapeProblem(editing.draft.kind, editing.draft.points) : null

  const leave = async () => {
    if (changed && !(await confirm({ title: 'Descartar o que você mudou?', body: 'A zona volta a ser como era antes.', confirm: 'Descartar', danger: true }))) return
    stop()
  }
  const stop = () => {
    setEditing(null)
    setChosen(null)
    errors.clear()
  }
  // Sair da página com uma zona pela metade também pede confirmação.
  const blocker = useBlocker(({ currentLocation, nextLocation }) => changed && currentLocation.pathname !== nextLocation.pathname)
  useEffect(() => {
    if (blocker.state !== 'blocked') return
    void confirm({ title: 'Sair sem salvar a zona?', body: 'O que você mudou nela será perdido.', confirm: 'Sair sem salvar', danger: true }).then((yes) =>
      yes ? blocker.proceed() : blocker.reset(),
    )
  }, [blocker, confirm])
  useEffect(() => {
    if (!changed) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [changed])

  const change = (changes: Partial<ZoneDraft>) => {
    setEditing((now) => now && { ...now, draft: { ...now.draft, ...changes } })
    for (const name of Object.keys(changes)) errors.clearField(name)
  }
  const reshape = (points: Point[], begins: boolean) =>
    setEditing((now) => now && { ...now, draft: { ...now.draft, points }, past: begins ? [...now.past.slice(-60), now.draft.points] : now.past })
  const undo = () => {
    setEditing((now) => now && (now.past.length ? { ...now, draft: { ...now.draft, points: now.past.at(-1)! }, past: now.past.slice(0, -1) } : now))
    setChosen(null)
  }
  const finish = () => setEditing((now) => now && (now.draft.points.length >= fewestPoints(now.draft.kind) ? { ...now, drawing: false } : now))
  const start = (kind: ZoneKind) => {
    setPicking(false)
    setChosen(null)
    setEditing({ id: null, draft: newZone(kind), drawing: true, past: [] })
  }

  // Atalhos enquanto se desenha com o mouse: as mãos já estão ocupadas.
  const drawing = editing?.drawing ?? false
  useEffect(() => {
    if (!drawing) return
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') stop()
      else if (event.key === 'Backspace' || (event.key === 'z' && (event.ctrlKey || event.metaKey))) undo()
      else return
      event.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [drawing])

  const save = useMutation({
    mutationFn: ({ id, draft }: Editing) => (id ? api.put<Zone>(`/zones/${id}`, draft) : api.post<Zone>(`/cameras/${camera.id}/zones`, draft)),
    onSuccess: (zone) => {
      client.setQueryData<Zone[]>([...ZONES_KEY, camera.id], (old) =>
        old && (old.some((item) => item.id === zone.id) ? old.map((item) => (item.id === zone.id ? zone : item)) : [...old, zone]),
      )
      void client.invalidateQueries({ queryKey: ZONES_KEY })
      toast(`Zona “${zone.name}” salva`)
      stop()
    },
    onError: errors.capture,
  })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    errors.clear()
    if (editing && !problem && editing.draft.objects.length) save.mutate(editing)
  }
  const remove = async () => {
    if (!original) return
    const yes = await confirm({
      title: `Excluir a zona “${original.name}”?`,
      body: 'Ela deixa de ser observada. O que já aconteceu nela continua no histórico. Para parar só por um tempo, desative.',
      confirm: 'Excluir zona',
      danger: true,
    })
    if (!yes) return
    try {
      await api.delete(`/zones/${original.id}`)
      toast('Zona excluída')
      stop()
    } catch (error) {
      toast(errorMessage(error), 'critical')
    }
    void client.invalidateQueries({ queryKey: ZONES_KEY })
  }

  const draft = editing?.draft ?? null
  const line = draft !== null && isLine(draft.kind)
  const enough = draft !== null && draft.points.length >= fewestPoints(draft.kind)
  const hint = !draft
    ? 'O que conta é onde estão os pés: desenhe no chão, e não em volta das pessoas.'
    : drawing
      ? line
        ? `Marque a linha no chão, ao pé do muro ou da cerca. ${enough ? 'Toque duas vezes no último ponto para terminar.' : ''}`
        : `Marque os cantos da área no chão, onde as pessoas pisam. ${enough ? 'Toque no primeiro ponto para fechar.' : ''}`
      : 'Arraste os pontos ou a forma toda. O sinal de mais cria outro ponto.'

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_25rem] xl:gap-5">
      {/* A imagem continua à vista enquanto os ajustes rolam: a seta e os lados mudam nela. */}
      <div ref={stage} className="sticky top-0 z-20 -mx-4 min-w-0 border-b border-line bg-bg pb-2 sm:mx-0 sm:border-0 xl:top-5">
        <div className="sm:overflow-clip sm:rounded-card sm:border sm:border-line sm:bg-black">
          <ZoneCanvas
            camera={camera}
            photo={photo}
            others={zones.filter((zone) => zone.id !== editing?.id)}
            shape={draft}
            drawing={drawing}
            chosen={chosen}
            onChosen={setChosen}
            onPoints={reshape}
            onFinish={finish}
            onOpen={(id) => {
              const zone = zones.find((item) => item.id === id)
              if (zone && !picking) setEditing(opened(zone))
            }}
          />
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2 px-4 sm:px-0">
          <p role="status" className={cx('min-w-0 flex-1 basis-full text-sm sm:basis-60', problem ? 'font-medium text-critical' : 'text-soft')}>
            {problem ?? hint}
          </p>
          {editing && editing.past.length > 0 && (
            <Button small icon={Undo2} onClick={undo}>
              Desfazer
            </Button>
          )}
          {drawing && (
            <>
              {!draft!.points.length && (
                <Button
                  small
                  icon={Shapes}
                  onClick={() => {
                    reshape(readyShape(draft!.kind), true)
                    finish()
                  }}
                >
                  Usar uma forma pronta
                </Button>
              )}
              <Button small icon={X} onClick={stop}>
                Cancelar
              </Button>
              {enough && (
                <Button small variant="primary" icon={Check} onClick={finish}>
                  Terminar
                </Button>
              )}
            </>
          )}
          {draft && !drawing && chosen !== null && draft.points.length > fewestPoints(draft.kind) && (
            <Button
              small
              icon={Trash2}
              onClick={() => {
                reshape(draft.points.filter((_, index) => index !== chosen), true)
                setChosen(null)
              }}
            >
              Tirar o ponto
            </Button>
          )}
          {!draft && (
            <Button small icon={RefreshCw} onClick={() => setPhoto(Date.now())}>
              Atualizar a imagem
            </Button>
          )}
        </div>
      </div>

      <div className="grid min-w-0 gap-4">
        {analysis?.state === 'off' && (
          <Notice tone="attention" title="A análise desta câmera está desligada">
            As zonas só funcionam com ela ligada, em Configurações, Câmeras.
          </Notice>
        )}
        {picking ? (
          <KindPicker onPick={start} onCancel={() => setPicking(false)} />
        ) : !editing ? (
          <ZoneList zones={zones} onNew={() => setPicking(true)} onOpen={(zone) => setEditing(opened(zone))} />
        ) : drawing ? (
          <Panel title={zoneKinds[editing.draft.kind].label}>
            <div className="flex items-start gap-3">
              <KindIcon kind={editing.draft.kind} />
              <p className="text-[0.95rem] text-soft">{zoneKinds[editing.draft.kind].what}</p>
            </div>
            <p className="mt-3 text-sm text-soft">Os ajustes aparecem aqui depois do desenho.</p>
          </Panel>
        ) : (
          <Panel title={editing.id ? 'Mudar a zona' : 'Nova zona'}>
            <form onSubmit={submit} className="grid gap-5">
              {errors.message && <Notice tone="critical" title={errors.message} />}
              <ZoneForm cameraId={camera.id} value={editing.draft} errors={errors.fields} onChange={change} />
              <div className="flex flex-wrap justify-end gap-2 border-t border-line pt-4">
                {editing.id && (
                  <Button icon={Trash2} variant="ghost" className="mr-auto text-critical hover:text-critical" onClick={() => void remove()}>
                    Excluir
                  </Button>
                )}
                <Button onClick={() => void leave()}>Cancelar</Button>
                <Button type="submit" variant="primary" busy={save.isPending}>
                  Salvar zona
                </Button>
              </div>
            </form>
          </Panel>
        )}
      </div>
    </div>
  )
}

/** Editor das zonas de uma câmera. */
export function ZonesPage() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const can = useCan()
  const cameras = useCameras()
  const zones = useZones(id)
  if (!can('zones.manage')) return <Notice tone="attention" title="Sua conta não pode mudar zonas" action={<Link to={`/cameras/${id}`}>Ver a câmera</Link>} />
  const error = cameras.data ? zones.error : cameras.error
  if (error && !zones.data)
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
  const camera = cameras.data.find((item) => item.id === id)
  if (!camera) return <Empty icon={Shapes} title="Esta câmera não existe mais" action={<Link to="/cameras">Ver todas as câmeras</Link>} />
  return (
    <>
      <header className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-2">
        <Link
          to={`/cameras/${camera.id}`}
          aria-label={`Voltar para ${camera.name}`}
          className="-ml-2 inline-grid size-11 place-items-center rounded-field text-soft hover:bg-raised hover:text-ink"
        >
          <ArrowLeft aria-hidden className="size-5" />
        </Link>
        <h1 className="min-w-0 text-2xl font-bold tracking-tight">Zonas de {camera.name}</h1>
        {camera.is_simulation && <SimulationBadge />}
        {cameras.data.length > 1 && (
          <select
            aria-label="Trocar de câmera"
            value={camera.id}
            onChange={(event) => void navigate(`/cameras/${event.target.value}/zonas`)}
            className="ml-auto min-h-11 max-w-full rounded-field border border-line bg-deep px-3 text-base max-sm:hidden"
          >
            {cameras.data.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        )}
      </header>
      <Editor key={camera.id} camera={camera} zones={zones.data} />
    </>
  )
}
