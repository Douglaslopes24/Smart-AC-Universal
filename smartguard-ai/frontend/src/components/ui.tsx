import { CircleAlert, CircleCheck, Info, LoaderCircle, OctagonAlert, TriangleAlert, X, type LucideIcon } from 'lucide-react'
import {
  createContext,
  use,
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type TextareaHTMLAttributes,
  type SelectHTMLAttributes,
} from 'react'
import { cx } from '@/lib/cx'

// ---------------------------------------------------------------- botões

const variants = {
  primary: 'bg-lens text-lens-ink hover:brightness-110',
  secondary: 'bg-raised text-ink border border-line hover:border-faint',
  ghost: 'text-soft hover:text-ink hover:bg-raised',
  danger: 'bg-critical-fill text-white hover:brightness-110',
} as const

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: keyof typeof variants
  busy?: boolean
  icon?: LucideIcon
  small?: boolean
}

export function Button({ variant = 'secondary', busy, icon: Icon, small, className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      type="button"
      {...rest}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={cx(
        'inline-flex shrink-0 items-center justify-center gap-2 rounded-field font-semibold transition disabled:opacity-55',
        small ? 'min-h-9 px-3 text-sm' : 'min-h-11 px-4 text-[0.95rem]',
        variants[variant],
        className,
      )}
    >
      {busy ? <LoaderCircle aria-hidden className="size-4 animate-spin" /> : Icon && <Icon aria-hidden className="size-4" />}
      {children}
    </button>
  )
}

export function IconButton({
  label,
  icon: Icon,
  className,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { label: string; icon: LucideIcon }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      {...rest}
      className={cx(
        'inline-grid size-11 shrink-0 place-items-center rounded-field text-soft transition hover:bg-raised hover:text-ink disabled:opacity-50',
        className,
      )}
    >
      <Icon aria-hidden className="size-5" />
    </button>
  )
}

// ---------------------------------------------------------------- campos

export const control =
  'w-full min-h-11 rounded-field border bg-deep px-3 text-base text-ink placeholder:text-faint transition-colors focus:border-lens focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-0'

interface FieldProps {
  label: string
  hint?: ReactNode
  error?: string
  className?: string
}

export function FieldShell({
  label,
  hint,
  error,
  className,
  children,
}: FieldProps & { children: (ids: { id: string; describedBy: string | undefined; invalid: boolean }) => ReactNode }) {
  const id = useId()
  const message = error ?? hint
  return (
    <div className={cx('grid content-start gap-1.5', className)}>
      <label htmlFor={id} className="text-sm font-medium text-ink">
        {label}
      </label>
      {children({ id, describedBy: message ? `${id}-m` : undefined, invalid: Boolean(error) })}
      {message && (
        <p id={`${id}-m`} className={cx('text-sm', error ? 'text-critical' : 'text-soft')}>
          {message}
        </p>
      )}
    </div>
  )
}

export function TextField({ label, hint, error, className, ...rest }: FieldProps & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <FieldShell {...{ label, hint, error, className }}>
      {({ id, describedBy, invalid }) => (
        <input
          id={id}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          className={cx(control, invalid ? 'border-critical' : 'border-line')}
          {...rest}
        />
      )}
    </FieldShell>
  )
}

export function TextAreaField({ label, hint, error, className, ...rest }: FieldProps & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <FieldShell {...{ label, hint, error, className }}>
      {({ id, describedBy, invalid }) => (
        <textarea
          id={id}
          rows={2}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          className={cx(control, 'min-h-20 py-2.5', invalid ? 'border-critical' : 'border-line')}
          {...rest}
        />
      )}
    </FieldShell>
  )
}

export function SelectField({
  label,
  hint,
  error,
  className,
  children,
  ...rest
}: FieldProps & SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <FieldShell {...{ label, hint, error, className }}>
      {({ id, describedBy, invalid }) => (
        <select
          id={id}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          className={cx(control, 'pr-8', invalid ? 'border-critical' : 'border-line')}
          {...rest}
        >
          {children}
        </select>
      )}
    </FieldShell>
  )
}

export function Checkbox({ label, hint, ...rest }: { label: string; hint?: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className={cx('flex min-h-11 cursor-pointer gap-3 text-[0.95rem]', hint ? 'items-start py-2' : 'items-center')}>
      <input type="checkbox" className="size-5 shrink-0 accent-lens" {...rest} />
      <span>
        {label}
        {hint && <span className="block text-sm text-soft">{hint}</span>}
      </span>
    </label>
  )
}

/** Uma opção entre poucas, com a explicação de cada uma à vista. */
export function Choices<T extends string>({
  legend,
  value,
  onChange,
  items,
  stacked,
}: {
  legend: string
  value: T
  onChange: (value: T) => void
  items: { value: T; label: string; hint?: string }[]
  /** Uma embaixo da outra, para colunas estreitas. */
  stacked?: boolean
}) {
  const name = useId()
  return (
    <fieldset className={cx('grid gap-2', !stacked && 'sm:grid-cols-3')}>
      <legend className="mb-1.5 text-sm font-medium">{legend}</legend>
      {items.map((item) => (
        <label
          key={item.value}
          className={cx(
            'flex cursor-pointer items-start gap-3 rounded-field border p-3',
            value === item.value ? 'border-lens bg-lens-wash' : 'border-line hover:border-faint',
          )}
        >
          <input
            type="radio"
            name={name}
            checked={value === item.value}
            onChange={() => onChange(item.value)}
            className="mt-0.5 size-5 shrink-0 accent-lens"
          />
          <span>
            <span className="font-medium">{item.label}</span>
            {item.hint && <span className="block text-sm text-soft">{item.hint}</span>}
          </span>
        </label>
      ))}
    </fieldset>
  )
}

export function Switch({
  label,
  hint,
  checked,
  onChange,
  disabled,
  quiet,
}: {
  label: string
  hint?: string
  checked: boolean
  onChange: (value: boolean) => void
  disabled?: boolean
  /** Sem o texto à vista, quando a linha em que ele está já diz do que se trata. */
  quiet?: boolean
}) {
  const id = useId()
  return (
    <div className="flex min-h-11 items-center justify-between gap-4">
      <span id={id} className={quiet ? 'sr-only' : 'text-[0.95rem]'}>
        {label}
        {hint && <span className="block text-sm text-soft">{hint}</span>}
      </span>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-labelledby={id}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cx(
          'relative h-7 w-12 shrink-0 rounded-full border transition-colors disabled:opacity-50',
          checked ? 'border-lens bg-lens' : 'border-faint bg-deep',
        )}
      >
        <span
          className={cx(
            'absolute top-1/2 size-5 -translate-y-1/2 rounded-full transition-[left]',
            checked ? 'left-[1.45rem] bg-lens-ink' : 'left-0.5 bg-soft',
          )}
        />
      </button>
    </div>
  )
}

// ---------------------------------------------------------------- blocos

export function Panel({
  title,
  spoken,
  description,
  actions,
  className,
  children,
}: {
  title?: string
  /** Título só para quem ouve a página, quando na tela ele repetiria o da própria página. */
  spoken?: string
  description?: ReactNode
  actions?: ReactNode
  className?: string
  children: ReactNode
}) {
  return (
    <section className={cx('min-w-0 rounded-card border border-line bg-panel p-4 sm:p-5', className)}>
      {spoken && <h2 className="sr-only">{spoken}</h2>}
      {(title || actions) && (
        <header className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div>
            {title && <h2 className="text-lg font-semibold">{title}</h2>}
            {description && <p className="mt-0.5 max-w-prose text-sm text-soft">{description}</p>}
          </div>
          {actions}
        </header>
      )}
      {children}
    </section>
  )
}

export function PageHeader({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-2xl font-bold tracking-tight sm:text-[1.75rem]">{title}</h1>
        {description && <p className="mt-1 max-w-prose text-soft">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </header>
  )
}

export type Tone = 'ok' | 'info' | 'attention' | 'suspect' | 'critical' | 'neutral'
export const toneText: Record<Tone, string> = {
  ok: 'text-ok',
  info: 'text-info',
  attention: 'text-attention',
  suspect: 'text-suspect',
  critical: 'text-critical',
  neutral: 'text-soft',
}
export const toneIcon: Record<Tone, LucideIcon> = {
  ok: CircleCheck,
  info: Info,
  attention: TriangleAlert,
  suspect: CircleAlert,
  critical: OctagonAlert,
  neutral: Info,
}

/** Estado sempre com ícone e palavra, nunca só com cor. */
export function Status({ tone, icon, children, className }: { tone: Tone; icon?: LucideIcon; children: ReactNode; className?: string }) {
  const Icon = icon ?? toneIcon[tone]
  return (
    <span className={cx('inline-flex items-center gap-1.5 text-sm font-medium whitespace-nowrap', className)}>
      <Icon aria-hidden className={cx('size-4 shrink-0', toneText[tone])} />
      {children}
    </span>
  )
}

export function Notice({ tone, title, children, action }: { tone: Tone; title: string; children?: ReactNode; action?: ReactNode }) {
  const Icon = toneIcon[tone]
  return (
    <div
      role={tone === 'critical' ? 'alert' : 'status'}
      className={cx(
        'flex flex-wrap items-start gap-x-3 gap-y-2 rounded-card border p-4',
        tone === 'critical' ? 'border-critical-fill bg-critical-wash' : 'border-line bg-panel',
      )}
    >
      <Icon aria-hidden className={cx('mt-0.5 size-5 shrink-0', toneText[tone])} />
      <div className="min-w-0 flex-1 basis-56">
        <p className="font-semibold">{title}</p>
        {children && <div className="mt-0.5 max-w-prose text-sm text-soft">{children}</div>}
      </div>
      {action}
    </div>
  )
}

export function Empty({ icon: Icon, title, children, action }: { icon: LucideIcon; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="grid justify-items-center gap-2 px-4 py-10 text-center">
      <Icon aria-hidden className="size-8 text-faint" strokeWidth={1.5} />
      <p className="font-semibold">{title}</p>
      {children && <p className="max-w-md text-sm text-balance text-soft">{children}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}

export function Loading({ label = 'Carregando' }: { label?: string }) {
  return (
    <div role="status" className="flex items-center justify-center gap-2 py-10 text-soft">
      <LoaderCircle aria-hidden className="size-5 animate-spin" />
      {label}
    </div>
  )
}

export function LoadError({ error, retry }: { error: Error; retry: () => void }) {
  return (
    <Notice
      tone="critical"
      title="Não foi possível carregar"
      action={
        <Button small onClick={retry}>
          Tentar de novo
        </Button>
      }
    >
      {error.message}
    </Notice>
  )
}

export function Tabs<T extends string>({
  label,
  value,
  onChange,
  items,
}: {
  label: string
  value: T
  onChange: (value: T) => void
  items: { value: T; label: string; icon?: LucideIcon }[]
}) {
  const refs = useRef(new Map<T, HTMLButtonElement>())
  const move = (step: number) => {
    const index = items.findIndex((item) => item.value === value)
    const next = items[(index + step + items.length) % items.length]
    if (next) {
      onChange(next.value)
      refs.current.get(next.value)?.focus()
    }
  }
  return (
    <div
      role="tablist"
      aria-label={label}
      className="mb-5 flex gap-1 overflow-x-auto border-b border-line [scrollbar-width:none]"
      onKeyDown={(event) => {
        if (event.key === 'ArrowRight') move(1)
        if (event.key === 'ArrowLeft') move(-1)
      }}
    >
      {items.map(({ value: item, label: text, icon: Icon }) => (
        <button
          key={item}
          ref={(node) => {
            if (node) refs.current.set(item, node)
            else refs.current.delete(item)
          }}
          type="button"
          role="tab"
          aria-selected={item === value}
          tabIndex={item === value ? 0 : -1}
          onClick={() => onChange(item)}
          className={cx(
            '-mb-px flex min-h-11 items-center gap-2 border-b-2 px-3 text-[0.95rem] font-medium whitespace-nowrap transition-colors',
            item === value ? 'border-lens text-ink' : 'border-transparent text-soft hover:text-ink',
          )}
        >
          {Icon && <Icon aria-hidden className="size-4" />}
          {text}
        </button>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------- janela

export function Dialog({
  open,
  onClose,
  title,
  description,
  children,
  wide,
}: {
  open: boolean
  onClose: () => void
  title: string
  description?: ReactNode
  children: ReactNode
  wide?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useEffect(() => {
    const node = ref.current
    if (!node) return
    if (open && !node.open) node.showModal()
    if (!open && node.open) node.close()
  }, [open])
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(event) => {
        // Esc em uma janela aberta de dentro desta fecha só a de cima.
        if (event.target !== ref.current) return
        event.preventDefault()
        onClose()
      }}
      onPointerDown={(event) => {
        if (event.target === ref.current) onClose()
      }}
      className={cx(
        'max-h-[calc(100dvh-1.5rem)] w-[calc(100vw-1.5rem)] overflow-auto overscroll-contain rounded-card border border-line bg-panel p-0 text-ink shadow-2xl',
        wide ? 'max-w-3xl' : 'max-w-lg',
      )}
    >
      {open && (
        <div className="p-5">
          <header className="mb-4 flex items-start justify-between gap-3">
            <div>
              <h2 id={titleId} className="text-xl font-semibold">
                {title}
              </h2>
              {description && <p className="mt-1 text-sm text-soft">{description}</p>}
            </div>
            <IconButton label="Fechar" icon={X} onClick={onClose} className="-mt-2 -mr-2" />
          </header>
          {children}
        </div>
      )}
    </dialog>
  )
}

export function DialogActions({ children }: { children: ReactNode }) {
  return <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">{children}</div>
}

interface Question {
  title: string
  body?: ReactNode
  confirm: string
  danger?: boolean
}

const ConfirmContext = createContext<((question: Question) => Promise<boolean>) | null>(null)

/** Pergunta antes de ações que não podem ser desfeitas. */
export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [question, setQuestion] = useState<Question | null>(null)
  const answer = useRef<((value: boolean) => void) | null>(null)
  const ask = useCallback(
    (next: Question) =>
      new Promise<boolean>((resolve) => {
        answer.current = resolve
        setQuestion(next)
      }),
    [],
  )
  const reply = (value: boolean) => {
    answer.current?.(value)
    answer.current = null
    setQuestion(null)
  }
  return (
    <ConfirmContext value={ask}>
      {children}
      <Dialog open={question !== null} onClose={() => reply(false)} title={question?.title ?? ''}>
        {question?.body && <div className="text-soft">{question.body}</div>}
        <DialogActions>
          <Button onClick={() => reply(false)}>Cancelar</Button>
          <Button variant={question?.danger ? 'danger' : 'primary'} onClick={() => reply(true)}>
            {question?.confirm}
          </Button>
        </DialogActions>
      </Dialog>
    </ConfirmContext>
  )
}

export function useConfirm() {
  const value = use(ConfirmContext)
  if (!value) throw new Error('useConfirm fora de ConfirmProvider')
  return value
}

// ---------------------------------------------------------------- mensagens

interface Toast {
  id: number
  tone: Tone
  text: string
}

const ToastContext = createContext<((text: string, tone?: Tone) => void) | null>(null)

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([])
  const counter = useRef(0)
  const dismiss = useCallback((id: number) => setToasts((list) => list.filter((toast) => toast.id !== id)), [])
  const show = useCallback(
    (text: string, tone: Tone = 'ok') => {
      const id = ++counter.current
      // A mesma mensagem de novo toma o lugar da anterior.
      setToasts((list) => [...list.filter((toast) => toast.text !== text).slice(-2), { id, tone, text }])
      setTimeout(() => dismiss(id), tone === 'critical' ? 9000 : 4500)
    },
    [dismiss],
  )
  return (
    <ToastContext value={show}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed inset-x-3 bottom-[calc(5.25rem+var(--strip,0rem)+env(safe-area-inset-bottom))] z-50 grid justify-items-center gap-2 lg:inset-x-auto lg:right-5 lg:bottom-5"
      >
        {toasts.map(({ id, tone, text }) => {
          const Icon = toneIcon[tone]
          return (
            <div
              key={id}
              className="pointer-events-auto flex w-full max-w-md items-start gap-3 rounded-card border border-line bg-raised py-1 pr-1 pl-4 shadow-xl"
            >
              <Icon aria-hidden className={cx('mt-2.5 size-5 shrink-0', toneText[tone])} />
              <p className="flex-1 py-2.5 text-[0.95rem]">{text}</p>
              <IconButton label="Dispensar" icon={X} onClick={() => dismiss(id)} className="size-10" />
            </div>
          )
        })}
      </div>
    </ToastContext>
  )
}

export function useToast() {
  const value = use(ToastContext)
  if (!value) throw new Error('useToast fora de ToastProvider')
  return useMemo(() => value, [value])
}
