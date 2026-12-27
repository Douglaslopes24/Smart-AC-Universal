import type { SecretStore } from '../platform/types.ts'
import type { Store } from '../storage/store.ts'
import { fromBase64, toBase64 } from '../ir/pulses.ts'

/**
 * Cofre do navegador: AES-GCM com chave não extraível. No Android o cofre usa o Keystore do sistema.
 * O texto puro nunca é gravado; se não houver criptografia, o segredo fica só na memória.
 */
export class WebVault implements SecretStore {
  readonly level: string
  private store: Store
  private key: Promise<CryptoKey> | null = null
  private memory = new Map<string, string>()
  private crypto = globalThis.crypto?.subtle
  constructor(store: Store) {
    this.store = store
    this.level = this.crypto && store.persistent ? 'Criptografado neste navegador (AES-GCM)' : 'Somente na memória; some ao fechar'
  }
  private master() {
    return (this.key ??= (async () => {
      const old = await this.store.get<CryptoKey>('keys', 'master')
      if (old) return old
      const k = await this.crypto.generateKey({ name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt'])
      await this.store.put('keys', 'master', k)
      return k
    })())
  }
  async set(name: string, value: string) {
    if (!this.crypto || !this.store.persistent) { this.memory.set(name, value); return }
    const iv = crypto.getRandomValues(new Uint8Array(12))
    const data = new Uint8Array(await this.crypto.encrypt({ name: 'AES-GCM', iv, additionalData: new TextEncoder().encode(name) }, await this.master(), new TextEncoder().encode(value)))
    await this.store.put('keys', `s:${name}`, { iv: toBase64(iv), data: toBase64(data) })
  }
  async get(name: string) {
    if (this.memory.has(name)) return this.memory.get(name)!
    const r = await this.store.get<{ iv: string; data: string }>('keys', `s:${name}`)
    if (!r || !this.crypto) return null
    try {
      return new TextDecoder().decode(await this.crypto.decrypt({ name: 'AES-GCM', iv: fromBase64(r.iv), additionalData: new TextEncoder().encode(name) }, await this.master(), fromBase64(r.data)))
    } catch { return null }
  }
  async remove(name: string) { this.memory.delete(name); await this.store.remove('keys', `s:${name}`) }
}

/** Remove credenciais de mensagens de erro antes de mostrar ou registrar. */
export const redact = (s: string) =>
  s.replace(/eyJ[\w-]+\.[\w-]+\.[\w-]+/g, '•••').replace(/((?:password|token|access_token|senha)["']?\s*[=:]\s*["']?)[^&\s"',}]+/gi, '$1•••')
