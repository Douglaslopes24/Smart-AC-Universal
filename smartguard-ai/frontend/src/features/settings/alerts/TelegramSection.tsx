import { Link } from 'react-router-dom'
import { LoadError, Loading } from '@/components/ui'
import { useChannel } from '@/lib/alerts'
import type { ChannelState } from '@/lib/types'
import { Connection, Steps } from './Connection'

const steps = [
  'No Telegram, procure por @BotFather, o que tem o selo azul de verificado, e toque em Iniciar.',
  'Envie /newbot. Dê um nome, como “Alarme de casa”, e depois um endereço, que precisa terminar em “bot”.',
  'Ele responde com o token: um número, dois-pontos e uma sequência de letras. Copie inteiro.',
  'Cole no campo “Token” e toque em Conectar.',
  'Em Alertas, acrescente quem vai receber.',
]

/** O robô por onde os alertas chegam ao Telegram. */
export function TelegramSection() {
  const telegram = useChannel<ChannelState>('telegram')
  if (telegram.error && !telegram.data) return <LoadError error={telegram.error} retry={() => void telegram.refetch()} />
  if (!telegram.data) return <Loading />
  return (
    <div className="grid gap-4">
      <Connection
        state={telegram.data}
        description="Os alertas chegam por um robô seu, gratuito. Ele só conversa com quem você cadastrar."
        tokenHint="Veja abaixo como criar o robô."
        tokenMax={200}
        set={telegram.set}
        refresh={() => void telegram.refresh()}
      />
      {telegram.data.status.state === 'online' && (
        <p>
          <Link to="/configuracoes/alertas" className="font-medium text-lens underline underline-offset-4">
            Escolher quem recebe
          </Link>
        </p>
      )}
      <Steps title="Como criar o robô" items={steps}>
        <p>
          Quem tem o token controla o robô. Aqui ele fica cifrado e nunca volta para o navegador. Se alguém mais o viu, envie /revoke ao
          @BotFather para trocar. Use um robô só para o SmartGuard: dois programas no mesmo robô disputam as respostas.
        </p>
      </Steps>
    </div>
  )
}
