import { useEffect, useRef, useState } from "react"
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

export function RhythmBar({ session, onRhythm }: { session: Session | null; onRhythm?: (rhythm: Rhythm) => void }) {
  const [data, setData] = useState<Rhythm | null>(null)
  const [error, setError] = useState("")
  const [open, setOpen] = useState(false)
  const onRhythmRef = useRef(onRhythm)
  useEffect(() => {
    onRhythmRef.current = onRhythm
  }, [onRhythm])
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
        onRhythmRef.current?.(res.data)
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

  useEffect(() => {
    if (!open) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false)
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [open])

  const full = data?.full_a
  const first = data?.first_board
  const highText = first?.new_high == null ? "新高未确认" : first.new_high ? "新高" : "没新高"

  return (
    <>
      <button
        type="button"
        className="scroll mt-1.5 flex w-full min-w-0 max-w-full items-center gap-x-3 overflow-x-auto rounded-md border border-line bg-panel px-2 py-1 text-left hover:border-gold/40"
        onClick={() => setOpen(true)}
        aria-label="查看节奏取值说明"
      >
        <span className="flex shrink-0 items-center gap-1 whitespace-nowrap">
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
        </span>
        <span className="flex shrink-0 items-center gap-x-3 whitespace-nowrap text-[12px]">
          {error && !data && <span className="text-up">{error}</span>}
          {!data && !error && <span className="text-muted">加载中</span>}
          {full && (
            <span>
              <span className="text-muted">全A</span>
              <span className={`num ml-1 ${toneClass(full.pct)}`}>{num(full.price, 2)} {pct(full.pct)}</span>
              <span className="text-muted"> 锚{dayLabel(full.anchor_date)} {num(full.anchor_low, 2)}–{num(full.anchor_high, 2)}</span>
            </span>
          )}
          {first && (
            <span>
              <span className="text-muted">首板</span>
              <span className={`num ml-1 ${toneClass(first.pct)}`}>{num(first.price, 2)} {pct(first.pct)}</span>
              <span className="text-muted"> 前高{dayLabel(first.prior_high_date)} {num(first.prior_high, 2)} {highText}</span>
            </span>
          )}
          {error && data && <span className="text-up">{error}</span>}
        </span>
      </button>
      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={() => setOpen(false)}>
          <div
            role="dialog"
            aria-modal="true"
            aria-label="节奏怎么取值"
            className="w-full max-w-md rounded-xl border border-line bg-ink p-5"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <h2 className="text-lg">节奏怎么取值</h2>
              <button type="button" className="rounded-md border border-line px-2 py-1 text-sm" onClick={() => setOpen(false)}>关闭</button>
            </div>
            <section className="mt-4">
              <h3 className="text-sm text-gold">883957 同花顺全A</h3>
              <p className="mt-1 text-sm leading-6 text-paper/90">最新价高于上一根日K的高点，记进军；低于低点，记撤军；落在高低之间，记震荡。前一天收盘是撤军的，第二天即使站上高点，也先记震荡。</p>
            </section>
            <section className="mt-4">
              <h3 className="text-sm text-gold">883994 昨日打首板</h3>
              <p className="mt-1 text-sm leading-6 text-paper/90">最新价超过近 140 个交易日（约 7 个月）日K的最高价，才算新高（4 年回测与历史全量口径一致）。</p>
            </section>
            <section className="mt-4">
              <h3 className="text-sm text-gold">四步</h3>
              <p className="mt-1 text-sm leading-6 text-paper/90">撤军清仓。震荡去弱留强。进军但首板没新高，尾盘 N 字或低吸。进军并且首板新高，猛猛冲。</p>
            </section>
            {data?.blocked && <p className="mt-4 text-sm leading-6 text-muted">今天全A已经站上锚高，但前一交易日收盘是撤军，所以先记震荡。</p>}
            {first?.missing_years?.length ? (
              <p className="mt-4 text-sm leading-6 text-muted">
                {first.new_high == null
                  ? "首板有年份的日K没取到，最新价又高于已有最高价，这一轮不确认新高。"
                  : "首板日K有缺，但最新价没有超过已取到的最高价，所以不是新高。"}
              </p>
            ) : null}
          </div>
        </div>
      )}
    </>
  )
}
