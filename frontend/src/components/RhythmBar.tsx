import { useEffect, useState } from "react"
import { api } from "../api"
import { num, pct, toneClass } from "../format"
import type { Rhythm, Session } from "../types"

const STEPS = [
  { march: "撤军", high: null, label: "撤军", action: "清仓" },
  { march: "震荡", high: null, label: "震荡", action: "去弱留强" },
  { march: "进军", high: false, label: "进军 · 没新高", action: "尾盘N字或低吸" },
  { march: "进军", high: true, label: "进军 · 新高", action: "猛猛冲" },
] as const

function dayLabel(value: string | null | undefined) {
  if (!value || value.length < 8) return "—"
  return `${value.slice(4, 6)}-${value.slice(6, 8)}`
}

function stepOn(step: (typeof STEPS)[number], data: Rhythm | null) {
  if (!data?.march || data.march !== step.march) return false
  if (step.high === null) return true
  return data.new_high === step.high
}

export function RhythmBar({ session }: { session: Session | null }) {
  const [data, setData] = useState<Rhythm | null>(null)
  const [error, setError] = useState("")
  const every = session?.polls.indices
  const phase = session?.phase

  useEffect(() => {
    if (!every) return
    let dead = false
    let timer = 0
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 1500)
        return
      }
      try {
        const res = await api<Rhythm>("/api/rhythm")
        if (dead) return
        setData(res.data)
        setError("")
      } catch (err) {
        if (!dead) setError(err instanceof Error ? err.message : "节奏加载失败")
      }
      if (!dead) timer = window.setTimeout(run, every * 1000)
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [every, phase])

  const full = data?.full_a
  const first = data?.first_board
  const highText = first?.new_high == null ? "新高未确认" : first.new_high ? "新高" : "没新高"

  return (
    <section className="mt-1.5 rounded-md border border-line bg-panel px-2 py-1.5" title={data?.note || ""}>
      <div className="flex flex-wrap items-center gap-1">
        <span className="mr-1 text-[12px] text-gold">节奏</span>
        {STEPS.map((step) => {
          const on = stepOn(step, data)
          return (
            <span
              key={step.label}
              className={`rounded px-2 py-0.5 text-[12px] ${on ? "bg-ink text-paper" : "bg-panel-2/50 text-muted/70"}`}
            >
              <span className={on ? (step.march === "撤军" ? "text-down" : step.march === "进军" ? "text-up" : "text-paper") : ""}>
                {step.label}
              </span>
              <span className="ml-1">{step.action}</span>
            </span>
          )
        })}
      </div>
      <p className="mt-1 text-[11px] leading-4 text-muted">
        {error && !data && <span className="text-up">{error} </span>}
        {full && (
          <>
            <span>883957 全A </span>
            <span className={`num ${toneClass(full.pct)}`}>{num(full.price, 2)} {pct(full.pct)}</span>
            <span> · 锚 {dayLabel(full.anchor_date)} {num(full.anchor_low, 2)}–{num(full.anchor_high, 2)}</span>
          </>
        )}
        {first && (
          <>
            <span> · 883994 首板 </span>
            <span className={`num ${toneClass(first.pct)}`}>{num(first.price, 2)} {pct(first.pct)}</span>
            <span> · 前高 {dayLabel(first.prior_high_date)} {num(first.prior_high, 2)} {highText}</span>
          </>
        )}
        {!data && !error && <span>加载中</span>}
        {error && data && <span className="text-up"> {error}</span>}
      </p>
      <p className="text-[11px] leading-4 text-muted">{data?.note}</p>
    </section>
  )
}
