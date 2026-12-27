import { CommError, type Datagram, type Udp } from '../platform/types.ts'

/** Pergunta e resposta por UDP, com repetição. `match` devolve o resultado ou undefined para ignorar o pacote. */
export async function udpRequest<T>(udp: Udp, data: Uint8Array, host: string, port: number,
  match: (m: Datagram) => T | undefined, opt: { timeoutMs?: number; retryMs?: number } = {}): Promise<T> {
  const { timeoutMs = 4000, retryMs = 1000 } = opt
  const sock = await udp.open()
  let retry: any, limit: any
  try {
    return await new Promise<T>((resolve, reject) => {
      sock.onMessage((m) => {
        try { const r = match(m); if (r !== undefined) resolve(r) } catch (e) { reject(e) }
      })
      const send = () => sock.send(data, host, port).catch(reject)
      send()
      retry = setInterval(send, retryMs)
      limit = setTimeout(() => reject(new CommError('timeout', `${host} não respondeu`)), timeoutMs)
    })
  } finally { clearInterval(retry); clearTimeout(limit); sock.close() }
}
