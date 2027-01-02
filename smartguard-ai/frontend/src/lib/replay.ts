/**
 * Reprodução da gravação contínua.
 *
 * Quem usa trabalha com instantes reais ("14:03:20 de ontem"), e não com a posição dentro de um vídeo. O servidor
 * manda a lista de pedaços de um período com o horário de cada um. Ao chegar ao fim, o período seguinte é aberto.
 */

import type Hls from 'hls.js'
import type { LevelDetails } from 'hls.js'
import workerUrl from 'hls.js/dist/hls.worker.js?url'

export type ReplayState =
  | 'idle'
  | 'loading'
  | 'ready'
  /** Não há imagem no instante pedido nem nas duas horas seguintes. */
  | 'empty'
  /** Chegou à última imagem gravada. */
  | 'end'
  | 'unsupported'
  | 'error'

/** Pedaço da gravação: horário real e posição no vídeo (em segundos). */
export interface Piece {
  programDateTime: number | null
  start: number
  duration: number
}

/** Um pouco antes do ponto pedido, para poder voltar alguns segundos sem abrir outra lista. */
const BEFORE_MS = 60_000
const AFTER_MS = 2 * 3_600_000

/** Posição no vídeo do instante pedido. Se faltou imagem naquele momento, usa a próxima que houver. */
export function positionOf(pieces: Piece[], at: number): number | null {
  for (const { programDateTime, start, duration } of pieces) {
    if (programDateTime === null) continue
    if (at < programDateTime) return start
    const inside = (at - programDateTime) / 1000
    if (inside < duration) return start + inside
  }
  return null
}

export function instantOf(pieces: Piece[], position: number): number | null {
  let found: number | null = null
  for (const { programDateTime, start, duration } of pieces) {
    if (programDateTime === null) continue
    if (position < start && found !== null) break
    found = programDateTime + Math.min(Math.max(position - start, 0), duration) * 1000
    if (position < start + duration) break
  }
  return found
}

export function parsePlaylist(text: string): Piece[] {
  const pieces: Piece[] = []
  let at: number | null = null
  let start = 0
  for (const line of text.split('\n')) {
    if (line.startsWith('#EXT-X-PROGRAM-DATE-TIME:')) at = Date.parse(line.slice(25))
    else if (line.startsWith('#EXTINF:')) {
      const duration = Number.parseFloat(line.slice(8))
      pieces.push({ programDateTime: at, start, duration })
      start += duration
    }
  }
  return pieces
}

export interface ReplayEvents {
  onState: (state: ReplayState) => void
  /** Horário real da imagem na tela. */
  onTime: (at: number) => void
  onAudio: (available: boolean) => void
  /** O vídeo parou ou voltou por fora dos botões da tela: tecla do aparelho ou bloqueio do navegador. */
  onPlaying: (playing: boolean) => void
}

const UNSUPPORTED = new Set(['manifestIncompatibleCodecsError', 'bufferAddCodecError', 'bufferIncompatibleCodecsError'])

export class Replay {
  private hls: Hls | null = null
  private details: LevelDetails | null = null
  private own: Piece[] = []
  private state: ReplayState = 'idle'
  private target = 0
  private wanted = false
  private recoveredAt = 0
  /** Cada abertura tem um número: respostas de uma abertura antiga são ignoradas. */
  private opening = 0
  private stopped = false

  constructor(
    private readonly video: HTMLVideoElement,
    private readonly cameraId: string,
    private readonly events: ReplayEvents,
  ) {
    video.addEventListener('timeupdate', this.tell)
    video.addEventListener('seeked', this.tell)
    video.addEventListener('playing', this.ready)
    video.addEventListener('canplay', this.ready)
    video.addEventListener('waiting', this.waiting)
    video.addEventListener('ended', this.next)
    video.addEventListener('error', this.failed)
    video.addEventListener('play', this.played)
    video.addEventListener('pause', this.paused)
  }

  /** Horário real do quadro que está na tela. */
  get now(): number | null {
    if (this.state === 'idle') return null
    return (this.video.readyState >= 2 ? instantOf(this.pieces, this.video.currentTime) : null) ?? this.target
  }

  private get pieces(): Piece[] {
    return this.details?.fragments ?? this.own
  }

  /** Vai para o instante. Continua tocando se já estava, ou começa quando ``play`` é verdadeiro. */
  seek(at: number, play = this.wanted): void {
    this.wanted = play
    this.target = at
    if (this.state === 'unsupported') return
    const { pieces } = this
    const [first, last] = [pieces[0], pieces.at(-1)]
    const loaded =
      first?.programDateTime != null &&
      last?.programDateTime != null &&
      at >= first.programDateTime &&
      at < last.programDateTime + last.duration * 1000
    const position = loaded ? positionOf(pieces, at) : null
    if (position === null || this.state === 'error') {
      void this.open(at, BEFORE_MS, 'empty')
      return
    }
    this.video.currentTime = position
    this.events.onTime(instantOf(pieces, position) ?? at)
    this.resume()
  }

  play(): void {
    this.wanted = true
    if (this.state === 'end' || this.state === 'error') void this.open(this.target, 0, 'end')
    else if (this.state === 'empty') void this.open(this.target, 0, 'empty')
    else this.resume()
  }

  pause(): void {
    this.wanted = false
    this.video.pause()
  }

  setRate(rate: number): void {
    this.video.defaultPlaybackRate = rate
    this.video.playbackRate = rate
    if (this.hls) this.hls.config.maxBufferLength = 30 * Math.max(1, rate)
  }

  stop(): void {
    this.stopped = true
    this.close()
    const { video } = this
    video.removeEventListener('timeupdate', this.tell)
    video.removeEventListener('seeked', this.tell)
    video.removeEventListener('playing', this.ready)
    video.removeEventListener('canplay', this.ready)
    video.removeEventListener('waiting', this.waiting)
    video.removeEventListener('ended', this.next)
    video.removeEventListener('error', this.failed)
    video.removeEventListener('play', this.played)
    video.removeEventListener('pause', this.paused)
    video.removeAttribute('src')
    video.load()
  }

  // -------------------------------------------------------------- abertura

  private close(): void {
    this.opening++
    this.hls?.destroy()
    this.hls = null
    this.details = null
    this.own = []
  }

  /** ``nothing`` é a situação a mostrar se o servidor não tiver imagem no período. */
  private async open(at: number, before: number, nothing: 'empty' | 'end'): Promise<void> {
    const rate = this.video.playbackRate
    this.close()
    const opening = this.opening
    this.change('loading')
    const query = new URLSearchParams({
      camera_id: this.cameraId,
      from: new Date(at - before).toISOString(),
      to: new Date(at + AFTER_MS).toISOString(),
    })
    const url = `/api/v1/recordings/playlist.m3u8?${query}`
    const Library = await import('hls.js').then((file) => file.default, () => null)
    if (this.stopped || opening !== this.opening) return
    if (!Library) this.change('error')
    else if (Library.isSupported()) this.openWithLibrary(Library, url, at, nothing)
    else if (this.video.canPlayType('application/vnd.apple.mpegurl')) await this.openNative(url, at, nothing, opening)
    else this.change('unsupported')
    this.setRate(rate)
  }

  private openWithLibrary(Library: typeof Hls, url: string, at: number, nothing: ReplayState): void {
    const { Events, ErrorTypes } = Library
    const hls = new Library({
      autoStartLoad: false,
      workerPath: workerUrl,
      maxBufferLength: 30,
      maxMaxBufferLength: 300,
      backBufferLength: 90,
      // Trocar de pedaço com um buraco pequeno entre eles não pode travar a imagem.
      maxBufferHole: 0.6,
    })
    this.hls = hls
    hls.on(Events.LEVEL_LOADED, (_, { details }) => {
      const first = this.details === null
      this.details = details
      if (!first) return
      const position = positionOf(details.fragments, at)
      if (position === null) {
        this.change(nothing)
        return
      }
      this.target = instantOf(details.fragments, position) ?? at
      this.events.onTime(this.target)
      hls.startLoad(position)
      this.resume()
    })
    hls.on(Events.BUFFER_CODECS, (_, tracks) => this.events.onAudio(Boolean(tracks.audio)))
    hls.on(Events.ERROR, (_, error) => {
      if (UNSUPPORTED.has(error.details)) {
        this.change('unsupported')
        return
      }
      if (!error.fatal) return
      if (error.response?.code === 404) {
        // A lista não tem nada, ou o trecho foi apagado pela limpeza enquanto era visto.
        const missing = error.frag?.programDateTime
        if (missing != null && error.frag) void this.open(missing + error.frag.duration * 1000, 0, 'end')
        else this.change(nothing)
      } else if (error.type === ErrorTypes.MEDIA_ERROR && Date.now() - this.recoveredAt > 5000) {
        this.recoveredAt = Date.now()
        hls.recoverMediaError()
        this.resume()
      } else this.change('error')
    })
    hls.loadSource(url)
    hls.attachMedia(this.video)
  }

  /** iPhone antigo: o próprio navegador lê a lista. O horário vem da leitura que fazemos dela aqui. */
  private async openNative(url: string, at: number, nothing: ReplayState, opening: number): Promise<void> {
    let response: Response
    try {
      response = await fetch(url, { credentials: 'same-origin' })
    } catch {
      this.change('error')
      return
    }
    const text = response.ok ? await response.text() : ''
    if (this.stopped || opening !== this.opening) return
    const pieces = parsePlaylist(text)
    const position = positionOf(pieces, at)
    if (position === null) {
      this.change(response.ok || response.status === 404 ? nothing : 'error')
      return
    }
    this.own = pieces
    this.target = instantOf(pieces, position) ?? at
    this.events.onTime(this.target)
    this.video.src = url
    this.video.addEventListener('loadedmetadata', () => (this.video.currentTime = position), { once: true })
    this.resume()
  }

  // -------------------------------------------------------------- avisos do vídeo

  private change(state: ReplayState): void {
    if (state === this.state) return
    this.state = state
    this.events.onState(state)
    if (state === 'end' || state === 'empty' || state === 'unsupported') this.follow(false)
  }

  private resume(): void {
    // O navegador pode recusar o início automático. A tela mostra o botão de tocar.
    if (!this.wanted) return
    this.video.play().catch((error: unknown) => {
      if (error instanceof DOMException && error.name === 'NotAllowedError') this.follow(false)
    })
  }

  private follow(playing: boolean): void {
    if (playing === this.wanted) return
    this.wanted = playing
    this.events.onPlaying(playing)
  }

  private readonly played = () => this.follow(true)
  private readonly paused = () => {
    // Trocar de período também pausa o vídeo. Só conta quando ele estava tocando normalmente.
    if (this.state === 'ready' && !this.video.ended && !this.video.seeking) this.follow(false)
  }

  private readonly tell = () => {
    if (this.state !== 'ready' || this.video.seeking) return
    const at = instantOf(this.pieces, this.video.currentTime)
    if (at === null) return
    this.target = at
    this.events.onTime(at)
  }

  private readonly ready = () => {
    if (this.pieces.length && this.state !== 'unsupported') this.change('ready')
  }

  private readonly waiting = () => {
    if (this.state === 'ready') this.change('loading')
  }

  private readonly next = () => {
    const last = this.pieces.at(-1)
    if (last?.programDateTime == null) return
    this.target = last.programDateTime + last.duration * 1000
    void this.open(this.target, 0, 'end')
  }

  private readonly failed = () => {
    if (!this.hls && this.own.length) this.change('error')
  }
}
