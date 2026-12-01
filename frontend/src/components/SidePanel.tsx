import { useEffect, useMemo, useState } from "react"
import { api } from "../api"
import { amount, pct, toneClass } from "../format"
import type { BoardLadder, Flow, Lhb, LimitReview, LimitRow, Limits, Move, Recap, Session, Unusual } from "../types"

const TABS = ["涨跌停", "梯队", "资金", "龙虎榜", "精灵", "复盘"] as const
type Tab = (typeof TABS)[number]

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

function ReviewBlock({ review, onOpen }: { review: LimitReview | undefined; onOpen: (code: string, name: string) => void }) {
  if (!review) return null
  return (
    <div className="space-y-3 border-t border-line px-2 py-2">
      <div>
        <p className="mb-1 text-[12px] text-paper">连板高度</p>
        <ul className="space-y-1 text-[12px]">
          {(review.by_height || []).map((row) => (
            <li key={row.label || row.key} className="text-muted">
              <span className="text-paper">{row.label}</span> · {row.count ?? row.stocks?.length ?? 0} 只
              <span className="ml-1 text-muted/80">
                {(row.stocks || []).slice(0, 6).map((stock) => stock.name).join("、") || "—"}
              </span>
            </li>
          ))}
          {(review.by_height || []).length === 0 && <li className="text-muted">暂无高度分布</li>}
        </ul>
      </div>
      <div>
        <p className="mb-1 text-[12px] text-paper">涨停板块分布</p>
        <ul className="space-y-1 text-[12px]">
          {(review.by_industry || []).slice(0, 12).map((row) => (
            <li key={row.name} className="text-muted">
              <span className="text-paper">{row.name}</span> · {row.count} 只
              <span className="ml-1 text-muted/80">
                {row.stocks.slice(0, 4).map((stock) => stock.name).join("、") || "—"}
              </span>
            </li>
          ))}
          {(review.by_industry || []).length === 0 && <li className="text-muted">暂无板块分布</li>}
        </ul>
      </div>
      <div>
        <p className="mb-1 text-[12px] text-paper">首封时间</p>
        <ul>
          {(review.by_time || []).slice(0, 24).map((row) => (
            <li key={`${row.code}-${row.first_time}`}>
              <button
                type="button"
                className="flex w-full items-center gap-2 border-t border-line/50 px-0.5 py-1 text-left text-[12px] hover:bg-panel-2"
                onClick={() => onOpen(row.code, row.name)}
              >
                <span className="num w-12 shrink-0 text-muted">{row.first_time || "—"}</span>
                <span className="min-w-0 flex-1 truncate text-paper">{row.name}</span>
                <span className="shrink-0 text-gold">{row.boards ? `${row.boards}板` : "—"}</span>
                <span className="w-16 shrink-0 truncate text-right text-muted">{row.industry || "—"}</span>
              </button>
            </li>
          ))}
          {(review.by_time || []).length === 0 && <li className="py-2 text-[12px] text-muted">暂无首封时间</li>}
        </ul>
      </div>
    </div>
  )
}

export function SidePanel({
  session,
  board,
  onOpen,
}: {
  session: Session | null
  board: { id: string; name: string } | null
  onOpen: (code: string, name: string) => void
}) {
  const [tab, setTab] = useState<Tab>("涨跌停")
  const [limits, setLimits] = useState<Limits | null>(null)
  const [flow, setFlow] = useState<Flow | null>(null)
  const [flowKind, setFlowKind] = useState<"board" | "industry" | "concept" | "stock">("board")
  const [lhb, setLhb] = useState<Lhb | null>(null)
  const [unusual, setUnusual] = useState<Unusual | null>(null)
  const [recap, setRecap] = useState<Recap | null>(null)
  const [poolTab, setPoolTab] = useState<"zt" | "zb" | "dt">("zt")
  const [poolGrouped, setPoolGrouped] = useState(true)
  // 按分类默认全部展开；点分类名只收起/再展开这一组。
  const [collapsedGroups, setCollapsedGroups] = useState<string[]>([])
  const [ladderScope, setLadderScope] = useState<"market" | "board">("market")
  const [boardLadder, setBoardLadder] = useState<BoardLadder | null>(null)
  const [boardLadderError, setBoardLadderError] = useState("")
  const [limitsError, setLimitsError] = useState("")
  const [lhbError, setLhbError] = useState("")
  const [unusualError, setUnusualError] = useState("")
  const [unusualScope, setUnusualScope] = useState<"market" | "board">("market")
  const [flowError, setFlowError] = useState("")

  const heavy = session?.polls.heavy
  const phase = session?.phase
  const recapReady = session?.recap_ready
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
      const take = async <T,>(path: string, apply: (data: T) => void, fail: (message: string) => void) => {
        try {
          const res = await api<T>(path)
          if (dead) return
          apply(res.data)
          fail("")
        } catch (err) {
          if (!dead) fail(err instanceof Error ? err.message : "加载失败")
        }
      }
      const unusualPath =
        unusualScope === "board" && boardId
          ? `/api/unusual?node=${encodeURIComponent(boardId)}`
          : "/api/unusual"
      await Promise.all([
        take<Limits>("/api/limits", setLimits, setLimitsError),
        take<Lhb>("/api/lhb", setLhb, setLhbError),
        take<Unusual>(unusualPath, setUnusual, setUnusualError),
      ])
      if (!dead) timer = window.setTimeout(run, heavy * 1000)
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
    if (flowKind === "board" && !boardId) {
      setFlow({
        kind: "board",
        source: "",
        items: [],
        note: "先在左侧点一个申万或概念板块，这里按该板块成分成交额给出 TOP。公开主力净流入对申万成分不可用，净流入列留空。",
        node: null,
        name: null,
        total_amount: null,
      })
      setFlowError("")
      return
    }
    let dead = false
    const path =
      flowKind === "board"
        ? `/api/flow?kind=board&node=${encodeURIComponent(boardId)}`
        : `/api/flow?kind=${flowKind}`
    api<Flow>(path)
      .then((res) => {
        if (!dead) {
          setFlow(res.data)
          setFlowError("")
        }
      })
      .catch((err: unknown) => {
        if (!dead) {
          setFlow(null)
          setFlowError(err instanceof Error ? err.message : "资金流向加载失败")
        }
      })
    return () => {
      dead = true
    }
  }, [flowKind, tab, heavy, phase, boardId])

  useEffect(() => {
    if (!recapReady) return
    let dead = false
    api<Recap>("/api/recap")
      .then((res) => {
        if (!dead) setRecap(res.data)
      })
      .catch((err: unknown) => {
        if (!dead) setRecap({ ready: false, message: err instanceof Error ? err.message : "复盘生成失败" })
      })
    return () => {
      dead = true
    }
  }, [recapReady, phase])

  const pool = poolTab === "zt" ? limits?.zt : poolTab === "zb" ? limits?.zb : limits?.dt
  const industryGroups = useMemo(() => {
    const grouped = new Map<string, LimitRow[]>()
    for (const row of pool || []) {
      const key = row.industry || "未分类"
      const list = grouped.get(key)
      if (list) list.push(row)
      else grouped.set(key, [row])
    }
    return [...grouped.entries()].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0], "zh"))
  }, [pool])

  return (
    <section className="flex min-h-0 flex-1 flex-col rounded-md border border-line bg-panel">
      <div className="flex flex-wrap gap-1 border-b border-line px-1.5 py-1">
        {TABS.map((item) => (
          <button
            key={item}
            type="button"
            className={`rounded px-1.5 py-0.5 text-[12px] ${tab === item ? "bg-panel-2 text-paper" : "text-muted"}`}
            onClick={() => setTab(item)}
          >
            {item}
          </button>
        ))}
      </div>
      <div className="scroll min-h-0 flex-1 overflow-auto">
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
                  [false, "按时间"],
                  [true, "按分类"],
                ] as const).map(([grouped, label]) => (
                  <button
                    key={label}
                    type="button"
                    className={`rounded px-2 py-0.5 ${poolGrouped === grouped ? "bg-ink text-paper" : "bg-panel-2/50 text-muted/70"}`}
                    onClick={() => {
                      setPoolGrouped(grouped)
                      if (grouped) setCollapsedGroups([])
                    }}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <p className="px-2 pb-1 text-[11px] leading-4 text-muted">{limits?.note}</p>
            {(pool || []).length === 0 && <p className="px-3 py-4 text-sm text-muted">{limits ? "这一池今天没有股票" : "加载中"}</p>}
            {poolGrouped ? (
              <ul>
                {industryGroups.map(([name, rows]) => {
                  const collapsed = collapsedGroups.includes(name)
                  return (
                  <li key={name} className="border-t border-line/70">
                    <button
                      type="button"
                      className="flex w-full items-center gap-2 px-2 py-1 text-left text-[12px] hover:bg-panel-2"
                      title={collapsed ? "展开这一组" : "收起这一组"}
                      onClick={() => setCollapsedGroups((current) => (
                        current.includes(name) ? current.filter((item) => item !== name) : [...current, name]
                      ))}
                    >
                      <span className="min-w-0 flex-1 truncate">{name}</span>
                      <span className="num text-gold">{rows.length}家</span>
                    </button>
                    {!collapsed && (
                      <ul className="bg-ink/40">
                        {rows.map((row) => (
                          <li key={row.code}>
                            <button type="button" className="flex w-full items-baseline gap-2 px-3 py-0.5 text-left text-[12px] hover:bg-panel-2" onClick={() => onOpen(row.code, row.name)}>
                              <span className="num w-12 text-[11px] text-muted">{row.first_time?.slice(0, 5) || "—"}</span>
                              <span className="truncate">{row.name}</span>
                              <span className={`num ml-auto ${toneClass(row.pct)}`}>{pct(row.pct)}</span>
                            </button>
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
                    <button type="button" className="flex w-full items-baseline gap-2 px-2 py-0.5 text-left text-[12px] hover:bg-panel-2" onClick={() => onOpen(row.code, row.name)}>
                      <span className="num w-12 text-[11px] text-muted">{row.first_time?.slice(0, 5) || "—"}</span>
                      <span className="w-16 truncate">{row.name}</span>
                      <span className={`num ${toneClass(row.pct)}`}>{pct(row.pct)}</span>
                      <span className="ml-auto truncate text-[11px] text-muted">{row.industry}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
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
          <div>
            <div className="flex flex-wrap gap-1 px-3 py-2 text-[12px]">
              {([
                ["board", "当前板块"],
                ["industry", "申万全局"],
                ["concept", "概念全局"],
                ["stock", "全市场个股"],
              ] as const).map(([id, label]) => (
                <button key={id} type="button" className={`rounded px-2 py-0.5 ${flowKind === id ? "bg-ink text-paper" : "text-muted"}`} onClick={() => setFlowKind(id)}>
                  {label}
                </button>
              ))}
            </div>
            {flowError && <p className="px-3 text-[12px] text-up">{flowError}</p>}
            {flowKind === "board" && (
              <p className="px-3 pb-1 text-[12px] text-paper">
                {flow?.name || board?.name || "未选板块"}
                {flow?.total_amount != null && (
                  <span className="ml-2 text-muted">总成交额 {amount(flow.total_amount)}</span>
                )}
              </p>
            )}
            <p className="px-3 text-[11px] leading-4 text-muted">{flow?.note} {flow?.source}</p>
            {flowKind === "board" ? (
              <ul>
                <li className="flex items-center gap-2 px-3 py-1 text-[11px] text-muted">
                  <span className="w-6">#</span>
                  <span className="w-20">名称</span>
                  <span className="w-14 text-right">涨幅</span>
                  <span className="w-14 text-right">净流入</span>
                  <span className="ml-auto text-right">成交额</span>
                </li>
                {(flow?.items || []).map((row) => (
                  <li key={row.code || row.name}>
                    <button
                      type="button"
                      className="flex w-full items-baseline gap-2 px-3 py-1 text-left text-[13px] hover:bg-panel-2"
                      onClick={() => row.code && onOpen(row.code, row.name)}
                    >
                      <span className="num w-6 text-muted">{row.rank ?? "—"}</span>
                      <span className="w-20 truncate">{row.name}</span>
                      <span className={`num w-14 text-right ${toneClass(row.pct)}`}>{pct(row.pct)}</span>
                      <span className="num w-14 text-right text-muted">{row.net == null ? "—" : amount(row.net)}</span>
                      <span className="num ml-auto text-right">{amount(row.amount)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <ul>
                {(flow?.items || []).map((row) => (
                  <li key={row.id || row.code || row.name} className="flex items-baseline gap-2 px-3 py-1 text-[13px]">
                    <span className="w-28 truncate">{row.name}</span>
                    <span className={`num ${toneClass(row.pct)}`}>{pct(row.pct)}</span>
                    <span className={`num ml-auto ${toneClass(row.net)}`}>{row.net == null ? "—" : amount(row.net)}</span>
                  </li>
                ))}
              </ul>
            )}
            {flow && flow.items.length === 0 && (
              <p className="px-3 py-4 text-sm text-muted">
                {flowKind === "board" && !boardId ? "先在左侧选择板块" : "资金列表是空的"}
              </p>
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
        {tab === "复盘" && (
          <div className="space-y-2 text-sm leading-6">
            <div className="space-y-2 px-3 py-3">
              {!recapReady && <p className="text-muted">北京时间 15:00 后生成盘后复盘文字。涨停复盘表随时可看。</p>}
              {recapReady && !recap?.ready && <p className="text-muted">{recap?.message || "复盘整理中"}</p>}
              {recap?.ready && (
                <>
                  <h3 className="text-base">{recap.title}</h3>
                  <p>{recap.text}</p>
                  <ul className="text-[13px] text-muted">
                    {(recap.industries || []).map((item) => (
                      <li key={item.name}>申万一级 {item.name} <span className={`num ${toneClass(item.pct)}`}>{pct(item.pct)}</span> {item.leader_name ? `· ${item.leader_name}` : ""}</li>
                    ))}
                    {(recap.concepts || []).map((item) => (
                      <li key={item.name}>概念 {item.name} <span className={`num ${toneClass(item.pct)}`}>{pct(item.pct)}</span></li>
                    ))}
                  </ul>
                  <p className="text-[11px] text-muted">{recap.source}</p>
                </>
              )}
            </div>
            <div className="px-3 pb-1 text-[12px] text-gold">涨停复盘表</div>
            <ReviewBlock review={recap?.review || limits?.review} onOpen={onOpen} />
            {!recap?.review && !limits?.review && <p className="px-3 pb-3 text-[12px] text-muted">涨停池加载后会在这里展开高度、板块和首封时间。</p>}
          </div>
        )}
      </div>
    </section>
  )
}
