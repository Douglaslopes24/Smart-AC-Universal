/**
 * Vídeo ao vivo com poucos décimos de segundo a mais de atraso que a câmera.
 *
 * O servidor envia pedaços de MP4 por WebSocket e o navegador os monta em um elemento de vídeo (Media Source).
 * Nenhuma conexão vai direto para a câmera. Em caso de queda, a reconexão é automática.
 */

export type PlayerState = 'connecting' | 'playing' | 'interrupted' | 'unsupported'

interface Events {
  onState: (state: PlayerState) => void
  onAudio?: (available: boolean) => void
}

const CODECS = [
  'avc1.640029', // H.264 High 4.1
  'avc1.64002A',
  'avc1.640033',
  'hvc1.1.6.L153.B0', // H.265 Main 5.1
  'mp4a.40.2',
  'mp4a.40.5',
  'flac',
  'opus',
]
/** Sem nada novo por este tempo, a conexão é refeita. */
const SILENCE_MS = 9000
const KEEP_SECONDS = 12

type SourceKind = { new (): MediaSource; isTypeSupported(type: string): boolean }

/** iPhone e iPad só têm a versão administrada pelo sistema. */
const mediaSource = (): SourceKind | undefined =>
  (window as unknown as { ManagedMediaSource?: SourceKind }).ManagedMediaSource ?? window.MediaSource

export const canPlayLive = () => typeof window !== 'undefined' && Boolean(mediaSource())

/** Velocidade que mantém a imagem perto do momento atual sem dar saltos. */
export function catchUpRate(gap: number): number {
  if (gap > 2.5) return 1.5
  if (gap > 1.2) return 1.15
  if (gap < 0.12) return 0.9
  return 1
}

const MOOV = 0x6d6f6f76
const MVHD = 0x6d766864

/**
 * Declara uma duração na abertura do vídeo, que o servidor envia sem nenhuma.
 *
 * Sem duração, o Chrome mostra cada imagem assim que ela chega e deixa de manter a pequena reserva que compensa
 * atrasos. Com o computador ocupado, o relógio do vídeo quase parava e a imagem avançava aos saltos.
 */
export function keepReserve(data: Uint8Array): void {
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength)
  let at = 0
  while (at + 8 <= data.byteLength) {
    const size = view.getUint32(at)
    const kind = view.getUint32(at + 4)
    if (kind === MVHD) {
      // Na versão 1 as datas e a duração têm 64 bits.
      const long = at + 8 < data.byteLength && view.getUint8(at + 8) === 1
      const last = at + (long ? 36 : 24)
      if (last + 4 <= data.byteLength) view.setUint32(last, 0xfffffffe)
      return
    }
    if (kind !== MOOV && size < 8) return
    at += kind === MOOV ? 8 : size
  }
}

export class LivePlayer {
  private socket?: WebSocket
  private buffer?: SourceBuffer
  private queue: ArrayBuffer[] = []
  private retry?: ReturnType<typeof setTimeout>
  private watch?: ReturnType<typeof setInterval>
  private lastData = 0
  private attempts = 0
  private stopped = false
  private state?: PlayerState
  private objectUrl?: string

  constructor(
    private readonly video: HTMLVideoElement,
    private readonly path: string,
    private readonly events: Events,
  ) {
    video.addEventListener('timeupdate', this.onProgress)
    video.addEventListener('error', this.onMediaError)
    this.connect()
  }

  stop(): void {
    this.stopped = true
    this.video.removeEventListener('timeupdate', this.onProgress)
    this.video.removeEventListener('error', this.onMediaError)
    this.disconnect()
    this.video.removeAttribute('src')
    this.video.srcObject = null
    this.video.load()
  }

  private setState(state: PlayerState): void {
    if (state === this.state || this.stopped) return
    this.state = state
    this.events.onState(state)
  }

  private connect(): void {
    const Source = mediaSource()
    if (!Source) {
      this.setState('unsupported')
      return
    }
    if (this.state !== 'interrupted') this.setState('connecting')
    const source = new Source()
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
    const socket = new WebSocket(`${scheme}://${location.host}${this.path}`)
    socket.binaryType = 'arraybuffer'
    this.socket = socket
    this.lastData = Date.now()

    const opened = new Promise<void>((resolve) => {
      source.addEventListener('sourceopen', () => resolve(), { once: true })
    })
    if ('ManagedMediaSource' in window) {
      this.video.disableRemotePlayback = true
      this.video.srcObject = source
    } else {
      this.objectUrl = URL.createObjectURL(source)
      this.video.src = this.objectUrl
    }
    // A reprodução automática pode ser negada; sem som ela é aceita por todos os navegadores.
    void this.video.play().catch(() => undefined)

    socket.onopen = async () => {
      await opened
      if (socket !== this.socket || socket.readyState !== WebSocket.OPEN) return
      const supported = CODECS.filter((codec) => Source.isTypeSupported(`video/mp4; codecs="${codec}"`))
      socket.send(JSON.stringify({ type: 'mse', value: supported.join() }))
    }
    socket.onmessage = (event: MessageEvent<string | ArrayBuffer>) => {
      if (socket !== this.socket) return
      if (typeof event.data !== 'string') {
        this.lastData = Date.now()
        keepReserve(new Uint8Array(event.data))
        this.queue.push(event.data)
        this.append()
        return
      }
      const message = JSON.parse(event.data) as { type: string; value: string }
      if (message.type === 'mse') this.prepare(source, message.value)
      else if (message.type === 'error') this.onServerError(message.value)
    }
    socket.onclose = () => {
      if (socket === this.socket) this.reconnect()
    }
    this.watch = setInterval(() => {
      if (Date.now() - this.lastData > SILENCE_MS) this.reconnect()
    }, 2000)
  }

  private prepare(source: MediaSource, type: string): void {
    this.events.onAudio?.(/mp4a|flac|opus/.test(type))
    try {
      const buffer = source.addSourceBuffer(type)
      // Para quem assiste continua sendo um vídeo ao vivo, sem fim.
      source.duration = Infinity
      buffer.mode = 'segments'
      buffer.addEventListener('updateend', () => {
        this.trim(buffer)
        this.append()
      })
      this.buffer = buffer
      this.append()
    } catch {
      this.giveUp()
    }
  }

  private append(): void {
    const buffer = this.buffer
    if (!buffer || buffer.updating || !this.queue.length) return
    const size = this.queue.reduce((total, part) => total + part.byteLength, 0)
    const joined = new Uint8Array(size)
    let offset = 0
    for (const part of this.queue) {
      joined.set(new Uint8Array(part), offset)
      offset += part.byteLength
    }
    this.queue = []
    try {
      buffer.appendBuffer(joined)
    } catch {
      // Memória cheia ou fonte encerrada pelo navegador: começar de novo é mais seguro do que insistir.
      this.reconnect()
    }
  }

  private trim(buffer: SourceBuffer): void {
    try {
      const { buffered } = buffer
      if (!buffered.length || buffer.updating) return
      const end = buffered.end(buffered.length - 1)
      const { currentTime } = this.video
      // Começou, voltou de uma pausa ou perdeu o ritmo: vai direto ao momento atual.
      if (currentTime < buffered.start(buffered.length - 1) || end - currentTime > 5)
        this.video.currentTime = Math.max(buffered.start(buffered.length - 1), end - 0.4)
      this.video.playbackRate = catchUpRate(end - this.video.currentTime)
      const start = buffered.start(0)
      if (end - start > KEEP_SECONDS * 2) buffer.remove(start, end - KEEP_SECONDS)
    } catch {
      // A fonte foi trocada no meio do caminho.
    }
  }

  private readonly onProgress = () => {
    if (this.video.readyState < 3) return
    this.attempts = 0
    this.setState('playing')
  }

  private readonly onMediaError = () => {
    if (!this.stopped && this.video.error) this.reconnect()
  }

  private onServerError(text: string): void {
    // A câmera usa um formato que este navegador não abre. Tentar de novo não mudaria nada.
    if (/codecs? not match/i.test(text)) this.giveUp()
    else this.reconnect()
  }

  private giveUp(): void {
    this.disconnect()
    this.setState('unsupported')
  }

  private disconnect(): void {
    clearTimeout(this.retry)
    clearInterval(this.watch)
    const socket = this.socket
    this.socket = undefined
    socket?.close()
    this.buffer = undefined
    this.queue = []
    if (this.objectUrl) URL.revokeObjectURL(this.objectUrl)
    this.objectUrl = undefined
  }

  private reconnect(): void {
    if (this.stopped) return
    this.disconnect()
    this.setState('interrupted')
    const wait = Math.min(12_000, 600 * 1.8 ** this.attempts++) * (0.8 + Math.random() * 0.4)
    this.retry = setTimeout(() => this.connect(), wait)
  }
}
