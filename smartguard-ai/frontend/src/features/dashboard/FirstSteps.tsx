import { BellRing, Cctv, Check, Shapes, type LucideIcon } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Button, Panel } from '@/components/ui'
import { useRecipients } from '@/lib/alerts'
import { useCameras } from '@/lib/cameras'
import { cx } from '@/lib/cx'
import { useCan } from '@/lib/session'
import { useZones } from '@/lib/zones'

const KEY = 'sg-primeiros-passos'

interface Step {
  icon: LucideIcon
  title: string
  text: string
  to: string
  done: boolean
}

/** O que falta para o sistema começar a proteger o local. Some quando tudo foi feito, ou quando a pessoa dispensa. */
export function FirstSteps() {
  const can = useCan()
  const owner = can('cameras.manage') && can('zones.manage') && can('alerts.manage')
  const [hidden, setHidden] = useState(() => localStorage.getItem(KEY) === 'dispensados')
  const wanted = owner && !hidden
  const cameras = useCameras().data
  const zones = useZones(undefined, wanted).data
  const recipients = useRecipients(wanted).data
  if (!wanted || !cameras || !zones || !recipients) return null
  const steps: Step[] = [
    {
      icon: Cctv, title: 'Adicionar as câmeras', text: 'O sistema procura na rede, ou você informa o endereço.', to: '/configuracoes/cameras/nova',
      done: cameras.length > 0,
    },
    {
      icon: Shapes, title: 'Desenhar as zonas', text: 'Diga onde ninguém deve entrar e o que observar em cada lugar.',
      to: cameras.length === 1 ? `/cameras/${cameras[0]!.id}/zonas` : '/configuracoes/zonas', done: zones.length > 0,
    },
    {
      icon: BellRing, title: 'Receber os alertas no celular', text: 'Ligue o Telegram ou o WhatsApp e escolha quem será avisado.', to: '/configuracoes/alertas',
      done: recipients.length > 0,
    },
  ]
  if (steps.every(({ done }) => done)) return null
  const next = steps.findIndex(({ done }) => !done)
  return (
    <Panel
      title="Primeiros passos"
      description="O que falta para o sistema começar a avisar você."
      className="mb-4 xl:mb-5"
      actions={
        <Button
          small
          onClick={() => {
            localStorage.setItem(KEY, 'dispensados')
            setHidden(true)
          }}
        >
          Dispensar
        </Button>
      }
    >
      <ol data-steps className="grid gap-3 md:grid-cols-3">
        {steps.map(({ icon: Icon, title, text, to, done }, index) => (
          <li key={title} className={cx('relative flex gap-3 rounded-card border p-3.5', index === next ? 'border-lens bg-lens-wash' : 'border-line')}>
            <span className={cx('grid size-9 shrink-0 place-items-center rounded-full', done ? 'text-ok' : 'bg-raised text-soft')}>
              {done ? <Check role="img" aria-label="Feito" className="size-5" /> : <Icon aria-hidden className="size-5" />}
            </span>
            <span className="min-w-0">
              {done ? (
                <span className="font-semibold text-soft">{title}</span>
              ) : (
                <Link to={to} className="font-semibold after:absolute after:inset-0 after:rounded-card">
                  {title}
                </Link>
              )}
              <span className="mt-0.5 block text-sm text-soft">{done ? 'Feito.' : text}</span>
            </span>
          </li>
        ))}
      </ol>
    </Panel>
  )
}
