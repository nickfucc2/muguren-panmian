import { useEffect, useMemo, useState } from "react"
import { api } from "../api"
import { amount, pct, toneClass } from "../format"
import type { Flow, Lhb, LimitReview, LimitRow, Limits, Move, Recap, Session, Unusual, WindStock } from "../types"

const TABS = ["涨停风口", "资金", "龙虎榜", "精灵", "复盘"] as const
type Tab = (typeof TABS)[number]
type PoolTab = "wind" | "zb" | "dt"

function ShapeMark({ shape }: { shape?: "yizi" | "t" | null }) {
  if (shape === "yizi") {
    return <span className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full border border-up/70 text-[10px] text-up" title="推断一字涨停">一</span>
  }
  if (shape === "t") {
    return <span className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full border border-gold/70 text-[10px] text-gold" title="推断 T 字涨停">T</span>
  }
  return <span className="inline-block h-4 w-4 shrink-0" />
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

function WindStockRow({ row, onOpen }: { row: WindStock; onOpen: (code: string, name: string) => void }) {
  return (
    <button type="button" className="flex w-full items-center gap-1.5 px-2 py-1 text-left text-[12px] hover:bg-panel-2" onClick={() => onOpen(row.code, row.name)}>
      <ShapeMark shape={row.shape} />
      <span className="w-8 shrink-0 text-gold">{row.board_label || "首板"}</span>
      <span className="num w-12 shrink-0 text-muted">{row.code}</span>
      <span className="min-w-0 flex-1 truncate text-up">{row.name}</span>
      <span className="num w-14 shrink-0 text-right text-muted">{row.first_time || "—"}</span>
    </button>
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
  const [tab, setTab] = useState<Tab>("涨停风口")
  const [limits, setLimits] = useState<Limits | null>(null)
  const [flow, setFlow] = useState<Flow | null>(null)
  const [flowKind, setFlowKind] = useState<"industry" | "concept" | "stock">("industry")
  const [lhb, setLhb] = useState<Lhb | null>(null)
  const [unusual, setUnusual] = useState<Unusual | null>(null)
  const [recap, setRecap] = useState<Recap | null>(null)
  const [poolTab, setPoolTab] = useState<PoolTab>("wind")
  const [windScope, setWindScope] = useState<"market" | "board">("market")
  const [openCard, setOpenCard] = useState<string | null>(null)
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
      const limitsPath =
        windScope === "board" && boardId
          ? `/api/limits?node=${encodeURIComponent(boardId)}`
          : "/api/limits"
      const unusualPath =
        unusualScope === "board" && boardId
          ? `/api/unusual?node=${encodeURIComponent(boardId)}`
          : "/api/unusual"
      await Promise.all([
        take<Limits>(limitsPath, setLimits, setLimitsError),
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
  }, [heavy, phase, unusualScope, boardId, windScope])

  useEffect(() => {
    if (!heavy || tab !== "资金") return
    let dead = false
    api<Flow>(`/api/flow?kind=${flowKind}`)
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
  }, [flowKind, tab, heavy, phase])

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

  const pool: LimitRow[] = poolTab === "zb" ? limits?.zb || [] : poolTab === "dt" ? limits?.dt || [] : []
  const wind = limits?.wind
  const summary = wind?.summary
  const cards = wind?.cards || []

  const poolGroups = useMemo(() => {
    const grouped = new Map<string, LimitRow[]>()
    for (const row of pool) {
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
        {limitsError && tab === "涨停风口" && <p className="px-3 py-2 text-[12px] text-up">{limitsError}</p>}
        {tab === "涨停风口" && (
          <div>
            <div className="flex flex-wrap items-center gap-1 px-2 py-1 text-[12px]">
              {([
                ["wind", `涨停风口 ${summary?.zt_count ?? limits?.zt_total ?? "—"}`],
                ["zb", `炸板 ${limits?.zb_total ?? "—"}`],
                ["dt", `跌停 ${limits?.dt_total ?? "—"}`],
              ] as const).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  className={`rounded px-2 py-0.5 ${poolTab === id ? "bg-ink text-paper" : "text-muted"}`}
                  onClick={() => setPoolTab(id)}
                >
                  {label}
                </button>
              ))}
              <div className="ml-auto flex gap-1">
                {([
                  ["market", "全市场"],
                  ["board", "板块内"],
                ] as const).map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    className={`rounded px-2 py-0.5 ${windScope === id ? "bg-ink text-paper" : "bg-panel-2/50 text-muted/70"}`}
                    onClick={() => setWindScope(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            {poolTab === "wind" && (
              <>
                <div className="mx-2 mb-1 grid grid-cols-2 gap-1 rounded-md bg-ink/60 px-2 py-1.5 text-[11px] sm:grid-cols-4">
                  <div>
                    <div className="text-muted">涨停</div>
                    <div className="num text-paper">{summary?.zt_count ?? "—"}</div>
                  </div>
                  <div>
                    <div className="text-muted">晋级率</div>
                    <div className="num text-paper">{summary?.promotion_rate == null ? "—" : `${summary.promotion_rate.toFixed(2)}%`}</div>
                  </div>
                  <div>
                    <div className="text-muted">炸板率</div>
                    <div className="num text-paper">{summary?.broken_rate == null ? "—" : `${summary.broken_rate.toFixed(2)}%`}</div>
                  </div>
                  <div>
                    <div className="text-muted">竞价涨幅</div>
                    <div className="num text-muted">—</div>
                  </div>
                </div>
                <p className="px-2 pb-1 text-[11px] leading-4 text-muted">
                  {windScope === "board"
                    ? board
                      ? `当前板块：${limits?.scope_name || board.name}。`
                      : "板块内需要先在左侧点一个申万或概念。"
                    : ""}
                  {wind?.note || limits?.note}
                </p>
                <div className="flex flex-wrap gap-2 px-2 pb-1 text-[11px] text-muted">
                  <span className="inline-flex items-center gap-1"><ShapeMark shape="yizi" /> 一字（推断）</span>
                  <span className="inline-flex items-center gap-1"><ShapeMark shape="t" /> T 字（推断）</span>
                </div>
                {windScope === "board" && !boardId && <p className="px-3 py-4 text-sm text-muted">先在左侧选择板块</p>}
                {cards.length === 0 && !(windScope === "board" && !boardId) && (
                  <p className="px-3 py-4 text-sm text-muted">{limits ? "这一范围今天没有涨停" : "加载中"}</p>
                )}
                <div className="space-y-2 px-2 pb-2">
                  {cards.map((card) => {
                    const open = openCard === card.name || cards.length <= 4
                    return (
                      <div key={card.name} className="overflow-hidden rounded-md border border-line/80 bg-panel-2/40">
                        <button
                          type="button"
                          className="flex w-full items-center gap-2 bg-gold/10 px-2 py-1.5 text-left"
                          onClick={() => setOpenCard((current) => (current === card.name ? null : card.name))}
                        >
                          <span className="min-w-0 flex-1 truncate text-[13px] text-paper">{card.name}</span>
                          <span className="num shrink-0 text-[12px] text-gold">{card.count} 家</span>
                          <span className="shrink-0 text-[11px] text-muted">高 {card.max_label}</span>
                        </button>
                        {open && (
                          <ul className="border-t border-line/60">
                            {card.stocks.map((row) => (
                              <li key={row.code} className="border-t border-line/40">
                                <WindStockRow row={row} onOpen={onOpen} />
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )
                  })}
                </div>
                {(wind?.ladder || []).length > 0 && (
                  <div className="border-t border-line px-2 py-2">
                    <p className="mb-1 text-[12px] text-gold">连板高度（替代原梯队）</p>
                    <div className="space-y-2">
                      {(wind?.ladder || []).map((group) => (
                        <div key={group.key}>
                          <div className="mb-1 text-[12px] text-muted">{group.label} · {group.count}</div>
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
                    </div>
                  </div>
                )}
              </>
            )}

            {(poolTab === "zb" || poolTab === "dt") && (
              <>
                <p className="px-2 pb-1 text-[11px] leading-4 text-muted">
                  {windScope === "board" && board ? `当前只看「${limits?.scope_name || board.name}」成分。` : ""}
                  {poolTab === "zb" ? "炸板来自东方财富炸板池。" : "跌停来自东方财富跌停池。"}
                </p>
                {pool.length === 0 && <p className="px-3 py-4 text-sm text-muted">{limits ? "这一池今天没有股票" : "加载中"}</p>}
                <ul>
                  {poolGroups.map(([name, rows]) => (
                    <li key={name} className="border-t border-line/70">
                      <div className="flex items-center gap-2 px-2 py-1 text-[12px]">
                        <span className="min-w-0 flex-1 truncate text-paper">{name}</span>
                        <span className="num text-gold">{rows.length}家</span>
                      </div>
                      <ul className="bg-ink/30">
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
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}
        {tab === "资金" && (
          <div>
            <div className="flex gap-1 px-3 py-2 text-[12px]">
              {([
                ["industry", "申万"],
                ["concept", "概念"],
                ["stock", "个股"],
              ] as const).map(([id, label]) => (
                <button key={id} type="button" className={`rounded px-2 py-0.5 ${flowKind === id ? "bg-ink" : "text-muted"}`} onClick={() => setFlowKind(id)}>
                  {label}
                </button>
              ))}
            </div>
            {flowError && <p className="px-3 text-[12px] text-up">{flowError}</p>}
            <p className="px-3 text-[11px] text-muted">{flow?.note} {flow?.source}</p>
            <ul>
              {(flow?.items || []).map((row) => (
                <li key={row.id || row.name} className="flex items-baseline gap-2 px-3 py-1 text-[13px]">
                  <span className="w-28 truncate">{row.name}</span>
                  <span className={`num ${toneClass(row.pct)}`}>{pct(row.pct)}</span>
                  <span className={`num ml-auto ${toneClass(row.net)}`}>{amount(row.net)}</span>
                </li>
              ))}
            </ul>
            {flow && flow.items.length === 0 && <p className="px-3 py-4 text-sm text-muted">资金列表是空的</p>}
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
