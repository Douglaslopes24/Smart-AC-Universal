import type { ComponentChildren } from 'preact'
import { useEffect, useLayoutEffect, useRef, useState } from 'preact/hooks'
import { hasAndroid, on } from '../../core/platform/android.ts'
import { toasts } from '../app.ts'
import { Icon, type IconName } from './icons.tsx'

export function Sheet({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ComponentChildren; wide?: boolean }) {
  const r = useRef<HTMLDialogElement>(null), close = useRef(onClose); close.current = onClose
  // No Android, o gesto de voltar chega pela ponte: com o painel aberto, só fecha o painel.
  useLayoutEffect(() => (hasAndroid() ? on('back', () => close.current()) : undefined), [])
  useEffect(() => { const d = r.current!; if (!d.open) d.showModal(); return () => d.close() }, [])
  return (
    <dialog ref={r} class={`sheet ${wide ? 'wide' : ''}`} aria-label={title} onCancel={(e) => { e.preventDefault(); onClose() }} onClick={(e) => { if (e.target === r.current) onClose() }}>
      <div class="sheet-in">
        <header><h2>{title}</h2><button class="ic" aria-label="Fechar" onClick={onClose}><Icon n="close" /></button></header>
        {children}
      </div>
    </dialog>
  )
}
export const Switch = ({ on, onChange, label, disabled }: { on: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) => (
  <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} class="switch" onClick={() => onChange(!on)}><i /></button>
)
export const Row = ({ title, note, children, icon }: { title: ComponentChildren; note?: ComponentChildren; children?: ComponentChildren; icon?: IconName }) => (
  <div class="row">{icon && <Icon n={icon} />}<div class="row-t"><b>{title}</b>{note && <small>{note}</small>}</div>{children}</div>
)
export const Go = ({ title, note, icon, onClick, href, end }: { title: ComponentChildren; note?: ComponentChildren; icon?: IconName; onClick?: () => void; href?: string; end?: ComponentChildren }) => {
  const inside = <>{icon && <Icon n={icon} />}<span class="row-t"><b>{title}</b>{note && <small>{note}</small>}</span>{end ?? <Icon n="next" size={20} class="dim" />}</>
  return href ? <a class="row go" href={href}>{inside}</a> : <button type="button" class="row go" onClick={onClick}>{inside}</button>
}
export function Segmented<T extends string>({ options, value, onChange, label }: { options: { id: T; text: string; icon?: IconName }[]; value: T; onChange: (v: T) => void; label: string }) {
  return <div class="seg" role="radiogroup" aria-label={label}>{options.map((o) => <button type="button" role="radio" aria-checked={o.id === value} onClick={() => onChange(o.id)}>{o.icon && <Icon n={o.icon} size={20} />}<span>{o.text}</span></button>)}</div>
}
export const Field = ({ label, note, children }: { label: string; note?: ComponentChildren; children: ComponentChildren }) => <label class="field"><span>{label}</span>{children}{note && <small>{note}</small>}</label>
export function Toasts() {
  return <div class="toasts" role="status" aria-live="polite">{toasts.value.map((t) => <div key={t.id} class={`toast ${t.tone}`}><Icon n={t.tone === 'error' ? 'alert' : 'check'} size={20} /><span>{t.text}</span>{t.action && <button onClick={() => { t.action!.run(); toasts.value = toasts.value.filter((x) => x.id !== t.id) }}>{t.action.label}</button>}</div>)}</div>
}
/** Confirmação dentro da página: o primeiro toque arma, o segundo executa. */
export function Sure({ children, ask, onYes, class: c = 'btn danger' }: { children: ComponentChildren; ask: string; onYes: () => void; class?: string }) {
  const [armed, set] = useState(false)
  useEffect(() => { if (!armed) return; const t = setTimeout(() => set(false), 4000); return () => clearTimeout(t) }, [armed])
  return <button type="button" class={`${c} ${armed ? 'armed' : ''}`} onClick={() => { if (armed) { set(false); onYes() } else set(true) }}>{armed ? ask : children}</button>
}
export const Page = ({ title, back, action, children, class: c = '' }: { title: string; back?: string; action?: ComponentChildren; children: ComponentChildren; class?: string }) => (
  <main class={`page ${c}`}><header class={`top ${back ? 'sub' : ''}`}>{back && <a class="ic" href={`#${back}`} aria-label="Voltar"><Icon n="back" /></a>}<h1>{title}</h1>{action ?? (back && <i />)}</header>{children}</main>
)
export const ago = (t: number | null) => { if (!t) return 'nunca'; const s = Math.round((Date.now() - t) / 1000); return s < 45 ? 'agora' : s < 3600 ? `há ${Math.max(1, Math.round(s / 60))} min` : s < 86400 ? `há ${Math.round(s / 3600)} h` : `há ${Math.round(s / 86400)} d` }
export const when = (t: number) => { const d = new Date(t), n = new Date(), day = new Date(n.getFullYear(), n.getMonth(), n.getDate()).getTime(), hm = d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' }); const k = Math.floor((new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime() - day) / 86400000 + 0.5); return k === 0 ? `hoje às ${hm}` : k === 1 ? `amanhã às ${hm}` : k === -1 ? `ontem às ${hm}` : `${d.toLocaleDateString('pt-BR', { weekday: 'short', day: '2-digit', month: '2-digit' })} às ${hm}` }
