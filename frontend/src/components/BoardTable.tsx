import { useEffect, useRef, useState } from "react"
import type { Board } from "../types"
import { num, pct, toneClass } from "../format"

const PERSIST_TITLE =
  "近 5 个交易日（含今天）里，指数涨幅排进全市场同类前 10 名的天数。行业只在申万一级里排名，概念只在概念里排名。第 10 名并列时，并列的都算进入前 10。今天用截至当前的指数涨幅。还没有今天的行情时，用最近 5 个已完成交易日。申万一级用同花顺上的申万行业指数，不是左侧「均涨幅」的成分简单平均。概念用同花顺概念指数。缺日线时显示 —。"

const RET_TITLE =
  "近 5 个交易日指数涨幅在同类板块中的实时名次。名次 1 是近 5 日涨幅最高。行业只在申万一级里排，概念只在概念里排。窗口含今天，今天用截至当前的指数涨幅，盘中随报价刷新。悬停给出近 5 日涨幅。还没有今天的行情时，用最近 5 个已完成交易日。缺数据时显示 —。"

const AMT_TITLE =
  "今日截至当前这一分钟的指数成交额，除以前 5 个交易日同一分钟的平均成交额。盘中按同花顺 1 分钟线从开盘累加。收盘后这一分钟是 15:00，累加后等于全天；这时如果分钟线缺失，改用日线成交额，因为收盘后全天就是同一时刻。盘中没有分钟线时显示 —，不用前 5 日全天均额代替。"

const LEVEL2_PULSE_TITLE = "申万二级没有核对过的同花顺指数代码，这三列留空，不用别的行业分类代替。"

function cell(value: number | null | undefined, digits = 0) {
  if (value == null) return "—"
  return num(value, digits)
}

function ratioText(value: number | null | undefined) {
  if (value == null || Number.isNaN(value)) return "—"
  return value.toFixed(2)
}

function persistTitle(item: Board, drill: boolean) {
  if (drill) return LEVEL2_PULSE_TITLE
  if (item.persist_5 == null) return "没有足够的日线，不算 0"
  return `近 5 个交易日里 ${item.persist_5} 天涨幅进入同类前 10 名`
}

function retTitle(item: Board, drill: boolean) {
  if (drill) return LEVEL2_PULSE_TITLE
  if (item.ret_5_rank == null) return "没有足够的日线"
  const total = item.ret_5_total == null ? "" : ` / ${item.ret_5_total}`
  const ret = item.ret_5 == null ? "" : `，近 5 日涨幅 ${pct(item.ret_5)}`
  return `同类排名第 ${item.ret_5_rank}${total}${ret}`
}

function amtTitle(item: Board, drill: boolean) {
  if (drill) return LEVEL2_PULSE_TITLE
  if (item.amt_ratio == null) return "没有同一分钟的历史成交额"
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
  const [colMode, setColMode] = useState<"day" | "pulse">("day")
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
  const showPulse = !drillParent && colMode === "pulse"
  const hasSpeed = kind === "industry" && items.some((item) => item.speed != null)
  const colSpan = showPulse ? 7 : kind === "industry" ? (hasSpeed ? 11 : 10) : 9

  return (
    <section className="flex min-h-0 min-w-0 flex-1 flex-col rounded-md border border-line bg-panel">
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-1 border-b border-line px-2 py-1">
        <div className="flex items-center gap-1.5">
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
          {!drillParent && (
            <div className="flex rounded bg-ink/80 p-0.5 text-[11px]">
              {([
                ["day", "当日"],
                ["pulse", "5日强度"],
              ] as const).map(([modeId, label]) => (
                <button
                  key={modeId}
                  type="button"
                  className={`rounded px-2 py-0.5 ${colMode === modeId ? "bg-panel-2 text-gold" : "text-muted hover:text-paper"}`}
                  onClick={() => setColMode(modeId)}
                  title={modeId === "pulse" ? "查看 5日持续性 / 5日涨幅排名 / 5日额比" : "查看当日涨跌家数、涨停与领涨股"}
                >
                  {label}
                </button>
              ))}
            </div>
          )}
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
                  ? "涨跌家数来自同花顺概念指数；领涨与涨停抽样只补涨幅靠前一批"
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
                {showPulse ? (
                  <>
                    <th className="text-right font-normal">均涨幅</th>
                    <th className="compact-count font-normal">涨停</th>
                    <th className="pulse-col font-normal" title={PERSIST_TITLE}>5日持续性</th>
                    <th className="pulse-col font-normal" title={RET_TITLE}>5日涨幅排名</th>
                    <th className="pulse-col font-normal" title={AMT_TITLE}>5日额比</th>
                    <th className="font-normal">领涨</th>
                  </>
                ) : (
                  <>
                    {["涨", "跌", "平"].map((label) => (
                      <th key={label} className="compact-count font-normal">{label}</th>
                    ))}
                    <th className="text-right font-normal">均涨幅</th>
                    {kind === "industry" && <th className="text-right font-normal">较开盘</th>}
                    {hasSpeed && <th className="text-right font-normal">涨速</th>}
                    {["涨停", "炸板", "跌停"].map((label) => (
                      <th key={label} className="compact-count font-normal">{label}</th>
                    ))}
                    <th className="font-normal">领涨</th>
                  </>
                )}
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr
                  key={item.id}
                  data-board-id={item.id}
                  className={`cursor-pointer border-t border-line/70 hover:bg-panel-2 ${highlightId === item.id ? "bg-panel-2 shadow-[inset_3px_0_0_#c73e3a]" : ""}`}
                  onClick={() => onSelect(item)}
                >
                  <td className="whitespace-nowrap">
                    <div className="flex items-center gap-1.5">
                      <span>{item.name}</span>
                      {kind === "industry" && !drillParent && (
                        <button
                          type="button"
                          className="rounded bg-ink px-1 py-px text-[10px] text-gold hover:bg-line/40"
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
                  {showPulse ? (
                    <>
                      <td className={`num whitespace-nowrap text-right ${toneClass(item.pct)}`}>{pct(item.pct)}</td>
                      <td className="compact-count num text-gold">{cell(item.limit_up)}</td>
                      <td className="pulse-col num" title={persistTitle(item, false)}>{item.persist_5 == null ? "—" : item.persist_5}</td>
                      <td className="pulse-col num" title={retTitle(item, false)}>{item.ret_5_rank == null ? "—" : item.ret_5_rank}</td>
                      <td className={`pulse-col num ${toneClass(item.amt_ratio == null ? null : item.amt_ratio - 1)}`} title={amtTitle(item, false)}>{ratioText(item.amt_ratio)}</td>
                      <td className="whitespace-nowrap">
                        <span>{item.leader_name || "—"}</span>
                        <span className={`num ml-1 text-[11px] ${toneClass(item.leader_pct)}`}>{item.leader_pct == null ? "" : pct(item.leader_pct)}</span>
                      </td>
                    </>
                  ) : (
                    <>
                      <td className="compact-count num text-up">{cell(item.up)}</td>
                      <td className="compact-count num text-down">{cell(item.down)}</td>
                      <td className="compact-count num text-muted">{cell(item.flat)}</td>
                      <td className={`num whitespace-nowrap text-right ${toneClass(item.pct)}`}>{pct(item.pct)}</td>
                      {kind === "industry" && <td className={`num whitespace-nowrap text-right ${toneClass(item.vs_open)}`}>{pct(item.vs_open)}</td>}
                      {hasSpeed && <td className={`num whitespace-nowrap text-right ${toneClass(item.speed)}`}>{pct(item.speed)}</td>}
                      <td className="compact-count num">{cell(item.limit_up)}</td>
                      <td className="compact-count num">{cell(item.broken)}</td>
                      <td className="compact-count num">{cell(item.limit_down)}</td>
                      <td className="whitespace-nowrap">
                        <span>{item.leader_name || "—"}</span>
                        <span className={`num ml-1 text-[11px] ${toneClass(item.leader_pct)}`}>{item.leader_pct == null ? "" : pct(item.leader_pct)}</span>
                      </td>
                    </>
                  )}
                </tr>
              ))}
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
