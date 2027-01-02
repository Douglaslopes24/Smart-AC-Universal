import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

afterEach(cleanup)

// Peças do navegador que o ambiente de teste não tem.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
}
HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
  this.setAttribute('open', '')
}
HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
  this.removeAttribute('open')
}
// Como no Chrome atual, devolve uma promessa: um efeito que a repassa ao React é um defeito.
window.scrollTo = (() => Promise.resolve()) as unknown as typeof window.scrollTo
window.matchMedia ??= (query) =>
  Object.assign(new EventTarget(), { matches: false, media: query, onchange: null, addListener() {}, removeListener() {} }) as MediaQueryList
Element.prototype.setPointerCapture ??= () => {}
// O navegador de testes não rola a página.
Element.prototype.scrollIntoView ??= () => {}
