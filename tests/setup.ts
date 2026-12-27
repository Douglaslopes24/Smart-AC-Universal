import { readFileSync } from 'node:fs'
import { Catalog } from '../core/catalog/catalog.ts'
import type { CatalogFile } from '../core/catalog/types.ts'
import { DeviceManager } from '../core/devices/manager.ts'
import { IrEngine } from '../core/ir/engine.ts'
import { WebVault } from '../core/security/vault.ts'
import { VirtualHouse } from '../core/sim/house.ts'
import { MemoryStore } from '../core/storage/store.ts'

const read = (p: string) => JSON.parse(readFileSync(new URL(`../data/${p}`, import.meta.url), 'utf8'))
export const catalogFile = (): CatalogFile => read('catalog.json')
export const readCodeset = async (id: string) => read(`codes/${id}.json`)
let engine: Promise<IrEngine> | null = null
export const ir = () => (engine ??= IrEngine.load())

/** Aplicativo inteiro ligado à casa virtual. */
export async function app() {
  const store = new MemoryStore(), e = await ir(), catalog = new Catalog(catalogFile(), store, readCodeset)
  await catalog.load()
  const house = await VirtualHouse.create(e, catalog, new WebVault(store))
  house.lan.latency = 1
  const m = new DeviceManager({ store, platform: house.platform, catalog, ir: e })
  await m.load()
  const unit = (id: string) => house.units.find((u) => u.spec.id === id)!
  const rm4 = () => m.saveEmitter({ type: 'broadlink', name: 'RM4', host: '192.168.50.31', mac: '24dfa7b10031', devType: 0x649b, canLearn: true })
  const addIr = async (id: string, emitterId: string) => {
    const s = unit(id).spec
    return m.addDevice({ name: s.name, room: s.room, brand: s.brand, model: s.model, layout: 'universal', caps: s.caps, link: { type: 'ir', control: s.control!, emitterId } })
  }
  return { store, catalog, house, m, unit, rm4, addIr, ir: e }
}
export const until = async (f: () => boolean, ms = 4000) => { for (const end = Date.now() + ms; Date.now() < end; ) { if (f()) return; await new Promise((r) => setTimeout(r, 10)) } throw new Error('A condição não aconteceu a tempo') }
