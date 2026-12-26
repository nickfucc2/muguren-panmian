import { useEffect, useMemo, useState } from "react"
import { createPortal } from "react-dom"
import { pct, toneClass } from "../format"
import type { Flow, FlowPlateRow } from "../types"

export type FlowSideFilter = "all" | "in" | "out"
export type FlowLimit = 10 | 15 | 20

function yiText(value: number | null | undefined, compact = false): string {
  if (value == null || Number.isNaN(value)) return "—"
  const sign = value > 0 ? "+" : ""
  const abs = Math.abs(value)
  // Keep 4-digit billion totals compact (e.g. -4697亿 instead of -4696.71亿) when tight on space.
  const digits = compact && abs >= 1000 ? 0 : abs >= 100 && compact ? 1 : 2
  return `${sign}${value.toFixed(digits)}亿`
}

function pctCompact(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—"
  const sign = value > 0 ? "+" : ""
  return `${sign}${value.toFixed(1)}%`
}

function FlowSummaryStrip({ flow, expanded }: { flow: Flow; expanded: boolean }) {
  const { summary } = flow
  const inAbs = Math.max(0, summary.inflow_yi)
  const outAbs = Math.max(0, Math.abs(summary.outflow_yi))
  const totalVol = inAbs + outAbs
  const inPct = totalVol > 0 ? Math.max(3, Math.min(97, (inAbs / totalVol) * 100)) : 50
  const padX = expanded ? "px-3.5" : "px-2"

  return (
    <div
      className={`shrink-0 border-b border-line/70 bg-ink/35 ${padX} py-1`}
      title={`共 ${summary.total} 个板块：净流入 ${summary.inflow_count} 家 (${yiText(summary.inflow_yi)})，净流出 ${summary.outflow_count} 家 (${yiText(summary.outflow_yi)})，全口径净额 ${yiText(summary.net_yi)}`}
    >
      <div className="flex items-center justify-between gap-2 whitespace-nowrap text-[11px] leading-4">
        <span className="flex items-baseline gap-1">
          <span className="text-up">流入</span>
          <span className="num text-paper">{summary.inflow_count}家</span>
          <span className="num text-up/90">{yiText(summary.inflow_yi, !expanded)}</span>
        </span>
        {expanded && (
          <span className="num text-[10px] text-muted">
            共 {summary.total} 板块 · 全口径净额{" "}
            <span className={toneClass(summary.net_yi)}>{yiText(summary.net_yi)}</span>
          </span>
        )}
        <span className="flex items-baseline gap-1">
          <span className="num text-down/90">{yiText(summary.outflow_yi, !expanded)}</span>
          <span className="num text-paper">{summary.outflow_count}家</span>
          <span className="text-down">流出</span>
        </span>
      </div>
      <div className="mt-1 flex h-1 w-full overflow-hidden rounded-full bg-panel-2">
        <div
          className="h-full bg-up/85 transition-all duration-300"
          style={{ width: `${inPct.toFixed(1)}%` }}
        />
        <div className="h-full flex-1 bg-down/85" />
      </div>
    </div>
  )
}

function FlowColumn({
  title,
  tone,
  items,
  maxAbs,
  expanded,
  singleSide,
  selectedCode,
  onSelect,
  onOpenStock,
}: {
  title: string
  tone: "in" | "out"
  items: FlowPlateRow[]
  maxAbs: number
  expanded: boolean
  singleSide: boolean
  selectedCode: string | null
  onSelect: (row: FlowPlateRow) => void
  onOpenStock: (code: string, name: string) => void
}) {
  const sumYi = items.reduce((acc, item) => acc + item.net_yi, 0)
  const richCols = expanded || singleSide

  // Tight, proportional fixed-track CSS Grid so sector names get generous space while numbers stay ruler-aligned.
  // - Expanded modal (half width ~480-575px) & single-side sidebar (~400-540px):
  //   Container query hides the narrow limit-up col only if the container itself is under 380px (phones).
  // - Compact dual-column sidebar (each half ~195-270px):
  //   Container query shows 涨幅 when the column is >= 215px, and hides 涨幅 below 215px so sector names never clip.
  const gridCols = richCols
    ? expanded
      ? "grid-cols-[1.1rem_minmax(0,1fr)_1.85rem_3.1rem_5.6rem_4.45rem] gap-x-1.5"
      : "grid-cols-[1.05rem_minmax(0,1fr)_2.8rem_5.55rem_4.15rem] @[390px]:grid-cols-[1.05rem_minmax(0,1fr)_1.75rem_2.9rem_5.65rem_4.2rem] gap-x-1.5"
    : "grid-cols-[0.95rem_minmax(0,1fr)_3.95rem] @[215px]:grid-cols-[0.95rem_minmax(0,1fr)_2.65rem_3.95rem] gap-x-1"

  const padX = expanded ? "px-2.5" : "px-1.5"
  const rowPy = expanded ? "py-1.5" : "py-[5px]"

  return (
    <div className="@container min-w-0">
      <div
        className={`sticky top-0 z-10 grid ${gridCols} items-center border-b border-line/80 bg-panel ${padX} py-1 text-[11px]`}
      >
        <div className="col-span-2 flex min-w-0 items-center gap-1">
          <span
            className={`h-2.5 w-0.5 shrink-0 rounded-full ${tone === "in" ? "bg-up" : "bg-down"}`}
            aria-hidden="true"
          />
          <span className={`shrink-0 font-medium ${tone === "in" ? "text-up" : "text-down"}`}>{title}</span>
          <span className="num shrink-0 text-[10px] text-muted">{items.length}</span>
          {richCols && items.length > 0 && (
            <span
              className={`num ml-0.5 truncate rounded px-1 py-px text-[10px] ${
                tone === "in" ? "bg-up/10 text-up/90" : "bg-down/10 text-down/90"
              }`}
              title={`前 ${items.length} 合计`}
            >
              合{yiText(sumYi, !expanded)}
            </span>
          )}
        </div>
        {richCols ? (
          <>
            <span className={`${expanded ? "block" : "hidden @[390px]:block"} text-right text-[10px] text-muted/85`}>
              涨停
            </span>
            <span className="text-right text-[10px] text-muted/85">涨幅</span>
            <span className="text-right text-[10px] text-muted/85">领涨股</span>
            <span className="text-right text-[10px] text-muted/85">净额</span>
          </>
        ) : (
          <>
            <span className="hidden text-right text-[10px] text-muted/85 @[215px]:block">涨幅</span>
            <span
              className={`num text-right text-[10px] ${tone === "in" ? "text-up/85" : "text-down/85"}`}
              title={`当前列前 ${items.length} 合计`}
            >
              {items.length > 0 ? yiText(sumYi, true) : "净额"}
            </span>
          </>
        )}
      </div>

      {items.length === 0 ? (
        <p className={`${padX} py-4 text-[11px] text-muted`}>暂无数据</p>
      ) : (
        <ul>
          {items.map((row, idx) => {
            const ratio = maxAbs > 0 ? Math.min(100, (Math.abs(row.net_yi) / maxAbs) * 100) : 0
            const selected = selectedCode === row.code
            const tooltip = [
              `${row.name}：主力净额 ${yiText(row.net_yi)}`,
              row.pct != null ? `涨幅 ${pct(row.pct)}` : "",
              row.up != null && row.down != null ? `涨${row.up}/跌${row.down}` : "",
              row.limit_up ? `${row.limit_up}家涨停` : "",
              row.leader ? `领涨 ${row.leader.name} ${pct(row.leader.pct)}` : "",
            ]
              .filter(Boolean)
              .join(" · ")

            return (
              <li key={row.code} className="border-b border-line/30 last:border-b-0">
                <div
                  role="button"
                  tabIndex={0}
                  className={`relative grid w-full min-w-0 cursor-pointer ${gridCols} items-center overflow-hidden ${padX} ${rowPy} text-left text-[11px] leading-4 transition-colors duration-150 ${
                    selected ? "bg-panel-2 ring-1 ring-inset ring-gold/50" : "hover:bg-panel-2/60"
                  }`}
                  onClick={() => onSelect(row)}
                  onMouseEnter={() => onSelect(row)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault()
                      onSelect(row)
                    }
                  }}
                  title={tooltip}
                >
                  {/* Proportional horizontal magnitude bar */}
                  <span
                    aria-hidden="true"
                    className={`pointer-events-none absolute inset-y-[1px] left-0 rounded-r-xs bg-gradient-to-r ${
                      tone === "in" ? "from-up/18 to-up/5" : "from-down/18 to-down/5"
                    }`}
                    style={{ width: `${ratio.toFixed(1)}%` }}
                  />
                  <span className="num relative text-right text-[10px] text-muted/75">{idx + 1}</span>
                  <span className="relative truncate text-paper">{row.name}</span>
                  {richCols && (
                    <span
                      className={`num relative ${expanded ? "block" : "hidden @[390px]:block"} text-right text-[10px] ${
                        row.limit_up ? "text-gold" : "text-muted/45"
                      }`}
                    >
                      {row.limit_up ? row.limit_up : "—"}
                    </span>
                  )}
                  <span
                    className={`num relative ${richCols ? "block" : "hidden @[215px]:block"} text-right text-[10.5px] ${toneClass(
                      row.pct,
                    )}`}
                  >
                    {expanded ? pct(row.pct) : pctCompact(row.pct)}
                  </span>
                  {richCols && (
                    <span className="relative flex min-w-0 items-baseline justify-end">
                      {row.leader ? (
                        <button
                          type="button"
                          className="inline-flex max-w-full items-baseline gap-0.5 rounded px-0.5 py-px text-right hover:bg-ink/80"
                          onClick={(e) => {
                            e.stopPropagation()
                            if (row.leader) onOpenStock(row.leader.code, row.leader.name)
                          }}
                          title={`点击查看个股：${row.leader.name} (${row.leader.code}) ${pct(row.leader.pct)}`}
                        >
                          <span className="truncate text-[10.5px] text-paper/90 hover:text-gold">{row.leader.name}</span>
                          <span className={`num shrink-0 text-[9.5px] ${toneClass(row.leader.pct)}`}>
                            {pctCompact(row.leader.pct)}
                          </span>
                        </button>
                      ) : (
                        <span className="text-[10px] text-muted/45">—</span>
                      )}
                    </span>
                  )}
                  <span className={`num relative text-right text-[11px] font-medium ${toneClass(row.net_yi)}`}>
                    {yiText(row.net_yi, !expanded)}
                  </span>
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

export function FlowBoard({
  flow,
  kindLabel,
  sideFilter,
  limit,
  onSideFilter,
  onLimit,
  onOpenStock,
  expanded = false,
  onCloseExpanded,
}: {
  flow: Flow
  kindLabel: string
  sideFilter: FlowSideFilter
  limit: FlowLimit
  onSideFilter?: (next: FlowSideFilter) => void
  onLimit?: (next: FlowLimit) => void
  onOpenStock: (code: string, name: string) => void
  expanded?: boolean
  onCloseExpanded?: () => void
}) {
  const [selectedCode, setSelectedCode] = useState<string | null>(null)

  const inflow = useMemo(() => (flow.inflow || []).slice(0, limit), [flow.inflow, limit])
  const outflow = useMemo(() => (flow.outflow || []).slice(0, limit), [flow.outflow, limit])

  const maxInAbs = useMemo(() => (inflow.length ? Math.max(...inflow.map((r) => Math.abs(r.net_yi))) : 0), [inflow])
  const maxOutAbs = useMemo(
    () => (outflow.length ? Math.max(...outflow.map((r) => Math.abs(r.net_yi))) : 0),
    [outflow],
  )

  const allShown = useMemo(() => [...inflow, ...outflow], [inflow, outflow])
  const activeRow = useMemo(
    () => (selectedCode ? allShown.find((r) => r.code === selectedCode) || null : allShown[0] || null),
    [selectedCode, allShown],
  )

  useEffect(() => {
    if (!expanded || !onCloseExpanded) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCloseExpanded()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [expanded, onCloseExpanded])

  const renderContent = (isExpanded: boolean) => {
    const singleSide = sideFilter !== "all"
    const showFooter = !isExpanded && !singleSide && activeRow != null

    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <FlowSummaryStrip flow={flow} expanded={isExpanded} />

        <div
          className={`scroll min-h-0 flex-1 overflow-auto ${
            singleSide ? "block" : "grid grid-cols-2 divide-x divide-line/80"
          }`}
        >
          {(sideFilter === "all" || sideFilter === "in") && (
            <FlowColumn
              title="净流入"
              tone="in"
              items={inflow}
              maxAbs={maxInAbs}
              expanded={isExpanded}
              singleSide={singleSide}
              selectedCode={activeRow?.code || null}
              onSelect={(row) => setSelectedCode(row.code)}
              onOpenStock={onOpenStock}
            />
          )}
          {(sideFilter === "all" || sideFilter === "out") && (
            <FlowColumn
              title="净流出"
              tone="out"
              items={outflow}
              maxAbs={maxOutAbs}
              expanded={isExpanded}
              singleSide={singleSide}
              selectedCode={activeRow?.code || null}
              onSelect={(row) => setSelectedCode(row.code)}
              onOpenStock={onOpenStock}
            />
          )}
        </div>

        {/* Compact leader & breadth quick-strip at bottom of sidebar */}
        {showFooter && activeRow && (
          <div className="flex shrink-0 items-center gap-1.5 border-t border-line/80 bg-ink/55 px-2 py-1 text-[11px]">
            <span className="min-w-0 truncate font-medium text-paper">{activeRow.name}</span>
            <span className={`num shrink-0 text-[10.5px] ${toneClass(activeRow.pct)}`}>{pct(activeRow.pct)}</span>
            {activeRow.up != null && activeRow.down != null && (
              <span className="num hidden shrink-0 text-[10px] text-muted sm:inline">
                <span className="text-up">{activeRow.up}</span>/<span className="text-down">{activeRow.down}</span>
              </span>
            )}
            {activeRow.limit_up ? (
              <span className="num shrink-0 rounded bg-gold/15 px-1 py-px text-[10px] text-gold">
                {activeRow.limit_up}停
              </span>
            ) : null}
            {activeRow.leader && (
              <button
                type="button"
                className="ml-auto flex max-w-[11rem] shrink-0 items-baseline gap-1 rounded bg-panel-2 px-1.5 py-0.5 text-[11px] hover:ring-1 hover:ring-gold/50"
                onClick={() => {
                  if (activeRow.leader) onOpenStock(activeRow.leader.code, activeRow.leader.name)
                }}
                title={`点击查看领涨股 ${activeRow.leader.name} (${activeRow.leader.code})`}
              >
                <span className="shrink-0 text-[10px] text-muted">领</span>
                <span className="truncate text-paper">{activeRow.leader.name}</span>
                <span className={`num shrink-0 text-[10.5px] ${toneClass(activeRow.leader.pct)}`}>
                  {pctCompact(activeRow.leader.pct)}
                </span>
              </button>
            )}
          </div>
        )}
      </div>
    )
  }

  return (
    <>
      {renderContent(false)}
      {expanded &&
        onCloseExpanded &&
        createPortal(
          <div
            className="fixed inset-0 z-[35] flex items-center justify-center bg-black/65 p-3 sm:p-5"
            onClick={onCloseExpanded}
          >
            <div
              role="dialog"
              aria-modal="true"
              aria-label="板块主力资金净流入排行大图"
              className="flex h-[86vh] w-full max-w-6xl flex-col overflow-hidden rounded-xl border border-line bg-panel shadow-2xl"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
                <div className="flex flex-wrap items-center gap-2.5">
                  <h2 className="text-[14px] font-medium text-paper">
                    板块主力资金排行 · {kindLabel}
                  </h2>
                  {flow.updated_at && (
                    <span className="num text-[11px] text-muted">更新 {flow.updated_at.slice(11, 16)}</span>
                  )}
                  {onSideFilter && (
                    <div className="flex items-center gap-1 rounded bg-ink/70 p-0.5 ring-1 ring-line/50">
                      {([
                        ["all", "双栏对比"],
                        ["in", "只看流入"],
                        ["out", "只看流出"],
                      ] as const).map(([id, label]) => (
                        <button
                          key={id}
                          type="button"
                          className={`rounded px-2 py-0.5 text-[11px] transition-colors ${
                            sideFilter === id
                              ? id === "in"
                                ? "bg-up/20 text-up"
                                : id === "out"
                                  ? "bg-down/20 text-down"
                                  : "bg-panel-2 text-paper"
                              : "text-muted hover:text-paper"
                          }`}
                          onClick={() => onSideFilter(id)}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  )}
                  {onLimit && (
                    <div className="flex items-center gap-0.5 rounded bg-ink/70 p-0.5 text-[10px] ring-1 ring-line/50">
                      {([10, 15, 20] as const).map((n) => (
                        <button
                          key={n}
                          type="button"
                          className={`num rounded px-1.5 py-0.5 transition-colors ${
                            limit === n ? "bg-panel-2 text-paper" : "text-muted hover:text-paper"
                          }`}
                          onClick={() => onLimit(n)}
                        >
                          Top {n}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  className="rounded border border-line px-2.5 py-1 text-[12px] text-paper transition-colors hover:bg-panel-2"
                  onClick={onCloseExpanded}
                >
                  关闭
                </button>
              </div>
              <div className="flex min-h-0 flex-1 flex-col">{renderContent(true)}</div>
            </div>
          </div>,
          document.body,
        )}
    </>
  )
}
