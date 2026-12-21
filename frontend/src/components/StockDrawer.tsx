import { useEffect, useState } from "react"
import { api } from "../api"
import { amount, num, pct, toneClass, yi } from "../format"
import type { Detail } from "../types"
import { ScoreMark } from "./ScoreMark"

export function StockDrawer({
  code,
  name,
  industryPct,
  leader,
  industryName,
  starred,
  onToggle,
  onClose,
}: {
  code: string
  name: string
  industryPct: number | null
  leader: boolean | null
  industryName: string
  starred: boolean
  onToggle: () => void
  onClose: () => void
}) {
  const [detail, setDetail] = useState<Detail | null>(null)
  const [error, setError] = useState("")

  useEffect(() => {
    let dead = false
    const params = new URLSearchParams()
    if (industryPct != null) params.set("industry_pct", String(industryPct))
    if (leader != null) params.set("leader", leader ? "1" : "0")
    if (industryName) params.set("industry_name", industryName)
    api<Detail>(`/api/stock/${code}?${params.toString()}`)
      .then((res) => {
        if (!dead) setDetail(res.data)
      })
      .catch((err: unknown) => {
        if (!dead) setError(err instanceof Error ? err.message : "报价加载失败")
      })
    return () => {
      dead = true
    }
  }, [code, industryPct, leader, industryName])

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [onClose])

  const quote = detail?.quote
  const pairs: [string, string][] = [
    ["今开", num(quote?.open)],
    ["最高", num(quote?.high)],
    ["最低", num(quote?.low)],
    ["昨收", num(quote?.prev_close)],
    ["涨跌额", num(quote?.change)],
    ["换手", quote?.turnover == null ? "—" : `${num(quote.turnover)}%`],
    ["量比", num(quote?.volume_ratio)],
    ["振幅", quote?.amplitude == null ? "—" : `${num(quote.amplitude)}%`],
    ["成交额", amount(quote?.amount)],
    ["流通市值", yi(quote?.float_mv)],
  ]

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/50" role="presentation" onClick={onClose}>
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={`${name || code} 报价`}
        className="h-full w-full max-w-md overflow-auto border-l border-line bg-ink p-4 shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="text-lg">{quote?.name || name}</div>
            <div className="num text-sm text-muted">{code}</div>
          </div>
          <div className="flex gap-2">
            <button type="button" className="rounded-md border border-line px-2 py-1 text-sm text-gold" onClick={onToggle}>
              {starred ? "已自选" : "加自选"}
            </button>
            <button type="button" className="rounded-md border border-line px-2 py-1 text-sm" onClick={onClose}>
              关闭
            </button>
          </div>
        </div>
        {error && <p className="mt-4 text-sm text-up">{error}</p>}
        {!error && !quote && <p className="mt-4 text-sm text-muted">报价加载中</p>}
        {quote && (
          <>
            <div className={`num mt-3 text-3xl ${toneClass(quote.pct)}`}>{quote.price == null ? "—" : quote.price.toFixed(2)}</div>
            <div className={`num ${toneClass(quote.pct)}`}>{pct(quote.pct)}</div>
            <div className="mt-3 flex items-center gap-2 text-sm">
              <span className="text-muted">适配度</span>
              <ScoreMark adapt={quote.adapt} />
              {detail?.limit_text && <span className="text-gold">{detail.limit_text}</span>}
            </div>
            <dl className="mt-4 grid grid-cols-2 gap-x-3 gap-y-2 text-sm">
              {pairs.map(([label, value]) => (
                <div key={label} className="flex justify-between border-b border-line/60 py-1">
                  <dt className="text-muted">{label}</dt>
                  <dd className="num">{value}</dd>
                </div>
              ))}
            </dl>
            <div className="mt-4 text-sm">
              <div className="text-muted">行业</div>
              <div>{detail?.industry_name || industryName || "—"}</div>
            </div>
            <div className="mt-3 text-sm">
              <div className="text-muted">相关板块</div>
              {detail?.concepts_error && <p className="text-muted">{detail.concepts_error}</p>}
              <div className="mt-1 flex flex-wrap gap-1.5">
                {(detail?.concepts || []).map((item) => (
                  <span key={item.code || item.name} className="rounded-md bg-panel px-2 py-1 text-[12px]">
                    {item.name}
                    <span className={`num ml-1 ${toneClass(item.pct)}`}>{pct(item.pct)}</span>
                  </span>
                ))}
              </div>
            </div>
            {(quote.adapt?.parts?.length || 0) > 0 && (
              <ul className="mt-4 space-y-1 text-[12px] text-muted">
                {(quote.adapt?.parts || []).map((part) => (
                  <li key={part.id} className="flex justify-between gap-3">
                    <span>{part.label} · {part.note}</span>
                    <span className="num text-gold">{part.earned}/{part.max}</span>
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-4 text-[11px] text-muted">{detail?.source} {quote.time}</p>
          </>
        )}
      </aside>
    </div>
  )
}
