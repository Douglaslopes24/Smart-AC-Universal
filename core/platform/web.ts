import { WebVault } from '../security/vault.ts'
import type { Store } from '../storage/store.ts'
import type { Platform } from './types.ts'

/** Navegador comum: só alcança o Home Assistant (WebSocket). Sem rede local, sem infravermelho. */
export const webPlatform = (store: Store): Platform => ({ kind: 'web', label: 'Navegador', socket: (url) => new WebSocket(url) as any, secrets: new WebVault(store) })
