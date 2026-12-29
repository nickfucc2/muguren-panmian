import { useEffect, useMemo, useState } from "react"
import { api } from "../api"
import { amount, pct, toneClass } from "../format"
import type { BoardLadder, Flow, FlowPlateRow, Hot, HotColumn, HotConcept, HotItem, HotMerged, Lhb, LimitReview, LimitRow, Limits, Move, Session, Unusual } from "../types"
import { FlowBoard, type FlowLimit, type FlowSideFilter } from "./FlowBoard"
import { HeaderNote } from "./HeaderNote"
import { ScoreMark } from "./ScoreMark"

const TABS = ["涨跌停", "梯队", "资金", "龙虎榜", "精灵", "热榜"] as const
type Tab = (typeof TABS)[number]

function hotNoteText(row: { note_kind?: string; reason?: string | null; board_label?: string | null; concepts?: HotConcept[] }): string {
  if (row.note_kind === "limit") {
    return [row.board_label, (row.reason || "").trim()].filter(Boolean).join(" ")
  }
  if (row.note_kind === "concept") {
    return (row.concepts || [])
      .map((item) => `${item.name} ${pct(item.pct)}`)
      .join(" · ")
  }
  return ""
}

function HotNote({
  row,
}: {
  row: { note_kind?: string; reason?: string | null; board_label?: string | null; concepts?: HotConcept[] }
}) {
  const full = hotNoteText(row)
  if (!full) return <span className="min-w-0" />
  return (
    <span className="group/hotnote relative min-w-0">
      <span className="block truncate text-[11px] leading-4 text-muted" title={full}>
        {row.note_kind === "limit" ? (
          <>
            {row.board_label ? <span className="mr-1 text-gold">{row.board_label}</span> : null}
            {(row.reason || "").trim()}
          </>
        ) : (
          (row.concepts || []).map((item, index) => (
            <span key={`${item.name}-${index}`}>
              {index > 0 ? <span className="text-muted/70"> · </span> : null}
              <span>{item.name}</span>
              <span className={`num ml-0.5 ${toneClass(item.pct)}`}>{pct(item.pct)}</span>
            </span>
          ))
        )}
      </span>
      <span className="pointer-events-none absolute left-0 top-full z-30 mt-0.5 hidden max-w-[22rem] whitespace-normal break-words rounded border border-line bg-panel-2 px-1.5 py-1 text-[11px] leading-4 text-paper shadow group-hover/hotnote:block">
        {full}
      </span>
    </span>
  )
}

function HotRankRow({
  item,
  placeholder,
  onOpen,
}: {
  item?: HotItem
  placeholder?: "empty" | "none"
  onOpen: (code: string, name: string) => void
}) {
  const name = item ? item.name : placeholder === "none" ? "暂无" : "占位"
  const nameClass = item ? "text-paper" : placeholder === "none" ? "text-muted" : "text-transparent"
  const body = (
    <>
      <span className={`num w-5 shrink-0 text-right text-[11px] leading-4 ${item ? "text-muted" : "text-transparent"}`}>
        {item ? item.rank ?? "—" : "0"}
      </span>
      <span className="min-w-0 flex-1 leading-4">
        <span className={`block truncate text-[12px] ${nameClass}`}>{name}</span>
        <span className={`num block text-[11px] ${item ? toneClass(item.pct) : "text-transparent"}`}>{item ? pct(item.pct) : "0"}</span>
      </span>
      <span className="shrink-0">
        {item ? <ScoreMark adapt={item.adapt} /> : <span className="text-transparent">—</span>}
      </span>
    </>
  )
  const className = "flex h-10 w-full min-w-0 items-center gap-1 border-b border-b-line/50 px-2 py-1 text-left"
  if (!item) return <div className={className} aria-hidden={placeholder !== "none"}>{body}</div>
  return (
    <button
      type="button"
      className={`${className} hover:bg-panel-2`}
      title={item.hint || undefined}
      onClick={() => onOpen(item.code, item.name)}
    >
      {body}
    </button>
  )
}

function HotColumnBoard({
  columns,
  onOpen,
}: {
  columns: HotColumn[]
  onOpen: (code: string, name: string) => void
}) {
  // 每列固定统一行高（h-10），短榜用透明空行补齐，保证三列名次和分隔线严格水平对齐。
  const rowCount = Math.max(1, ...columns.map((column) => column.items.length))
  return (
    <div
      className="grid w-full min-w-0"
      style={{ gridTemplateColumns: `repeat(${Math.max(columns.length, 1)}, minmax(0, 1fr))` }}
    >
      {columns.map((column, index) => (
        <div key={column.id} className={`min-w-0 ${index > 0 ? "border-l border-l-line" : ""}`}>
          <div
            className="sticky top-0 z-10 flex items-center justify-between gap-1 border-b border-b-line bg-panel px-2 py-1"
            title={column.note || undefined}
          >
            <span className="truncate text-[12px] font-medium text-gold">{column.name}</span>
            {column.items.length === 0 && column.note ? (
              <span className="truncate text-[10px] text-muted">{column.note}</span>
            ) : (
              <span className="num shrink-0 text-[10px] text-muted">{column.items.length}</span>
            )}
          </div>
          {Array.from({ length: rowCount }, (_, row) => {
            const item = column.items[row]
            return (
              <HotRankRow
                key={item ? `${column.id}-${item.code}` : `${column.id}-gap-${row}`}
                item={item}
                placeholder={column.items.length === 0 && row === 0 ? "none" : "empty"}
                onOpen={onOpen}
              />
            )
          })}
        </div>
      ))}
    </div>
  )
}

function MoveList({ items, onOpen }: { items: Move[]; onOpen: (code: string, name: string) => void }) {
  if (items.length === 0) return <p className="px-3 py-3 text-sm text-muted">这一栏暂时没有记录</p>
  return (
    <ul className="divide-y divide-line/70">
      {items.map((item, index) => (
        <li key={`${item.code}-${item.kind}-${item.time}-${index}`}>
          <button type="button" className="flex w-full items-baseline gap-2 px-3 py-1.5 text-left text-[13px] hover:bg-panel-2" onClick={() => onOpen(item.code, item.name)}>
            <span className="num w-16 shrink-0 text-[11px] text-muted">{item.time || "—"}</span>
            <span className="w-16 shrink-0 text-gold">{item.kind}</span>
            <span className="truncate">{item.name}</span>
            <span className="ml-auto truncate text-[11px] text-muted">{item.detail}</span>
            {item.strength != null && <span className="num shrink-0 text-[11px] text-muted" title="强度">强度 {Math.round(item.strength)}</span>}
            {item.pct != null && <span className={`num ${toneClass(item.pct)}`}>{pct(item.pct)}</span>}
          </button>
        </li>
      ))}
    </ul>
  )
}

const OTHER_THEME_GROUP = "其他（独立逻辑）"
type PoolView = "theme" | "industry" | "time"

function LimitPoolRow({
  row,
  poolView,
  isOtherGroup,
  poolTimeTitle,
  onOpen,
}: {
  row: LimitRow
  poolView: PoolView
  isOtherGroup?: boolean
  poolTimeTitle: string
  onOpen: (code: string, name: string) => void
}) {
  const grouped = poolView !== "time"
  const reason = (row.reason || "").trim()
  const tagText =
    poolView === "industry"
      ? (row.sw1_name || row.industry || "")
      : (row.theme_label || row.sw1_name || row.industry || "")
  const showTag = (!grouped || (isOtherGroup && !reason)) && Boolean(tagText)
  return (
    <button
      type="button"
      className={`flex w-full min-w-0 items-baseline gap-1.5 text-left text-[12px] hover:bg-panel-2 ${grouped ? "px-3 py-0.5" : "px-2 py-0.5"}`}
      onClick={() => onOpen(row.code, row.name)}
    >
      <span className="num w-11 shrink-0 text-[11px] text-muted" title={poolTimeTitle}>{row.first_time?.slice(0, 5) || "—"}</span>
      <span className="shrink-0 whitespace-nowrap">{row.name}</span>
      {row.board_label ? <span className="shrink-0 text-[11px] text-gold">{row.board_label}</span> : null}
      {reason ? (
        <span className="group/reason relative min-w-0 flex-1">
          <span className="block truncate text-[11px] text-muted" title={reason}>{reason}</span>
          <span className="pointer-events-none absolute left-0 top-full z-30 mt-0.5 hidden max-w-[18rem] whitespace-normal break-words rounded border border-line bg-panel-2 px-1.5 py-1 text-[11px] leading-4 text-paper shadow group-hover/reason:block">
            {reason}
          </span>
        </span>
      ) : (
        <span className="min-w-0 flex-1" />
      )}
      <span className={`num shrink-0 ${toneClass(row.pct)}`}>{pct(row.pct)}</span>
      {showTag ? (
        <span className="max-w-[5.5rem] shrink-0 truncate whitespace-nowrap text-[11px] text-muted" title={tagText}>{tagText}</span>
      ) : null}
    </button>
  )
}

function ReviewBlock({
  review,
  zt,
  poolView,
  onSelectBoard,
}: {
  review: LimitReview | undefined
  zt: LimitRow[] | undefined
  poolView: PoolView
  onSelectBoard?: (id: string, name: string, kind: "industry" | "concept") => void
}) {
  const sw1Rows = useMemo(() => {
    const grouped = new Map<string, { name: string; boardId: string; stocks: LimitRow[] }>()
    for (const row of zt || []) {
      const name = row.sw1_name || row.industry || "未分类"
      const cur = grouped.get(name)
      if (cur) {
        cur.stocks.push(row)
        if (!cur.boardId && row.sw1_id) cur.boardId = row.sw1_id
      } else {
        grouped.set(name, { name, boardId: row.sw1_id || "", stocks: [row] })
      }
    }
    return [...grouped.values()]
      .map((entry) => ({
        name: entry.name,
        board_id: entry.boardId,
        count: entry.stocks.length,
        stocks: [...entry.stocks].sort(
          (a, b) => (a.first_time || "99:99").localeCompare(b.first_time || "99:99") || (b.boards || 0) - (a.boards || 0),
        ),
      }))
      .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, "zh"))
  }, [zt])

  if (!review) return null
  const useIndustry = poolView === "industry"
  const rows = useIndustry
    ? sw1Rows
    : (review.by_theme && review.by_theme.length ? review.by_theme : review.by_industry || [])
  const targetKind: "industry" | "concept" = useIndustry ? "industry" : "concept"
  return (
    <div className="border-t border-line px-2 py-2">
      <p className="mb-1 text-[12px] text-paper">{useIndustry ? "涨停行业分布（申万一级）" : "涨停题材分布"}</p>
      <ul className="space-y-1 text-[12px]">
        {rows.slice(0, 12).map((row) => (
          <li key={row.name} className="text-muted">
            {row.board_id && onSelectBoard ? (
              <button
                type="button"
                className="text-paper underline decoration-line underline-offset-2 hover:text-gold hover:decoration-gold"
                onClick={() => onSelectBoard(row.board_id!, row.name, targetKind)}
              >
                {row.name}
              </button>
            ) : (
              <span className="text-paper">{row.name}</span>
            )}
            {" "}· {row.count} 只
            <span className="ml-1 text-muted/80">
              {row.stocks.slice(0, 4).map((stock) => stock.name).join("、") || "—"}
            </span>
          </li>
        ))}
        {rows.length === 0 && <li className="text-muted">暂无分布</li>}
      </ul>
    </div>
  )
}

export function SidePanel({
  session,
  board,
  onOpen,
  onSelectBoard,
  onSelectFlowBoard,
  onTabChange,
}: {
  session: Session | null
  board: { id: string; name: string } | null
  onOpen: (code: string, name: string) => void
  onSelectBoard?: (id: string, name: string, kind: "industry" | "concept") => void
  onSelectFlowBoard?: (row: FlowPlateRow) => void
  onTabChange?: (tab: Tab) => void
}) {
  const [tab, setTab] = useState<Tab>("涨跌停")

  function pickTab(next: Tab) {
    setTab(next)
    onTabChange?.(next)
  }
  const [limits, setLimits] = useState<Limits | null>(null)
  const [flow, setFlow] = useState<Flow | null>(null)
  const [lhb, setLhb] = useState<Lhb | null>(null)
  const [unusual, setUnusual] = useState<Unusual | null>(null)
  const [hot, setHot] = useState<Hot | null>(null)
  const [hotError, setHotError] = useState("")
  const [hotView, setHotView] = useState<"columns" | "merged">("columns")
  const [poolTab, setPoolTab] = useState<"zt" | "zb" | "dt">("zt")
  const [poolView, setPoolView] = useState<PoolView>("theme")
  // 分组模式默认全部展开；点分类名只收起/再展开这一组。
  const [collapsedGroups, setCollapsedGroups] = useState<string[]>([])
  const [ladderScope, setLadderScope] = useState<"market" | "board">("market")
  const [boardLadder, setBoardLadder] = useState<BoardLadder | null>(null)
  const [boardLadderError, setBoardLadderError] = useState("")
  const [limitsError, setLimitsError] = useState("")
  const [lhbError, setLhbError] = useState("")
  const [unusualError, setUnusualError] = useState("")
  const [unusualScope, setUnusualScope] = useState<"market" | "board">("market")
  const [flowError, setFlowError] = useState("")
  const [flowKind, setFlowKind] = useState<"industry" | "concept">("concept")
  const [flowSide, setFlowSide] = useState<FlowSideFilter>("in")
  const [flowLimit, setFlowLimit] = useState<FlowLimit>(15)
  const [flowExpanded, setFlowExpanded] = useState(false)

  const heavy = session?.polls.heavy
  const phase = session?.phase
  const boardId = board?.id || ""

  useEffect(() => {
    if (!heavy) return
    let dead = false
    let timer = 0
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 1500)
        return
      }
      let limitsPending = false
      const take = async <T,>(path: string, apply: (data: T) => void, fail: (message: string) => void) => {
        try {
          const res = await api<T>(path)
          if (dead) return null
          apply(res.data)
          fail("")
          return res.data
        } catch (err) {
          if (!dead) fail(err instanceof Error ? err.message : "加载失败")
          return null
        }
      }
      const unusualPath =
        unusualScope === "board" && boardId
          ? `/api/unusual?node=${encodeURIComponent(boardId)}`
          : "/api/unusual"
      const [limitsData] = await Promise.all([
        take<Limits>("/api/limits", setLimits, setLimitsError),
        take<Lhb>("/api/lhb", setLhb, setLhbError),
        take<Unusual>(unusualPath, setUnusual, setUnusualError),
      ])
      if (limitsData?.themes_pending) limitsPending = true
      if (!dead) {
        const nextMs = limitsPending ? Math.min(heavy * 1000, 2500) : heavy * 1000
        timer = window.setTimeout(run, nextMs)
      }
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [heavy, phase, unusualScope, boardId])
  useEffect(() => {
    if (!heavy || tab !== "梯队" || ladderScope !== "board" || !boardId) return
    let dead = false
    let timer = 0
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 1500)
        return
      }
      try {
        const res = await api<BoardLadder>(`/api/ladder?node=${encodeURIComponent(boardId)}`)
        if (dead) return
        setBoardLadder(res.data)
        setBoardLadderError("")
      } catch (err) {
        if (!dead) {
          setBoardLadder(null)
          setBoardLadderError(err instanceof Error ? err.message : "板块梯队加载失败")
        }
      }
      if (!dead) timer = window.setTimeout(run, heavy * 1000)
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [boardId, heavy, ladderScope, phase, tab])

  useEffect(() => {
    if (!heavy || tab !== "资金") return
    let dead = false
    let timer = 0
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 1500)
        return
      }
      try {
        const res = await api<Flow>(`/api/flow?kind=${flowKind}`)
        if (dead) return
        setFlow(res.data)
        setFlowError("")
      } catch (err) {
        if (!dead) setFlowError(err instanceof Error ? err.message : "资金流向加载失败")
      }
      if (!dead) timer = window.setTimeout(run, Math.max(15, heavy) * 1000)
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [tab, heavy, phase, flowKind])

  useEffect(() => {
    if (!heavy || tab !== "热榜") return
    let dead = false
    let timer = 0
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 1500)
        return
      }
      try {
        const path = boardId ? `/api/hot?node=${encodeURIComponent(boardId)}` : "/api/hot"
        const res = await api<Hot>(path)
        if (dead) return
        setHot(res.data)
        setHotError("")
        if (!dead) timer = window.setTimeout(run, res.data.notes_pending ? 1200 : heavy * 1000)
        return
      } catch (err) {
        if (!dead) setHotError(err instanceof Error ? err.message : "热榜加载失败")
      }
      if (!dead) timer = window.setTimeout(run, heavy * 1000)
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [tab, heavy, phase, boardId])

  const pool = poolTab === "zt" ? limits?.zt : poolTab === "zb" ? limits?.zb : limits?.dt
  const poolTimeTitle = poolTab === "dt" ? "跌停时间" : "首封时间"
  const poolGroups = useMemo(() => {
    if (poolView === "time") return []
    const grouped = new Map<string, { name: string; boardId: string; boardKind: "industry" | "concept"; rows: LimitRow[] }>()
    for (const row of pool || []) {
      const key =
        poolView === "theme"
          ? (row.theme_group || OTHER_THEME_GROUP)
          : (row.sw1_name || row.industry || "未分类")
      const bId = poolView === "theme" ? (row.theme_board_id || "") : (row.sw1_id || "")
      const bKind: "industry" | "concept" = poolView === "theme" ? "concept" : "industry"
      const cur = grouped.get(key)
      if (cur) {
        cur.rows.push(row)
        if (!cur.boardId && bId) cur.boardId = bId
      } else {
        grouped.set(key, { name: key, boardId: bId, boardKind: bKind, rows: [row] })
      }
    }
    const maxBoards = (rows: LimitRow[]) => rows.reduce((best, r) => Math.max(best, r.boards || 0), 0)
    return [...grouped.values()]
      .map((entry) => ({
        ...entry,
        rows: [...entry.rows].sort(
          (a, b) => (a.first_time || "99:99").localeCompare(b.first_time || "99:99") || (b.boards || 0) - (a.boards || 0),
        ),
      }))
      .sort((a, b) => {
        const aOther = a.name === OTHER_THEME_GROUP ? 1 : 0
        const bOther = b.name === OTHER_THEME_GROUP ? 1 : 0
        if (aOther !== bOther) return aOther - bOther
        if (b.rows.length !== a.rows.length) return b.rows.length - a.rows.length
        const mb = maxBoards(b.rows) - maxBoards(a.rows)
        if (mb !== 0) return mb
        return a.name.localeCompare(b.name, "zh")
      })
  }, [pool, poolView])

  return (
    <section className="flex min-h-0 min-w-0 flex-1 flex-col rounded-md border border-line bg-panel">
      <div className="flex shrink-0 flex-wrap gap-1 border-b border-line px-1.5 py-1">
        {TABS.map((item) => (
          <button
            key={item}
            type="button"
            className={`rounded px-2 py-1.5 text-[12px] sm:px-1.5 sm:py-0.5 ${tab === item ? "bg-panel-2 text-paper" : "text-muted"}`}
            onClick={() => pickTab(item)}
          >
            {item}
          </button>
        ))}
      </div>
      <div className={`scroll min-h-0 w-full max-w-full flex-1 ${tab === "资金" ? "flex flex-col overflow-hidden" : "overflow-auto"}`}>
        {limitsError && (tab === "涨跌停" || tab === "梯队") && <p className="px-3 py-2 text-[12px] text-up">{limitsError}</p>}
        {tab === "涨跌停" && (
          <div>
            <div className="flex flex-wrap items-center gap-1 px-2 py-1 text-[12px]">
              {([
                ["zt", `涨停 ${limits?.zt_total ?? "—"}`],
                ["zb", `炸板 ${limits?.zb_total ?? "—"}`],
                ["dt", `跌停 ${limits?.dt_total ?? "—"}`],
              ] as const).map(([id, label]) => (
                <button key={id} type="button" className={`rounded px-2 py-0.5 ${poolTab === id ? "bg-ink text-paper" : "text-muted"}`} onClick={() => { setPoolTab(id); setCollapsedGroups([]) }}>
                  {label}
                </button>
              ))}
              <div className="ml-auto flex gap-1">
                {([
                  ["theme", "按题材"],
                  ["industry", "按行业"],
                  ["time", "按时间"],
                ] as const).map(([view, label]) => (
                  <button
                    key={view}
                    type="button"
                    className={`rounded px-1.5 py-0.5 text-[11px] ${poolView === view ? "bg-ink text-paper" : "bg-panel-2/50 text-muted/70"}`}
                    onClick={() => {
                      setPoolView(view)
                      setCollapsedGroups([])
                    }}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <p className="px-2 pb-1 text-[11px] leading-4 text-muted">{limits?.note}</p>
            {(pool || []).length === 0 && <p className="px-3 py-4 text-sm text-muted">{limits ? "这一池今天没有股票" : "加载中"}</p>}
            {poolView !== "time" ? (
              <ul>
                {poolGroups.map((group) => {
                  const collapsed = collapsedGroups.includes(group.name)
                  const isOther = group.name === OTHER_THEME_GROUP
                  return (
                  <li key={group.name} className="border-t border-line/70">
                    <div className="flex w-full items-center gap-1.5 px-2 py-1 text-[12px] hover:bg-panel-2">
                      <button
                        type="button"
                        className="flex min-w-0 flex-1 items-center gap-2 text-left"
                        title={collapsed ? "展开这一组" : "收起这一组"}
                        onClick={() => setCollapsedGroups((current) => (
                          current.includes(group.name) ? current.filter((item) => item !== group.name) : [...current, group.name]
                        ))}
                      >
                        <span className={`min-w-0 flex-1 truncate ${isOther ? "text-muted" : "text-paper"}`}>{group.name}</span>
                        <span className="num shrink-0 text-gold">{group.rows.length}家</span>
                      </button>
                      {group.boardId && onSelectBoard ? (
                        <button
                          type="button"
                          className="shrink-0 rounded border border-line/80 bg-ink/60 px-1.5 py-px text-[10px] leading-4 text-muted transition-colors hover:border-gold/60 hover:text-gold"
                          title={`在右侧打开「${group.name}」成分股`}
                          onClick={(event) => {
                            event.stopPropagation()
                            onSelectBoard(group.boardId, group.name, group.boardKind)
                          }}
                        >
                          看板块
                        </button>
                      ) : null}
                    </div>
                    {!collapsed && (
                      <ul className="bg-ink/40">
                        {group.rows.map((row) => (
                          <li key={row.code}>
                            <LimitPoolRow
                              row={row}
                              poolView={poolView}
                              isOtherGroup={isOther}
                              poolTimeTitle={poolTimeTitle}
                              onOpen={onOpen}
                            />
                          </li>
                        ))}
                      </ul>
                    )}
                  </li>
                  )
                })}
              </ul>
            ) : (
              <ul>
                {(pool || []).map((row) => (
                  <li key={row.code}>
                    <LimitPoolRow row={row} poolView="time" poolTimeTitle={poolTimeTitle} onOpen={onOpen} />
                  </li>
                ))}
              </ul>
            )}
            <div className="px-3 pb-1 pt-3 text-[12px] text-gold">涨停复盘表</div>
            <ReviewBlock
              review={limits?.review}
              zt={limits?.zt}
              poolView={poolView}
              onSelectBoard={onSelectBoard}
            />
            {!limits?.review && <p className="px-3 pb-3 text-[12px] text-muted">涨停池加载后会在这里展开板块分布。</p>}
          </div>
        )}
        {tab === "梯队" && (
          <div className="space-y-2 px-2 py-1.5">
            <div className="flex gap-1 text-[12px]">
              {([
                ["market", "全市场"],
                ["board", "板块内"],
              ] as const).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  className={`rounded px-2 py-0.5 ${ladderScope === id ? "bg-ink text-paper" : "bg-panel-2/50 text-muted/70"}`}
                  onClick={() => setLadderScope(id)}
                >
                  {label}
                </button>
              ))}
            </div>
            {ladderScope === "market" ? (
              <>
                <p className="text-[11px] leading-4 text-muted">全市场今天的涨停，按连板高度排。</p>
                {(limits?.ladder || []).length === 0 && <p className="text-sm text-muted">{limits ? "今天没有涨停梯队" : "加载中"}</p>}
                {(limits?.ladder || []).map((group) => (
                  <div key={group.key}>
                    <div className="mb-1 text-[12px] text-gold">{group.label} · {group.count}</div>
                    <div className="flex flex-wrap gap-1.5">
                      {group.stocks.map((stock) => (
                        <button key={stock.code} type="button" className="rounded-md bg-ink px-2 py-1 text-[12px] hover:bg-panel-2" onClick={() => onOpen(stock.code, stock.name)}>
                          {stock.name}
                          <span className="num ml-1 text-muted">{stock.first_time?.slice(0, 5)}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </>
            ) : (
              <>
                <p className="text-[11px] leading-4 text-muted">
                  {board ? `当前板块：${board.name}。${boardLadder?.note || ""}` : "先在左侧点一个申万或概念板块。"}
                </p>
                {boardLadderError && <p className="text-[12px] text-up">{boardLadderError}</p>}
                {board && !boardLadderError && boardLadder?.node !== board.id && <p className="text-sm text-muted">加载中</p>}
                {board && boardLadder?.node === board.id && boardLadder.ladder.length === 0 && (
                  <p className="text-sm text-muted">{board.name} 今天没有涨停</p>
                )}
                {board && boardLadder?.node === board.id && boardLadder.ladder.map((group) => (
                  <div key={group.key}>
                    <div className="mb-1 text-[12px] text-gold">{group.label} · {group.count}</div>
                    <div className="flex flex-wrap gap-1.5">
                      {group.stocks.map((stock) => (
                        <button key={stock.code} type="button" className="rounded-md bg-ink px-2 py-1 text-[12px] hover:bg-panel-2" onClick={() => onOpen(stock.code, stock.name)}>
                          {stock.name}
                          <span className="num ml-1 text-muted">{stock.first_time?.slice(0, 5)}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </>
            )}
          </div>
        )}
        {tab === "资金" && (
          <div className="flex min-h-0 flex-1 flex-col">
            <div className="flex shrink-0 flex-wrap items-center gap-1 border-b border-line/60 px-2 py-1 text-[12px]">
              {([
                ["concept", "概念"],
                ["industry", "行业"],
              ] as const).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  className={`rounded px-2 py-0.5 ${flowKind === id ? "bg-ink text-paper" : "text-muted hover:text-paper"}`}
                  onClick={() => setFlowKind(id)}
                >
                  {label}
                </button>
              ))}
              <span className="mx-0.5 h-3 w-px bg-line" aria-hidden="true" />
              {([
                ["in", "流入"],
                ["out", "流出"],
                ["all", "双栏"],
              ] as const).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  className={`rounded px-1.5 py-0.5 text-[11px] ${
                    flowSide === id
                      ? id === "in"
                        ? "bg-up/20 text-up"
                        : id === "out"
                          ? "bg-down/20 text-down"
                          : "bg-panel-2 text-paper"
                      : "text-muted hover:text-paper"
                  }`}
                  onClick={() => setFlowSide(id)}
                >
                  {label}
                </button>
              ))}
              <div className="ml-auto flex items-center gap-1">
                <div className="flex items-center gap-0.5 rounded bg-ink/70 p-0.5 text-[10px]">
                  {([10, 15, 20] as const).map((n) => (
                    <button
                      key={n}
                      type="button"
                      className={`num rounded px-1 py-px ${
                        flowLimit === n ? "bg-panel-2 text-paper" : "text-muted hover:text-paper"
                      }`}
                      onClick={() => setFlowLimit(n)}
                      title={`每列显示前 ${n} 个板块`}
                    >
                      {n}
                    </button>
                  ))}
                </div>
                <HeaderNote
                  lines={[
                    { text: flow?.note || "财联社主力净流入（超大单+大单）；盘中实时刷新，收盘后展示最近交易日榜单" },
                    { text: "左列为主力净流入 Top，右列为主力净流出 Top；底部速览条与大图支持直接点击领涨股查看个股详情。", tone: "yellow" as const },
                    ...(flow?.updated_at ? [{ text: `更新时间：${flow.updated_at}`, tone: "blue" as const }] : []),
                  ]}
                >
                  <button
                    type="button"
                    className="inline-flex h-5 w-5 items-center justify-center rounded text-[11px] text-muted hover:bg-panel-2 hover:text-paper"
                    aria-label="资金口径说明"
                  >
                    ?
                  </button>
                </HeaderNote>
                {flow && ((flow.inflow?.length ?? 0) > 0 || (flow.outflow?.length ?? 0) > 0) && (
                  <button
                    type="button"
                    className="rounded border border-line/80 px-1.5 py-0.5 text-[11px] text-muted hover:bg-panel-2 hover:text-paper"
                    onClick={() => setFlowExpanded(true)}
                    title="放大查看完整双栏资金榜（含涨停家数与可点击领涨股）"
                  >
                    大图
                  </button>
                )}
              </div>
            </div>
            {flowError && <p className="shrink-0 px-3 py-1 text-[12px] text-up">{flowError}</p>}
            {!flow && !flowError && <p className="px-3 py-4 text-sm text-muted">加载中</p>}
            {flow && (
              <FlowBoard
                flow={flow}
                kindLabel={flowKind === "industry" ? "行业" : "概念"}
                sideFilter={flowSide}
                limit={flowLimit}
                activeBoardId={board?.id || null}
                onSideFilter={setFlowSide}
                onLimit={setFlowLimit}
                onSelectBoard={onSelectFlowBoard}
                onOpenStock={onOpen}
                expanded={flowExpanded}
                onCloseExpanded={() => setFlowExpanded(false)}
              />
            )}
          </div>
        )}
        {tab === "龙虎榜" && (
          <div>
            {lhbError && <p className="px-3 py-2 text-[12px] text-up">{lhbError}</p>}
            <p className="px-3 py-2 text-[11px] text-muted">{lhb?.source} {lhb?.date}</p>
            {lhb && lhb.items.length === 0 && <p className="px-3 py-4 text-sm text-muted">{lhb.empty || "这一交易日没有龙虎榜"}</p>}
            <ul>
              {(lhb?.items || []).map((row, index) => (
                <li key={`${row.code}-${index}`}>
                  <button type="button" className="block w-full px-3 py-1.5 text-left hover:bg-panel-2" onClick={() => onOpen(row.code, row.name)}>
                    <span className="flex items-baseline gap-2 text-[13px]">
                      <span>{row.name}</span>
                      <span className={`num ${toneClass(row.pct)}`}>{pct(row.pct)}</span>
                      <span className={`num ml-auto ${toneClass(row.net)}`}>{amount(row.net)}</span>
                    </span>
                    <span className="block text-[11px] text-muted">{row.reason}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {tab === "精灵" && (
          <div>
            <div className="flex flex-wrap items-center gap-1 px-2 py-1 text-[12px]">
              {([
                ["market", "全市场"],
                ["board", "板块内"],
              ] as const).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  className={`rounded px-2 py-0.5 ${unusualScope === id ? "bg-ink text-paper" : "text-muted"}`}
                  onClick={() => setUnusualScope(id)}
                >
                  {label}
                </button>
              ))}
              {unusualScope === "board" && (
                <span className="text-[11px] text-muted">
                  {board ? `当前：${board.name}` : "先在左侧点一个板块"}
                </span>
              )}
            </div>
            {unusualError && <p className="px-3 py-2 text-[12px] text-up">{unusualError}</p>}
            <p className="px-3 py-2 text-[11px] leading-5 text-muted">{unusual?.live_note}</p>
            <div className="px-3 text-[12px] text-gold">刚刚 · 已按强度去重排序</div>
            <MoveList items={unusual?.live || []} onOpen={onOpen} />
            <p className="px-3 py-2 text-[11px] leading-5 text-muted">{unusual?.scan_note}</p>
            <div className="px-3 text-[12px] text-gold">{unusual?.mode === "live" ? "当前扫描" : "收盘扫描"} · 已降噪</div>
            <MoveList items={unusual?.scan || []} onOpen={onOpen} />
          </div>
        )}
        {tab === "热榜" && (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-1 px-2 pt-2 text-[12px]">
              {([
                ["columns", "三列对照"],
                ["merged", "合并+适配度"],
              ] as const).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  className={`rounded px-2 py-0.5 ${hotView === id ? "bg-ink text-paper" : "text-muted"}`}
                  onClick={() => setHotView(id)}
                >
                  {label}
                </button>
              ))}
            </div>
            {hot?.note ? <p className="px-3 text-[11px] leading-5 text-muted">{hot.note}</p> : null}
            {hotError && <p className="px-3 text-[12px] text-up">{hotError}</p>}
            {(hot?.errors || []).map((err) => (
              <p key={err} className="px-3 text-[11px] text-muted">{err}</p>
            ))}
            {hotView === "columns" && (
              <HotColumnBoard
                columns={
                  hot?.columns?.length
                    ? hot.columns
                    : [
                        { id: "eastmoney", name: "东财人气", note: "", items: [] },
                        { id: "guba", name: "股吧热股", note: "", items: [] },
                        { id: "ths", name: "同花顺热榜", note: "", items: [] },
                      ]
                }
                onOpen={onOpen}
              />
            )}
            {hotView === "merged" && (
              <div className="px-1 pb-2">
                <div className="grid grid-cols-[minmax(4.6rem,5.8rem)_minmax(0,1fr)_repeat(3,2.2rem)_3.2rem] gap-1 border-b border-line px-2 py-1 text-[10px] text-muted">
                  <span>股票</span>
                  <span>原因 / 概念</span>
                  <span className="text-center">东财</span>
                  <span className="text-center">股吧</span>
                  <span className="text-center">同花</span>
                  <span className="text-right">适配度</span>
                </div>
                <ul>
                  {(hot?.merged || []).map((row: HotMerged) => (
                    <li key={row.code}>
                      <button
                        type="button"
                        className="grid w-full grid-cols-[minmax(4.6rem,5.8rem)_minmax(0,1fr)_repeat(3,2.2rem)_3.2rem] items-center gap-1 px-2 py-1.5 text-left hover:bg-panel-2"
                        onClick={() => onOpen(row.code, row.name)}
                      >
                        <span className="min-w-0">
                          <span className="block truncate text-[12px]">{row.name}</span>
                          <span className={`num text-[11px] ${toneClass(row.pct)}`}>{pct(row.pct)}</span>
                        </span>
                        <HotNote row={row} />
                        <span className="num text-center text-[11px] text-muted">{row.eastmoney ?? "—"}</span>
                        <span className="num text-center text-[11px] text-muted">{row.guba ?? "—"}</span>
                        <span className="num text-center text-[11px] text-muted">{row.ths ?? "—"}</span>
                        <span className="justify-self-end"><ScoreMark adapt={row.adapt} /></span>
                      </button>
                    </li>
                  ))}
                </ul>
                {(hot?.merged || []).length === 0 && <p className="px-3 py-4 text-sm text-muted">热榜合并表加载中</p>}
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  )
}
