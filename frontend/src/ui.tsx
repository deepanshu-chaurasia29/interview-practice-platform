import { useEffect, useId, useRef, type ReactNode } from 'react'
import { ArrowLeft, X } from 'lucide-react'
import { PixelArt } from './PixelArt'

export function Brand() {
  return <span className="brand"><PixelArt type="logo" /><span>prepbit<span className="brand-dot">.</span></span></span>
}
export function Back({ onClick, children = 'Back to studio' }: { onClick: () => void; children?: ReactNode }) {
  return <button className="back" onClick={onClick}><ArrowLeft size={16} />{children}</button>
}
export function Modal({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const dialog = ref.current
    const previous = document.body.style.overflow
    dialog?.showModal()
    document.body.style.overflow = 'hidden'
    return () => { dialog?.close(); document.body.style.overflow = previous }
  }, [])
  return <dialog className="modal" ref={ref} aria-labelledby={id} onCancel={e => { e.preventDefault(); close() }} onClick={e => { if (e.target === e.currentTarget) close() }}>
    <div className="modal-content"><div className="row spread"><h2 id={id}>{title}</h2><button className="icon-button" aria-label="Close dialog" onClick={close}><X size={19}/></button></div>{children}</div>
  </dialog>
}

