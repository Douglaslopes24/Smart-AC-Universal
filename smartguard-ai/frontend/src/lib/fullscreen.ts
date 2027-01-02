import { useEffect, useState, type RefObject } from 'react'

type AppleVideo = HTMLVideoElement & { webkitEnterFullscreen?: () => void }

/** Tela cheia de um bloco da página. O iPhone só aceita tela cheia no próprio vídeo. */
export function useFullscreen(target: RefObject<HTMLElement | null>, video?: RefObject<HTMLVideoElement | null>) {
  const [active, setActive] = useState(false)
  useEffect(() => {
    const update = () => setActive(document.fullscreenElement !== null && document.fullscreenElement === target.current)
    document.addEventListener('fullscreenchange', update)
    return () => document.removeEventListener('fullscreenchange', update)
  }, [target])
  const apple = typeof HTMLVideoElement !== 'undefined' && 'webkitEnterFullscreen' in HTMLVideoElement.prototype
  return {
    active,
    supported: document.fullscreenEnabled || (Boolean(video) && apple),
    toggle: () => {
      if (document.fullscreenElement) void document.exitFullscreen()
      else if (document.fullscreenEnabled) void target.current?.requestFullscreen().catch(() => undefined)
      else (video?.current as AppleVideo | null | undefined)?.webkitEnterFullscreen?.()
    },
  }
}
