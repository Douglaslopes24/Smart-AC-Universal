import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Copy } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Button, LoadError, Loading, Panel, Status, TextField, useToast, type Tone } from '@/components/ui'
import { channelUrl, TEMPLATES, useChannel, useTemplates } from '@/lib/alerts'
import { api, errorMessage } from '@/lib/api'
import type { MessageTemplate, WhatsAppChannel } from '@/lib/types'
import { Connection, Steps } from './Connection'

const looks: Record<string, { tone: Tone; label: string }> = {
  APPROVED: { tone: 'ok', label: 'Aprovado' },
  PENDING: { tone: 'neutral', label: 'Em análise' },
  IN_APPEAL: { tone: 'neutral', label: 'Em nova análise' },
  REJECTED: { tone: 'critical', label: 'Recusado' },
  PAUSED: { tone: 'attention', label: 'Pausado pela Meta' },
  DISABLED: { tone: 'critical', label: 'Desativado pela Meta' },
}
const attachments = { IMAGE: 'uma imagem', VIDEO: 'um vídeo' }

function CopyButton({ text }: { text: string }) {
  const toast = useToast()
  // Sem conexão segura, o navegador não deixa copiar por aqui. O texto continua à vista para ser selecionado.
  if (!navigator.clipboard) return null
  const copy = () =>
    navigator.clipboard.writeText(text).then(
      () => toast('Copiado'),
      () => toast('O navegador não deixou copiar. Selecione o texto.', 'attention'),
    )
  return (
    <Button small icon={Copy} onClick={() => void copy()}>
      Copiar o texto
    </Button>
  )
}

function Template({ template }: { template: MessageTemplate }) {
  const { label, name, status, reason, header, body, example, language } = template
  const look = status ? (looks[status] ?? { tone: 'neutral' as Tone, label: status }) : { tone: 'neutral' as Tone, label: 'Ainda não criado' }
  return (
    <li data-template={template.kind} className="py-3">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <h3 className="font-semibold">{label}</h3>
        <Status tone={look.tone}>{look.label}</Status>
      </div>
      {reason && <p className="mt-0.5 text-sm text-soft">{reason}</p>}
      <details className="mt-1">
        <summary className="inline-flex min-h-9 cursor-pointer items-center text-sm font-medium text-lens underline underline-offset-4">Ver o texto</summary>
        <div className="mt-1 grid gap-3 rounded-field border border-line bg-deep p-3 text-sm">
          <p className="break-words whitespace-pre-line">{body}</p>
          <dl className="grid gap-1 border-t border-line pt-3 text-soft">
            <div>
              <dt className="inline">Nome: </dt>
              <dd className="inline break-all text-ink">{name}</dd>
            </div>
            <div>
              <dt className="inline">Categoria e idioma: </dt>
              <dd className="inline text-ink">Utilidade, {language === 'pt_BR' ? 'Português (BR)' : language}</dd>
            </div>
            {header && (
              <div>
                <dt className="inline">Cabeçalho: </dt>
                <dd className="inline text-ink">{attachments[header]}</dd>
              </div>
            )}
            <div>
              <dt>Exemplos:</dt>
              <dd className="text-ink">
                <ol className="list-decimal pl-5">
                  {example.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ol>
              </dd>
            </div>
          </dl>
          <div>
            <CopyButton text={body} />
          </div>
        </div>
      </details>
    </li>
  )
}

function Templates({ channel }: { channel: WhatsAppChannel }) {
  const client = useQueryClient()
  const toast = useToast()
  const { data, error, refetch } = useTemplates()
  const online = channel.status.state === 'online'
  const ask = useMutation({
    mutationFn: () => api.post<void>(`${channelUrl('whatsapp')}/templates`),
    onSuccess: () => {
      toast('Pedido a caminho da Meta')
      void client.invalidateQueries({ queryKey: TEMPLATES })
    },
    onError: (failure) => toast(errorMessage(failure), 'critical'),
  })
  const missing = data?.some((template) => !template.status)
  return (
    <Panel
      title="Modelos de mensagem"
      description="O WhatsApp só entrega mensagens livres a quem escreveu para o número nas últimas 24 horas. Para o alerta chegar a qualquer hora, a Meta precisa aprovar estes modelos."
    >
      {error && !data ? (
        <LoadError error={error} retry={() => void refetch()} />
      ) : !data ? (
        <Loading />
      ) : (
        <>
          <ul className="-my-3 divide-y divide-line">
            {data.map((template) => (
              <Template key={template.kind} template={template} />
            ))}
          </ul>
          {missing && online && (
            <div className="mt-5">
              <Button variant="primary" busy={ask.isPending || channel.status.info.creating} onClick={() => ask.mutate()}>
                Pedir a aprovação
              </Button>
            </div>
          )}
          {missing && (
            <p className="mt-3 max-w-prose text-sm text-soft">
              {online
                ? 'A resposta costuma vir em minutos, mas pode levar mais. Enquanto isso, os alertas vão como mensagens livres.'
                : 'Conecte primeiro para pedir a aprovação daqui, ou crie os modelos à mão no painel da Meta, com estes textos.'}
            </p>
          )}
        </>
      )}
    </Panel>
  )
}

const steps = [
  'Em developers.facebook.com, crie um aplicativo para empresas e acrescente o WhatsApp a ele.',
  'No aplicativo, abra WhatsApp e depois “Configuração da API”. Ali estão a identificação do número de telefone e a da conta do WhatsApp Business. São números compridos, e nenhum deles é o telefone.',
  'Nas configurações da empresa, em business.facebook.com, abra “Usuários do sistema” e crie um. Dê a ele acesso ao aplicativo e à conta do WhatsApp.',
  'Gere um token para esse usuário, sem data de vencimento, com as permissões whatsapp_business_messaging e whatsapp_business_management. O token que aparece na página de configuração da API vence em um dia.',
  'Cole os três valores aqui e toque em Conectar. Depois peça a aprovação dos modelos.',
]

/** O número do WhatsApp Business por onde os alertas saem. */
export function WhatsAppSection() {
  const whatsapp = useChannel<WhatsAppChannel>('whatsapp')
  if (whatsapp.error && !whatsapp.data) return <LoadError error={whatsapp.error} retry={() => void whatsapp.refetch()} />
  if (!whatsapp.data) return <Loading />
  return <Loaded state={whatsapp.data} set={whatsapp.set} refresh={() => void whatsapp.refresh()} />
}

function Loaded({ state, set, refresh }: { state: WhatsAppChannel; set: (value: WhatsAppChannel) => void; refresh: () => void }) {
  const [draft, setDraft] = useState({ phone_id: state.phone_id, account_id: state.account_id })
  const number = (key: keyof typeof draft, label: string, hint: string, error?: string) => (
    <TextField
      label={label}
      hint={hint}
      required
      inputMode="numeric"
      autoComplete="off"
      maxLength={25}
      value={draft[key]}
      error={error}
      onChange={(event) => setDraft((old) => ({ ...old, [key]: event.target.value.replace(/\D/g, '') }))}
    />
  )
  return (
    <div className="grid gap-4">
      <Connection
        state={state}
        description="Usa a API oficial da Meta, com um número próprio para os alertas. Não é o aplicativo WhatsApp do seu celular."
        values={draft}
        fields={(errors) => (
          <>
            {number('phone_id', 'Identificação do número', 'Aparece como “Phone number ID”.', errors.phone_id)}
            {number('account_id', 'Identificação da conta', 'Aparece como “WhatsApp Business Account ID”.', errors.account_id)}
          </>
        )}
        tokenHint="Veja abaixo como criar."
        tokenMax={1024}
        set={set}
        refresh={() => {
          setDraft({ phone_id: '', account_id: '' })
          refresh()
        }}
      />
      {state.status.state === 'online' && (
        <p>
          <Link to="/configuracoes/alertas" className="font-medium text-lens underline underline-offset-4">
            Escolher quem recebe
          </Link>
        </p>
      )}
      <Templates channel={state} />
      <Steps title="Como conectar" items={steps}>
        <p>
          A Meta cobra pelas mensagens, e o preço depende do país. Confira no painel dela antes de começar. O token fica cifrado neste
          servidor e nunca volta para o navegador.
        </p>
        <p className="mt-2">
          O número de testes que a Meta oferece é gratuito e envia para até cinco telefones, cadastrados lá. O SmartGuard sabe quando o
          WhatsApp aceitou uma mensagem, mas não se ela chegou ao celular: a Meta só conta isso a servidores abertos na internet.
        </p>
      </Steps>
    </div>
  )
}
