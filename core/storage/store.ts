/** Banco local. A mesma interface funciona com IndexedDB ou memória. */
export const TABLES = ['devices', 'states', 'emitters', 'history', 'automations', 'settings', 'codesets', 'learned', 'catalog', 'keys'] as const
export type Table = (typeof TABLES)[number]
export interface Store {
  readonly persistent: boolean
  get<T>(t: Table, id: string): Promise<T | undefined>
  all<T>(t: Table): Promise<T[]>
  put(t: Table, id: string, value: unknown): Promise<void>
  remove(t: Table, id: string): Promise<void>
  clear(t: Table): Promise<void>
}

/** WebView antigo não tem structuredClone; nesse caso guarda a própria referência. */
const copy = <T>(v: T): T => (typeof structuredClone === 'function' ? structuredClone(v) : v)
export class MemoryStore implements Store {
  readonly persistent = false
  private t = new Map<Table, Map<string, unknown>>()
  private of(t: Table) { let m = this.t.get(t); if (!m) this.t.set(t, (m = new Map())); return m }
  async get<T>(t: Table, id: string) { return copy(this.of(t).get(id)) as T | undefined }
  async all<T>(t: Table) { return [...this.of(t).values()].map((v) => copy(v)) as T[] }
  async put(t: Table, id: string, v: unknown) { this.of(t).set(id, copy(v)) }
  async remove(t: Table, id: string) { this.of(t).delete(id) }
  async clear(t: Table) { this.of(t).clear() }
}

class IdbStore implements Store {
  readonly persistent = true
  private db: IDBDatabase
  constructor(db: IDBDatabase) { this.db = db }
  private run<T>(t: Table, mode: IDBTransactionMode, f: (s: IDBObjectStore) => IDBRequest): Promise<T> {
    return new Promise((ok, fail) => {
      const tx = this.db.transaction(t, mode), r = f(tx.objectStore(t))
      // Fecha a gravação já, sem esperar o próximo ciclo: quem mexe e sai logo em seguida não perde a mudança.
      if (mode === 'readwrite') tx.commit?.()
      tx.oncomplete = () => ok(r.result); tx.onerror = tx.onabort = () => fail(tx.error ?? new Error('Falha ao gravar no banco local'))
    })
  }
  get<T>(t: Table, id: string) { return this.run<T | undefined>(t, 'readonly', (s) => s.get(id)) }
  all<T>(t: Table) { return this.run<T[]>(t, 'readonly', (s) => s.getAll()) }
  put(t: Table, id: string, v: unknown) { return this.run<void>(t, 'readwrite', (s) => s.put(v, id)) }
  remove(t: Table, id: string) { return this.run<void>(t, 'readwrite', (s) => s.delete(id)) }
  clear(t: Table) { return this.run<void>(t, 'readwrite', (s) => s.clear()) }
}

export async function openStore(name: string): Promise<Store> {
  try {
    const db = await new Promise<IDBDatabase>((ok, fail) => {
      const r = indexedDB.open(name, 1)
      r.onupgradeneeded = () => { for (const t of TABLES) if (!r.result.objectStoreNames.contains(t)) r.result.createObjectStore(t) }
      r.onsuccess = () => ok(r.result); r.onerror = r.onblocked = () => fail(r.error)
    })
    return new IdbStore(db)
  } catch { return new MemoryStore() }
}
