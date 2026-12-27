import { CommError, sleep, type Datagram, type HttpRequest, type HttpResponse, type NetworkInfo, type SocketLike, type Udp, type UdpSocket } from '../platform/types.ts'

export type Reply = (data: Uint8Array) => void
export interface Host {
  ip: string
  online: () => boolean
  /** Portas UDP atendidas; `group` recebe também pedidos multicast. */
  udp?: Record<number, (data: Uint8Array, reply: Reply) => void | Promise<void>>
  group?: string
  http?: (r: HttpRequest, path: string, params: URLSearchParams) => HttpResponse | Promise<HttpResponse>
  socket?: (peer: { send(o: unknown): void; close(): void }) => { message(o: any): void; closed(): void }
}

/** Rede local virtual: entrega pacotes entre o aplicativo e os aparelhos simulados, com atraso. */
export class VirtualLan implements Udp {
  readonly hosts = new Map<string, Host>()
  latency = 25
  private sockets = new Set<() => void>()
  /** Pacotes trocados, para o painel do simulador. */
  packets = 0
  add(h: Host) { this.hosts.set(h.ip, h); return h }
  async network(): Promise<NetworkInfo> { return { ssid: 'Casa virtual', address: '192.168.50.20', broadcast: '192.168.50.255' } }
  async open(): Promise<UdpSocket> {
    let cb: ((m: Datagram) => void) | null = null, open = true
    return {
      onMessage: (f) => { cb = f }, close: () => { open = false },
      send: async (data, host, port) => {
        this.packets++
        const copy = data.slice()
        const to = [...this.hosts.values()].filter((h) => h.ip === host || (h.udp?.[port] && (host === '192.168.50.255' || host === '255.255.255.255' || host === h.group)))
        await sleep(this.latency)
        for (const h of to) if (h.online() && h.udp?.[port]) void h.udp[port](copy, (r) => { setTimeout(() => { if (open && cb) { this.packets++; cb({ data: r, host: h.ip, port }) } }, this.latency) })
      },
    }
  }
  http = async (r: HttpRequest): Promise<HttpResponse> => {
    const u = new URL(r.url), h = this.hosts.get(u.hostname)
    this.packets++
    await sleep(this.latency)
    if (!h?.http || !h.online()) { await sleep(Math.min(700, r.timeoutMs ?? 700)); throw new CommError('timeout', `${u.hostname} não respondeu`) }
    const res = await h.http(r, u.pathname, u.searchParams)
    await sleep(this.latency)
    return res
  }
  socket = (url: string): SocketLike => {
    const u = new URL(url), h = this.hosts.get(u.hostname) ?? [...this.hosts.values()].find((x) => x.socket && u.hostname === 'homeassistant.local'), lat = this.latency
    let side: ReturnType<NonNullable<Host['socket']>> | null = null, dead = false
    const s: SocketLike = {
      onopen: null, onmessage: null, onclose: null, onerror: null,
      send: (d) => { if (!dead) setTimeout(() => { if (!dead) side?.message(JSON.parse(d)) }, lat) },
      close: () => { if (dead) return; dead = true; side?.closed(); this.sockets.delete(drop); setTimeout(() => s.onclose?.(), 0) },
    }
    const drop = () => s.close()
    setTimeout(() => {
      if (dead) return
      if (!h?.socket || !h.online()) { s.onerror?.(); s.close(); return }
      this.sockets.add(drop)
      s.onopen?.()
      side = h.socket({ send: (o) => { this.packets++; setTimeout(() => { if (!dead) s.onmessage?.({ data: JSON.stringify(o) }) }, lat) }, close: () => s.close() })
    }, lat)
    return s
  }
  /** Derruba as conexões abertas (queda do Home Assistant). */
  dropSockets() { for (const d of [...this.sockets]) d() }
}
