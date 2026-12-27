/** Copia o build web para dentro do projeto Android. */
import { cpSync, existsSync, rmSync } from 'node:fs'
const from = new URL('../dist/', import.meta.url), to = new URL('../android/app/src/main/assets/www/', import.meta.url)
if (!existsSync(new URL('index.html', from))) throw new Error('Rode "npm run build" antes')
rmSync(to, { recursive: true, force: true })
cpSync(from, to, { recursive: true })
console.log('Interface copiada para android/app/src/main/assets/www')
