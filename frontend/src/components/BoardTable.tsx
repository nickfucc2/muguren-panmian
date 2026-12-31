import { useEffect, useRef } from "react"
import type { Board } from "../types"
import { num, pct, toneClass } from "../format"

const AMT_TITLE =
  "今日截至当前这一分钟的指数成交额，除以前 5 个交易日同一分钟的平均成交额。盘中按同花顺 1 分钟线从开盘累加；收盘后这一分钟是 15:00，等于全天，分钟线缺失时改用日线成交额。盘中取不到同一分钟数据时显示 —，不用前 5 日全天均额代替。"

function cell(value: number | null | undefined, digits = 0) {
  if (value == null) return "—"
  return num(value, digits)
}

function ratioText(value: number | null | undefined) {
  if (value == null || Number.isNaN(value)) return "—"
  return value.toFixed(2)
}

function amtTitle(item: Board) {
  if (item.amt_ratio == null) return "暂无同一分钟历史成交额"
  if (item.amt_ratio_at === "收盘") {
    return `收盘口径：全天成交额是前 5 个交易日日均成交额的 ${item.amt_ratio.toFixed(2)} 倍`
  }
  if (item.amt_ratio_at) {
    return `同分钟对齐至 ${item.amt_ratio_at}：今日截至 ${item.amt_ratio_at} 的成交额，是前 5 个交易日同分钟均额的 ${item.amt_ratio.toFixed(2)} 倍`
  }
  return `今日截至当前这一分钟的成交额，是前 5 个交易日同一分钟平均成交额的 ${item.amt_ratio.toFixed(2)} 倍`
}

export function BoardTable({
  kind,
  items,
  selectedId,
  error,
  source,
  drillParent,
  loading,
  locateId = null,
  locateSeq = 0,
  onKind,
  onSelect,
  onDrill,
  onBack,
}: {
  kind: "industry" | "concept"
  items: Board[]
  selectedId: string | null
  error: string
  source: string
  drillParent: string | null
  loading: boolean
  /** 搜索个股后要在左侧定位的申万一级。只影响左侧高亮和滚动，不改变右侧列表。 */
  locateId?: string | null
  /** 每搜索一次个股加 1，同一行业再搜一次也会重新滚过去。 */
  locateSeq?: number
  onKind: (kind: "industry" | "concept") => void
  onSelect: (board: Board) => void
  onDrill: (board: Board) => void
  onBack: () => void
}) {
  const scrollerRef = useRef<HTMLDivElement | null>(null)
  const locatedSeq = useRef(0)
  useEffect(() => {
    if (!locateId || !locateSeq || locatedSeq.current === locateSeq || drillParent) return
    const scroller = scrollerRef.current
    if (!scroller) return
    const row = scroller.querySelector<HTMLElement>('tr[data-board-id="' + locateId + '"]')
    if (!row) return
    locatedSeq.current = locateSeq
    // 只滚左侧板块列表，不动整页。
    const box = scroller.getBoundingClientRect()
    const rect = row.getBoundingClientRect()
    const head = scroller.querySelector("thead")?.getBoundingClientRect().height || 0
    const delta = rect.top + rect.height / 2 - (box.top + head + (box.height - head) / 2)
    scroller.scrollTo({ top: scroller.scrollTop + delta, behavior: "smooth" })
  }, [locateId, locateSeq, items, drillParent])
  const highlightId = selectedId ?? (drillParent ? null : locateId)
  const showPulse = !drillParent
  const colSpan = showPulse ? 6 : 5

  return (
    <section className="flex min-h-0 min-w-0 flex-1 flex-col rounded-md border border-line bg-panel">
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-1 border-b border-line px-2 py-1">
        <div className="flex rounded-md bg-ink p-0.5 text-[12px]">
          {(["industry", "concept"] as const).map((item) => (
            <button
              key={item}
              type="button"
              className={`rounded px-2.5 py-0.5 ${kind === item ? "bg-panel-2 text-paper" : "text-muted hover:text-paper"}`}
              onClick={() => onKind(item)}
            >
              {item === "industry" ? "申万一级" : "概念"}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
          {drillParent && (
            <button type="button" className="rounded-md bg-ink px-2 py-0.5 text-paper hover:text-gold" onClick={onBack}>
              返回一级
            </button>
          )}
          <span
            title={
              drillParent
                ? `申万二级 · ${drillParent}`
                : kind === "concept"
                  ? "涨跌家数来自同花顺概念指数；领涨、涨停抽样与 5 日额比优先覆盖涨幅靠前的主线批次"
                  : "行业榜是申万2021一级，点「二级」看更细的行业"
            }
          >
            {drillParent ? `二级 · ${drillParent}` : source || (kind === "concept" ? "同花顺概念" : "申万一级")}
          </span>
        </div>
      </header>
      {error && <p className="px-3 py-4 text-sm text-up">{error}</p>}
      {!error && (
        <div ref={scrollerRef} className="scroll min-h-0 w-full max-w-full flex-1 overflow-auto">
          <table className="dense w-full border-collapse text-left text-[12px]">
            <thead className="sticky top-0 z-10 bg-panel text-[11px] text-muted">
              <tr>
                <th className="font-normal">名称</th>
                <th className="whitespace-nowrap text-right font-normal" title="上涨 / 下跌家数（悬停单元格看平盘）">涨/跌</th>
                <th className="whitespace-nowrap text-right font-normal" title={kind === "industry" ? "均涨幅（下行：较开盘）" : "均涨幅"}>均涨幅</th>
                <th className="whitespace-nowrap text-right font-normal" title="涨停 / 炸板 / 跌停家数">停/炸/跌</th>
                <th className="whitespace-nowrap font-normal">领涨</th>
                {showPulse && (
                  <th className="pulse-col font-normal" title={AMT_TITLE}>5日额比</th>
                )}
              </tr>
            </thead>
            <tbody>
              {items.map((item) => {
                const moveTitle = `涨 ${cell(item.up)} / 跌 ${cell(item.down)} / 平 ${cell(item.flat)}`
                const limitTitle = `涨停 ${cell(item.limit_up)} / 炸板 ${cell(item.broken)} / 跌停 ${cell(item.limit_down)}`
                const gainTitle = [
                  `均涨幅 ${pct(item.pct)}`,
                  item.vs_open != null ? `较开盘 ${pct(item.vs_open)}` : "",
                  item.speed != null ? `涨速 ${pct(item.speed)}` : "",
                ].filter(Boolean).join(" · ")
                return (
                  <tr
                    key={item.id}
                    data-board-id={item.id}
                    className={`cursor-pointer border-t border-line/70 hover:bg-panel-2 ${highlightId === item.id ? "bg-panel-2 shadow-[inset_3px_0_0_#c73e3a]" : ""}`}
                    onClick={() => onSelect(item)}
                  >
                    <td className="whitespace-nowrap">
                      <div className="flex items-center gap-1">
                        <span className="max-w-[7.5rem] truncate">{item.name}</span>
                        {kind === "industry" && !drillParent && (
                          <button
                            type="button"
                            className="shrink-0 rounded bg-ink px-1 py-px text-[10px] text-gold hover:bg-line/40"
                            onClick={(event) => {
                              event.stopPropagation()
                              onDrill(item)
                            }}
                          >
                            二级
                          </button>
                        )}
                      </div>
                      <div className="text-[10.5px] text-muted">{item.count == null ? "" : `${item.count} 家`}</div>
                    </td>
                    <td className="num whitespace-nowrap text-right text-[11px]" title={moveTitle}>
                      <span className="text-up">{cell(item.up)}</span>
                      <span className="text-muted/60">/</span>
                      <span className="text-down">{cell(item.down)}</span>
                    </td>
                    <td className="num whitespace-nowrap text-right" title={gainTitle}>
                      <div className={toneClass(item.pct)}>{pct(item.pct)}</div>
                      {kind === "industry" && item.vs_open != null && (
                        <div className={`text-[10px] opacity-80 ${toneClass(item.vs_open)}`}>
                          开{pct(item.vs_open)}
                        </div>
                      )}
                    </td>
                    <td className="num whitespace-nowrap text-right text-[11px]" title={limitTitle}>
                      <span className={item.limit_up ? "text-gold" : "text-muted/70"}>{cell(item.limit_up)}</span>
                      <span className="text-muted/50">/</span>
                      <span className={item.broken ? "text-[#6ec9d8]" : "text-muted/70"}>{cell(item.broken)}</span>
                      <span className="text-muted/50">/</span>
                      <span className={item.limit_down ? "text-down" : "text-muted/70"}>{cell(item.limit_down)}</span>
                    </td>
                    <td className="whitespace-nowrap leading-4">
                      <div className="max-w-[5.75rem] truncate text-[11.5px] text-paper">{item.leader_name || "—"}</div>
                      <div className={`num text-[10.5px] ${toneClass(item.leader_pct)}`}>
                        {item.leader_pct == null ? "—" : pct(item.leader_pct)}
                      </div>
                    </td>
                    {showPulse && (
                      <td className={`pulse-col num ${toneClass(item.amt_ratio == null ? null : item.amt_ratio - 1)}`} title={amtTitle(item)}>{ratioText(item.amt_ratio)}</td>
                    )}
                  </tr>
                )
              })}
              {items.length === 0 && (
                <tr>
                  <td colSpan={colSpan} className="px-3 py-6 text-muted">
                    {loading ? (kind === "concept" ? "概念加载中" : drillParent ? "申万二级加载中" : "申万一级加载中") : "板块列表还是空的"}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
