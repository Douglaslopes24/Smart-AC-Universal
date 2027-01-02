/** Nome de arquivo sem acentos e com a hora, para quem junta várias fotos. */
export function photoName(name: string, at: number): string {
  const plain = name.normalize('NFD').replace(/[^\w\s-]/g, '').trim().replace(/\s+/g, '-').toLowerCase()
  const stamp = new Date(at).toLocaleString('sv').replace(' ', '_').replaceAll(':', '-')
  return `${plain || 'camera'}_${stamp}.jpg`
}

/** Baixa o quadro que está na tela. Devolve falso quando ainda não há imagem. */
export function takePhoto(video: HTMLVideoElement | null, name: string, at = Date.now()): boolean {
  if (!video?.videoWidth) return false
  const canvas = document.createElement('canvas')
  canvas.width = video.videoWidth
  canvas.height = video.videoHeight
  canvas.getContext('2d')?.drawImage(video, 0, 0)
  canvas.toBlob(
    (blob) => {
      if (!blob) return
      const link = document.createElement('a')
      link.href = URL.createObjectURL(blob)
      link.download = photoName(name, at)
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000)
    },
    'image/jpeg',
    0.92,
  )
  return true
}
