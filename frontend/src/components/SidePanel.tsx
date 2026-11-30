import { useEffect, useState } from "react"
import { api } from "../api"
import { amount, pct, toneClass } from "../format"
import type { Flow, Lhb, Limits, Move, Recap, Session, Unusual } from "../types"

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
            {item.pct != null && <span className={`num ${toneClass(item.pct)}`}>{pct(item.pct)}</span>}
          </button>
        </li>
      ))}
    </ul>
  )
}

export function SidePanel({
  session,
  onOpen,
}: {
  session: Session | null
  onOpen: (code: string, name: string) => void
}) {
  const [tab, setTab] = useState<Tab>("涨跌停")
  const [limits, setLimits] = useState<Limits | null>(null)
  const [flow, setFlow] = useState<Flow | null>(null)
  const [flowKind, setFlowKind] = useState<"industry" | "concept" | "stock">("industry")
  const [lhb, setLhb] = useState<Lhb | null>(null)
  const [unusual, setUnusual] = useState<Unusual | null>(null)
  const [recap, setRecap] = useState<Recap | null>(null)
  const [poolTab, setPoolTab] = useState<"zt" | "zb" | "dt">("zt")
  const [error, setError] = useState("")
  const [flowError, setFlowError] = useState("")

  const heavy = session?.polls.heavy
  const phase = session?.phase
  const recapReady = session?.recap_ready

  useEffect(() => {
    if (!heavy) return
    let dead = false
    let timer = 0
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 1500)
        return
      }
      try {
        const [limitRes, lhbRes, unusualRes] = await Promise.all([
          api<Limits>("/api/limits"),
          api<Lhb>("/api/lhb"),
          api<Unusual>("/api/unusual"),
        ])
        if (dead) return
        setLimits(limitRes.data)
        setLhb(lhbRes.data)
        setUnusual(unusualRes.data)
        setError("")
      } catch (err) {
        if (!dead) setError(err instanceof Error ? err.message : "侧栏加载失败")
      }
      if (!dead) timer = window.setTimeout(run, heavy * 1000)
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [heavy, phase])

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

  const pool = poolTab === "zt" ? limits?.zt : poolTab === "zb" ? limits?.zb : limits?.dt

  return (
    <section className="rounded-xl border border-line bg-panel">
      <div className="flex flex-wrap gap-1 border-b border-line px-2 py-2">
        {TABS.map((item) => (
          <button
            key={item}
            type="button"
            className={`rounded-md px-2 py-1 text-[13px] ${tab === item ? "bg-panel-2 text-paper" : "text-muted"}`}
            onClick={() => setTab(item)}
          >
            {item}
          </button>
        ))}
      </div>
      <div className="scroll max-h-[340px] overflow-auto">
        {error && tab !== "复盘" && <p className="px-3 py-2 text-[12px] text-up">{error}</p>}
        {tab === "涨跌停" && (
          <div>
            <div className="flex gap-1 px-3 py-2 text-[12px]">
              {([
                ["zt", `涨停 ${limits?.zt_total ?? "—"}`],
                ["zb", `炸板 ${limits?.zb_total ?? "—"}`],
                ["dt", `跌停 ${limits?.dt_total ?? "—"}`],
              ] as const).map(([id, label]) => (
                <button key={id} type="button" className={`rounded px-2 py-0.5 ${poolTab === id ? "bg-ink text-paper" : "text-muted"}`} onClick={() => setPoolTab(id)}>
                  {label}
                </button>
              ))}
            </div>
            {(pool || []).length === 0 && <p className="px-3 py-4 text-sm text-muted">{limits ? "这一池今天没有股票" : "加载中"}</p>}
            <ul>
              {(pool || []).map((row) => (
                <li key={row.code}>
                  <button type="button" className="flex w-full items-baseline gap-2 px-3 py-1 text-left text-[13px] hover:bg-panel-2" onClick={() => onOpen(row.code, row.name)}>
                    <span className="num w-14 text-[11px] text-muted">{row.first_time || "—"}</span>
                    <span className="w-20 truncate">{row.name}</span>
                    <span className={`num ${toneClass(row.pct)}`}>{pct(row.pct)}</span>
                    <span className="ml-auto truncate text-[11px] text-muted">{row.industry}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {tab === "梯队" && (
          <div className="space-y-3 px-3 py-2">
            <p className="text-[11px] text-muted">{limits?.note}</p>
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
            <p className="px-3 py-2 text-[11px] leading-5 text-muted">{unusual?.live_note}</p>
            <div className="px-3 text-[12px] text-gold">刚刚</div>
            <MoveList items={unusual?.live || []} onOpen={onOpen} />
            <p className="px-3 py-2 text-[11px] leading-5 text-muted">{unusual?.scan_note}</p>
            <div className="px-3 text-[12px] text-gold">{unusual?.mode === "live" ? "当前扫描" : "收盘扫描"}</div>
            <MoveList items={unusual?.scan || []} onOpen={onOpen} />
          </div>
        )}
        {tab === "复盘" && (
          <div className="space-y-2 px-3 py-3 text-sm leading-6">
            {!recapReady && <p className="text-muted">北京时间 15:00 后生成盘后复盘。交易时段请直接看涨跌家数和板块。</p>}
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
        )}
      </div>
    </section>
  )
}
