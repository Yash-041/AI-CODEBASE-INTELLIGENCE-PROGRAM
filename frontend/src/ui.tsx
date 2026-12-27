import { Check, ChevronDown, CircleAlert, Copy, type LucideIcon } from 'lucide-react'
import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { count } from './format'

/** A window over the page. The browser keeps the focus inside and closes it on Escape. */
export function Dialog({ open, onClose, title, className = '', hideTitle, children }: {
  open: boolean
  onClose: () => void
  title: string
  className?: string
  hideTitle?: boolean
  children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const heading = useId()
  useEffect(() => {
    if (open && !ref.current!.open) ref.current!.showModal()
    if (!open && ref.current!.open) ref.current!.close()
  }, [open])
  return (
    <dialog
      ref={ref} className={`dialog ${className}`} aria-labelledby={heading}
      onClose={onClose}
      onClick={(event) => {
        if (event.target === ref.current) onClose() // the backdrop
      }}
    >
      <div className="dialog-body">
        <h2 id={heading} className={hideTitle ? 'sr-only' : ''}>{title}</h2>
        {open && children}
      </div>
    </dialog>
  )
}

/** A button that opens a small panel under itself. */
export function Menu({ label, trigger, align = 'start', className = '', chevron = true, children }: {
  label: string
  trigger: ReactNode
  chevron?: boolean
  align?: 'start' | 'end'
  className?: string
  children: (close: () => void) => ReactNode
}) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open) return
    const outside = (event: PointerEvent) => {
      if (!box.current!.contains(event.target as Element)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [open])
  return (
    <div
      ref={box} className={`menu ${className}`}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && open) {
          setOpen(false)
          button.current!.focus()
        }
      }}
    >
      <button ref={button} className="menu-button" aria-label={label} aria-expanded={open} onClick={() => setOpen(!open)}>
        {trigger}
        {chevron && <ChevronDown className="chevron" aria-hidden="true" />}
      </button>
      <div className="menu-panel" data-open={open} data-align={align} inert={!open}>
        {children(() => setOpen(false))}
      </div>
    </div>
  )
}

/** A choice between a few views. The mark slides to the chosen one. */
export function Tabs<T extends string>({ label, items, value, onChange }: {
  label: string
  items: { value: T; text: ReactNode }[]
  value: T
  onChange: (value: T) => void
}) {
  const bar = useRef<HTMLDivElement>(null)
  const pill = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    const place = (animate: boolean) => {
      const active = bar.current?.querySelector<HTMLElement>('[aria-pressed="true"]')
      if (!active || !pill.current) return
      pill.current.style.transition = animate ? '' : 'none'
      pill.current.style.transform = `translateX(${active.offsetLeft}px)`
      pill.current.style.width = `${active.offsetWidth}px`
    }
    place(pill.current!.style.width !== '')
    const observer = new ResizeObserver(() => place(false))
    observer.observe(bar.current!)
    return () => observer.disconnect()
  }, [value])
  return (
    <div className="tabs" role="group" aria-label={label} ref={bar}>
      <span className="tabs-pill" ref={pill} aria-hidden="true" />
      {items.map((item) => (
        <button key={item.value} aria-pressed={item.value === value} onClick={() => onChange(item.value)}>
          {item.text}
        </button>
      ))}
    </div>
  )
}

export function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(false), 1500)
    return () => clearTimeout(timer)
  }, [copied])
  return (
    <button
      className="icon-button copy" aria-label={copied ? 'Copied' : label} data-tip={copied ? 'Copied' : label}
      data-copied={copied}
      onClick={() => navigator.clipboard.writeText(text).then(() => setCopied(true), () => {})}
    >
      <Copy aria-hidden="true" />
      <Check aria-hidden="true" />
    </button>
  )
}

/** A number whose changed digits fade in place. */
export function Num({ value }: { value: number }) {
  const [first] = useState(value)
  const text = count(value)
  return (
    <span className="num" data-changed={value !== first}>
      <span className="sr-only">{text}</span>
      <span aria-hidden="true">
        {[...text].map((digit, i) => <span key={`${text.length - i} ${digit}`}>{digit}</span>)}
      </span>
    </span>
  )
}

export function Skeleton({ rows = 3, height = 16 }: { rows?: number; height?: number }) {
  return (
    <div className="skeleton" role="status" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <span key={i} style={{ height, width: rows > 1 ? `${[92, 74, 84, 58][i % 4]}%` : '100%' }} />
      ))}
    </div>
  )
}

export function Empty({ icon: Icon, title, children, action }: {
  icon: LucideIcon
  title: string
  children?: ReactNode
  action?: ReactNode
}) {
  return (
    <div className="empty">
      <Icon aria-hidden="true" />
      <h2>{title}</h2>
      {children && <p>{children}</p>}
      {action}
    </div>
  )
}

export function Failure({ error, retry }: { error: Error; retry?: () => void }) {
  return (
    <p className="failure" role="alert">
      <CircleAlert aria-hidden="true" />
      <span>{error.message}</span>
      {retry && <button className="button small" onClick={retry}>Try again</button>}
    </p>
  )
}

/** A button that keeps its width while the work runs. */
export function BusyButton({ busy, children, className = '', ...rest }: {
  busy: boolean
  children: ReactNode
  className?: string
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button {...rest} className={`button busy-button ${className}`} disabled={busy || rest.disabled} data-busy={busy} aria-busy={busy}>
      <span>{children}</span>
      <i className="spinner" aria-hidden="true" />
    </button>
  )
}
