/** O que precisa de alguém agora. Junta a situação de cada parte do sistema em uma lista curta. */

import type { Tone } from '@/components/ui'
import { storageMessages } from '@/features/settings/storage-messages'
import { channels as channelLooks } from './alerts'
import { countRecording } from './recordings'
import type {
  AnalysisStatus, Camera, ChannelState, HomeAssistant, Overview, Recipient, RecordingStatuses, Sensor, StorageStatus,
} from './types'

export interface Trouble {
  key: string
  tone: Extract<Tone, 'critical' | 'suspect' | 'attention'>
  title: string
  detail?: string | null
  to?: string
}

/** O que já foi lido. O que falta é porque ainda não chegou, ou porque a pessoa não tem permissão para ver. */
export interface Situation {
  overview?: Overview
  cameras?: Camera[]
  recording?: RecordingStatuses
  storage?: StorageStatus | null
  analysis?: AnalysisStatus
  /** Incidentes sérios que ninguém conferiu. */
  pending?: number
  channels?: ChannelState[]
  recipients?: Recipient[]
  home?: HomeAssistant
  sensors?: Sensor[]
}

/** O que deixa de funcionar quando cada serviço para. */
const losses: Record<string, string> = {
  postgres: 'Nada novo é guardado até ele voltar.',
  redis: 'As partes do sistema não conversam entre si até ele voltar.',
  go2rtc: 'Não há vídeo ao vivo nem gravação até ela voltar.',
  cameras: 'Ninguém percebe se uma câmera cair.',
  recorder: 'As câmeras não estão sendo gravadas.',
  vision: 'Ninguém é reconhecido nas imagens. A gravação continua.',
  engine: 'O que as câmeras veem não vira acontecimento nem incidente.',
  integrations: 'Os sensores do Home Assistant não chegam.',
  notifier: 'Nenhum alerta sai para o celular.',
  discovery: 'A busca de câmeras na rede não funciona. O resto continua.',
}

/** "Portão, Quintal e mais 3" */
const list = (names: string[]) =>
  names.length < 3 ? names.join(' e ') : names.length === 3 ? `${names[0]}, ${names[1]} e ${names[2]}` : `${names[0]}, ${names[1]} e mais ${names.length - 2}`

const order = { critical: 0, suspect: 1, attention: 2 }

export function findTroubles(now: Situation, can: (permission: string) => boolean): Trouble[] {
  const found: Trouble[] = []
  const link = (permission: string, to: string) => (can(permission) ? to : undefined)
  const cameras = now.cameras?.filter((camera) => camera.enabled) ?? []

  const stopped = now.overview?.services.filter(({ status }) => status !== 'online') ?? []
  const without = (name: string) => stopped.some((service) => service.name === name)
  if (now.overview && !now.overview.services.length)
    found.push({
      key: 'monitor', tone: 'critical', title: 'O monitor do sistema não responde',
      detail: 'Não dá para saber se as outras partes estão funcionando.', to: '/sistema',
    })
  else if (stopped.length)
    found.push({
      key: 'services', tone: 'critical', to: '/sistema',
      title: stopped.length === 1 ? `Serviço parado: ${stopped[0]!.label}` : `${stopped.length} serviços parados`,
      detail: stopped.length === 1 ? losses[stopped[0]!.name] : list(stopped.map(({ label }) => label)),
    })

  const down = cameras.filter((camera) => camera.status.status === 'offline')
  if (down.length)
    found.push({
      key: 'cameras', tone: 'critical',
      title: down.length === 1 ? `${down[0]!.name} está fora do ar` : `${down.length} câmeras fora do ar`,
      detail: down.length === 1 ? down[0]!.status.reason : list(down.map(({ name }) => name)),
      to: down.length === 1 ? `/cameras/${down[0]!.id}` : '/cameras',
    })

  const disk = now.storage?.code
  if (disk)
    found.push({
      key: 'storage', tone: now.storage!.level === 'critical' ? 'critical' : 'attention', title: storageMessages[disk].title,
      detail: storageMessages[disk].text, to: link('settings.manage', '/configuracoes/armazenamento'),
    })
  // Sem imagem não há o que gravar, e com o disco cheio o motivo já foi dito.
  const unrecorded = now.recording
    ? countRecording(cameras, now.recording).stopped.filter(
        (camera) => now.recording!.cameras[camera.id]?.state === 'waiting' && !down.includes(camera),
      )
    : []
  if (unrecorded.length && !without('recorder') && disk !== 'stopped')
    found.push({
      key: 'recording', tone: 'critical',
      title: unrecorded.length === 1 ? `${unrecorded[0]!.name} não está gravando` : `${unrecorded.length} câmeras sem gravar`,
      detail: unrecorded.length === 1 ? now.recording!.cameras[unrecorded[0]!.id]!.detail : list(unrecorded.map(({ name }) => name)),
      to: unrecorded.length === 1 ? `/cameras/${unrecorded[0]!.id}` : '/cameras',
    })

  const engine = now.analysis?.engine
  if (engine && cameras.length) {
    const broken = cameras.filter((camera) => now.analysis!.cameras[camera.id]?.state === 'error' && !down.includes(camera))
    const late = cameras.filter((camera) => now.analysis!.cameras[camera.id]?.state === 'late')
    const to = link('settings.manage', '/configuracoes/ia')
    if (!engine.enabled)
      found.push({ key: 'analysis', tone: 'attention', title: 'A análise de imagens está desligada', detail: 'O sistema grava, mas não avisa de nada.', to })
    else if (engine.problem) found.push({ key: 'analysis', tone: 'critical', title: 'A análise de imagens parou', detail: engine.problem, to })
    else if (broken.length)
      found.push({
        key: 'analysis', tone: 'critical',
        title: broken.length === 1 ? `${broken[0]!.name} não está sendo analisada` : `${broken.length} câmeras sem análise`,
        detail: broken.length === 1 ? now.analysis!.cameras[broken[0]!.id]!.detail : list(broken.map(({ name }) => name)),
        to: broken.length === 1 ? `/cameras/${broken[0]!.id}` : '/cameras',
      })
    else if (late.length)
      found.push({
        key: 'analysis', tone: 'attention', title: 'O servidor não dá conta de analisar todas as imagens',
        detail: 'Alguém muito rápido pode passar sem ser visto. Diminua o detalhe ou o número de câmeras analisadas.', to,
      })
    if (engine.enabled && engine.environment.problem)
      found.push({
        key: 'environment', tone: 'attention', title: 'A busca por fogo, fumaça e água parou', detail: engine.environment.problem,
        to: link('settings.manage', '/configuracoes/ambiente'),
      })
  }

  const channels = now.channels?.filter(({ enabled }) => enabled) ?? []
  for (const { channel, status } of channels)
    if (status.state === 'error')
      found.push({ key: channel, tone: 'critical', title: `O ${channelLooks[channel].label} não está funcionando`, detail: status.detail, to: channelLooks[channel].settings })
  if (channels.length && now.recipients && !now.recipients.some(({ enabled }) => enabled))
    found.push({
      key: 'recipients', tone: 'attention', title: 'Ninguém está recebendo os alertas', detail: 'O aplicativo está ligado, mas falta dizer para quem avisar.',
      to: '/configuracoes/alertas',
    })
  const unreached = now.recipients?.filter(({ enabled, problem }) => enabled && problem) ?? []
  if (unreached.length)
    found.push({
      key: 'unreached', tone: 'attention', title: `As mensagens não chegam a ${list(unreached.map(({ name }) => name))}`,
      detail: unreached.length === 1 ? unreached[0]!.problem : undefined, to: '/configuracoes/alertas',
    })

  if (now.home?.enabled && now.home.status.state === 'error')
    found.push({
      key: 'home', tone: 'critical', title: 'O Home Assistant está sem conexão', detail: now.home.status.detail, to: '/configuracoes/home-assistant',
    })
  // Com a ligação caída todos ficam mudos, e o motivo já foi dito.
  const mute = now.sensors?.filter(({ enabled, live }) => enabled && (live.state === 'silent' || live.state === 'missing')) ?? []
  if (mute.length && !without('integrations') && now.home?.status.state !== 'error')
    found.push({
      key: 'sensors', tone: 'attention',
      title: mute.length === 1 ? `O sensor “${mute[0]!.name}” parou de responder` : `${mute.length} sensores sem resposta`,
      detail: mute.length === 1 ? 'Confira a pilha e o sinal dele.' : list(mute.map(({ name }) => name)),
      to: link('settings.manage', '/configuracoes/ambiente'),
    })

  if (now.pending)
    found.push({
      key: 'incidents', tone: 'suspect', title: now.pending === 1 ? '1 incidente para conferir' : `${now.pending} incidentes para conferir`,
      detail: 'Dizer o que aconteceu ajuda a acertar os próximos avisos.', to: '/incidentes?situacao=pending&nivel=suspect&periodo=30',
    })
  return found.sort((a, b) => order[a.tone] - order[b.tone])
}
