import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react"
import { createPortal } from "react-dom"

export type HeaderNoteLine = {
  text: string
  tone?: "plain" | "blue" | "yellow"
}

export function HeaderNote({
  lines,
  children,
}: {
  lines: HeaderNoteLine[]
  children: ReactNode
}) {
  const tipId = useId()
  const anchorRef = useRef<HTMLSpanElement | null>(null)
  const tipRef = useRef<HTMLDivElement | null>(null)
  const hideTimer = useRef(0)
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState({ top: 0, left: 0 })

  function show() {
    window.clearTimeout(hideTimer.current)
    setOpen(true)
  }

  function hideSoon() {
    window.clearTimeout(hideTimer.current)
    hideTimer.current = window.setTimeout(() => setOpen(false), 120)
  }

  useLayoutEffect(() => {
    if (!open) return
    const anchor = anchorRef.current
    const tip = tipRef.current
    if (!anchor || !tip) return
    const rect = anchor.getBoundingClientRect()
    const tipRect = tip.getBoundingClientRect()
    const margin = 8
    let left = rect.left
    if (left + tipRect.width > window.innerWidth - margin) {
      left = window.innerWidth - margin - tipRect.width
    }
    if (left < margin) left = margin
    let top = rect.bottom + 6
    if (top + tipRect.height > window.innerHeight - margin) {
      const above = rect.top - tipRect.height - 6
      top = above >= margin ? above : Math.max(margin, window.innerHeight - margin - tipRect.height)
    }
    setPos({ top, left })
  }, [open, lines])

  useEffect(() => {
    if (!open) return
    const close = () => setOpen(false)
    window.addEventListener("scroll", close, true)
    window.addEventListener("resize", close)
    return () => {
      window.removeEventListener("scroll", close, true)
      window.removeEventListener("resize", close)
    }
  }, [open])

  useEffect(() => () => window.clearTimeout(hideTimer.current), [])

  return (
    <>
      <span
        ref={anchorRef}
        className="inline-flex"
        aria-describedby={open ? tipId : undefined}
        onMouseEnter={show}
        onMouseLeave={hideSoon}
        onFocus={show}
        onBlur={hideSoon}
      >
        {children}
      </span>
      {open &&
        createPortal(
          <div
            ref={tipRef}
            id={tipId}
            role="tooltip"
            className="header-note"
            style={{ top: pos.top, left: pos.left }}
            onMouseEnter={show}
            onMouseLeave={hideSoon}
          >
            {lines.map((line) => (
              <p
                key={line.text}
                className={
                  line.tone === "blue" ? "header-note-blue" : line.tone === "yellow" ? "header-note-yellow" : undefined
                }
              >
                {line.text}
              </p>
            ))}
          </div>,
          document.body,
        )}
    </>
  )
}
