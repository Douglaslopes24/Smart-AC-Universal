import { lazy, type ComponentType } from 'react'

const KEY = 'sg-recarregou'
const AGAIN_MS = 30_000
const WAIT_MS = 2_000

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))
const reachable = () => fetch('/', { method: 'HEAD', cache: 'no-store' }).then((answer) => answer.ok, () => false)

/**
 * O arquivo de uma página não chegou: a rede falhou por um instante, ou o servidor foi atualizado e o arquivo mudou de
 * nome. Abrir o painel de novo resolve os dois casos. Espera o servidor responder antes, porque recarregar sem rede
 * deixaria na tela o erro do navegador, e um monitor de parede não tem quem o tire de lá.
 */
async function startOver() {
  // Já tentou há pouco e não resolveu: a pessoa precisa saber.
  if (Date.now() - Number(sessionStorage.getItem(KEY)) < AGAIN_MS) return
  while (!(await reachable())) await pause(WAIT_MS)
  sessionStorage.setItem(KEY, String(Date.now()))
  location.reload()
  await new Promise(() => {})
}

/** Uma página do painel, baixada na primeira vez que alguém a abre. */
export const page = <K extends string>(load: () => Promise<Record<K, ComponentType>>, name: K) =>
  lazy(async () => {
    try {
      return { default: (await load())[name] }
    } catch (cause) {
      await startOver()
      throw new Error('Um arquivo do painel não chegou. Confira a rede e toque em Recarregar.', { cause })
    }
  })
