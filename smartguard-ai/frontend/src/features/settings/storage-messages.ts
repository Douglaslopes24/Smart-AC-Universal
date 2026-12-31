import type { StorageStatus } from '@/lib/types'

export const storageMessages: Record<NonNullable<StorageStatus['code']>, { title: string; text: string }> = {
  stopped: {
    title: 'A gravação parou: o disco está cheio',
    text: 'Libere espaço no servidor ou coloque um disco maior. A gravação volta sozinha quando houver folga.',
  },
  full: {
    title: 'O disco está cheio',
    text: 'Não há gravação antiga que possa ser apagada. Libere trechos protegidos ou apague outros arquivos do servidor.',
  },
  recycling: {
    title: 'O disco chegou ao limite',
    text: 'As gravações mais antigas são apagadas antes do prazo. Diminua o prazo, a qualidade ou use um disco maior.',
  },
  filling: { title: 'O disco está enchendo', text: 'Ao chegar ao limite, as gravações mais antigas são apagadas antes do prazo.' },
}
