import { useEffect, useMemo, useRef, useState } from "react"
import type { Stock, StockList } from "../types"
import { amount, num, pct, toneClass, yi } from "../format"
import { HeaderNote, type HeaderNoteLine } from "./HeaderNote"
import { ScoreMark } from "./ScoreMark"

type SortKey = "score" | "pct" | "speed" | "turnover" | "volume_ratio" | "amplitude" | "float_mv" | "amount" | "amount_rank" | "code" | "name"
type Dir = "asc" | "desc"
type MarketFilter = "all" | "sh" | "sz" | "chinext" | "star" | "bse"

const MARKETS: { id: MarketFilter; label: string; node: string }[] = [
  { id: "all", label: "全部", node: "hs_a" },
  { id: "sh", label: "沪", node: "sh_a" },
  { id: "sz", label: "深", node: "sz_a" },
  { id: "chinext", label: "创", node: "cyb" },
  { id: "star", label: "科", node: "kcb" },
  { id: "bse", label: "北", node: "hs_bjs" },
]

const CORE_COLUMNS: { key: SortKey; label: string; title?: string }[] = [
  { key: "code", label: "代码" },
  { key: "name", label: "名称" },
  { key: "score", label: "适配度", title: "默认按适配度从高到低。缺数据的子项不计入。" },
  { key: "pct", label: "涨幅" },
  { key: "speed", label: "涨速", title: "交易时段按约一分钟前的快照计算。收盘后为空。" },
  { key: "turnover", label: "换手" },
  { key: "volume_ratio", label: "量比" },
  { key: "amount", label: "成交额" },
]

const EXTRA_COLUMNS: { key: SortKey; label: string; title?: string }[] = [
  { key: "amplitude", label: "振幅" },
  { key: "float_mv", label: "流通市值" },
  { key: "amount_rank", label: "成交额序", title: "当前结果里按成交额的名次，不是全市场人气榜。" },
]

const TURNOVER_NOTE: HeaderNoteLine[] = [
  { text: "解读：今天有多少筹码换了手 —— 换手大，说明当天的分歧在盘中被消化掉了。" },
  { text: "首板换手 5%–15% 而板还能封着 = 有人卖也有人接，健康；", tone: "blue" },
  { text: "3 板以上换手冲到 25% = 获利盘在跑，别接。别接。", tone: "yellow" },
  { text: "换手大而封单越堆越厚 = 买盘越强；换手大而封单越来越薄 = 明天一笔大单就能砸开。", tone: "blue" },
  { text: "一字板和秒板换手天然低，别跟 T 字板比高低；换手超过 30% 常是分歧巨大，位置越高越危险。", tone: "yellow" },
]

const VOLUME_RATIO_NOTE: HeaderNoteLine[] = [
  { text: "解读：现在的成交比平时活络多少 —— 看今天有没有新钱进来。" },
  { text: "量比 1–2 而股价微微抬 = 温和放量、升势健康；同样 1–2 而股价在跌 = 借量出货，别抄。", tone: "blue" },
  { text: "量比 >2 而涨幅还不到 3% = 刚启动；量比 >2 而已涨 8% 以上 = 最后冲刺，追进去就是接最后一棒。", tone: "blue" },
  { text: "缩量（<0.8）不等于没人要：一字板封死了没成交，量比天然低；09:45 之前的数不作数。", tone: "yellow" },
]

const COLUMN_NOTES: Partial<Record<SortKey, HeaderNoteLine[]>> = {
  turnover: TURNOVER_NOTE,
  volume_ratio: VOLUME_RATIO_NOTE,
}

const RENDER_STEP = 120

function read(row: Stock, key: SortKey): number | string | null {
  if (key === "score") return row.score
  return row[key]
}

function themeTitle(row: Stock): string {
  const tags = row.theme_tags || []
  const bits = tags.map((tag) => {
    const gain = tag.pct == null ? "" : ` ${pct(tag.pct)}`
    if (tag.role === "relevant") return `相关 ${tag.name}${gain}`
    if (tag.role === "hot") return `最热 ${tag.name}${gain}`
    if (tag.role === "both") return `${tag.name}${gain}（相关，也是今日涨幅最高）`
    return `${tag.name}${gain}`
  })
  const others = row.theme_others || []
  const shown = others.slice(0, 8).map((item) => (item.pct == null ? item.name : `${item.name} ${pct(item.pct)}`))
  const more = others.length > shown.length ? ` 等 ${others.length} 个` : ""
  const head = bits.join("；") || "同花顺概念"
  return shown.length ? `${head}。其余：${shown.join("、")}${more}` : head
}

function ThemeCell({
  row,
  onSelect,
}: {
  row: Stock
  onSelect?: (id: string, name: string) => void
}) {
  const tags = row.theme_tags || []
  if (!tags.length) return <span>—</span>
  const labeled = tags.length > 1
  return (
    <span className="inline-flex max-w-[9.5rem] flex-col items-start gap-px">
      {tags.map((tag) => {
        const label = tag.role === "relevant" ? "相关" : tag.role === "hot" ? "最热" : ""
        const body = (
          <>
            {labeled && label ? (
              <span className={`shrink-0 text-[10px] ${tag.role === "relevant" ? "text-gold" : "text-up"}`}>{label}</span>
            ) : null}
            <span className="truncate">{tag.name}</span>
          </>
        )
        if (!onSelect) {
          return (
            <span key={`${tag.role}-${tag.id}`} className="inline-flex max-w-full items-baseline gap-1" title={themeTitle(row)}>
              {body}
            </span>
          )
        }
        return (
          <button
            key={`${tag.role}-${tag.id}`}
            type="button"
            className="inline-flex max-w-full items-baseline gap-1 text-left text-paper underline-offset-2 hover:underline"
            title={themeTitle(row)}
            onClick={(event) => {
              event.stopPropagation()
              onSelect(tag.id, tag.name)
            }}
          >
            {body}
          </button>
        )
      })}
    </span>
  )
}

function cell(
  row: Stock,
  key: SortKey,
  scoreCtx?: { scope: string; node?: string; codes?: string },
) {
  if (key === "score") {
    return <ScoreMark adapt={row.adapt} code={row.code} scope={scoreCtx?.scope} node={scoreCtx?.node} codes={scoreCtx?.codes} />
  }
  if (key === "pct" || key === "speed") return <span className={`num ${toneClass(row[key])}`}>{pct(row[key])}</span>
  if (key === "turnover" || key === "amplitude") return <span className="num">{row[key] == null ? "—" : `${num(row[key])}%`}</span>
  if (key === "volume_ratio") return <span className="num">{num(row.volume_ratio)}</span>
  if (key === "float_mv") return <span className="num">{yi(row.float_mv)}</span>
  if (key === "amount") return <span className="num">{amount(row.amount)}</span>
  if (key === "amount_rank") return <span className="num">{row.amount_rank ?? "—"}</span>
  if (key === "code") return <span className="num text-muted">{row.code}</span>
  if (key === "name") {
    const tag = row.limit_tag
    const tagClass =
      tag === "涨停" ? "text-up" : tag === "炸板" ? "text-[#6ec9d8]" : tag === "回封" ? "text-gold" : ""
    return (
      <span className="inline-flex max-w-[11rem] items-baseline gap-1">
        <span className="truncate">{row.name}</span>
        {tag ? <span className={`shrink-0 text-[10px] leading-none ${tagClass}`}>{tag}</span> : null}
      </span>
    )
  }
  return null
}

export function StockTable({
  mode,
  list,
  error,
  loading,
  boardName,
  stars,
  strategyCount = 0,
  marketNode,
  onMarket,
  onMode,
  onOpen,
  onToggleStar,
  onExplain,
  onSelectLevel3,
  onSelectTheme,
  backLabel,
  onBackBoard,
  focusCode,
  onFocused,
}: {
  mode: "board" | "market" | "watch" | "strategy"
  list: StockList | null
  error: string
  loading: boolean
  boardName: string
  stars: string[]
  strategyCount?: number
  marketNode: string
  onMarket: (node: string) => void
  onMode: (mode: "board" | "market" | "watch" | "strategy") => void
  onOpen: (code: string, name: string) => void
  onToggleStar: (code: string) => void
  onExplain: () => void
  onSelectLevel3?: (id: string, name: string) => void
  onSelectTheme?: (id: string, name: string) => void
  backLabel?: string | null
  onBackBoard?: () => void
  focusCode?: string | null
  onFocused?: (code: string) => void
}) {
  const [sort, setSort] = useState<{ key: SortKey; dir: Dir }>({ key: "score", dir: "desc" })
  const [minPct, setMinPct] = useState("")
  const [minTurn, setMinTurn] = useState("")
  const [hideSt, setHideSt] = useState(false)
  const [localMarket, setLocalMarket] = useState<MarketFilter>("all")
  const [moreCols, setMoreCols] = useState(false)
  const [flashCode, setFlashCode] = useState<string | null>(null)
  const [visibleCount, setVisibleCount] = useState(RENDER_STEP)
  const focusRef = useRef<HTMLTableRowElement | null>(null)
  const scrollerRef = useRef<HTMLDivElement | null>(null)
  const columns = moreCols ? [...CORE_COLUMNS, ...EXTRA_COLUMNS] : CORE_COLUMNS

  const rows = useMemo(() => {
    const source = list?.items ?? []
    const minP = minPct === "" ? null : Number(minPct)
    const minT = minTurn === "" ? null : Number(minTurn)
    const filtered = source.filter((row) => {
      if (mode !== "market" && localMarket !== "all" && row.market !== localMarket) return false
      if (hideSt && row.st) return false
      if (minP != null && !Number.isNaN(minP) && (row.pct == null || row.pct < minP)) return false
      if (minT != null && !Number.isNaN(minT) && (row.turnover == null || row.turnover < minT)) return false
      return true
    })
    const decorated = [...filtered]
    decorated.sort((a, b) => {
      const va = read(a, sort.key)
      const vb = read(b, sort.key)
      const emptyA = va == null || va === ""
      const emptyB = vb == null || vb === ""
      if (emptyA && emptyB) return 0
      if (emptyA) return 1
      if (emptyB) return -1
      let delta = 0
      if (typeof va === "number" && typeof vb === "number") delta = va - vb
      else delta = String(va).localeCompare(String(vb), "zh")
      return sort.dir === "asc" ? delta : -delta
    })
    return decorated
  }, [list, minPct, minTurn, hideSt, localMarket, mode, sort])

  const visibleRows = rows.length > RENDER_STEP ? rows.slice(0, visibleCount) : rows

  useEffect(() => {
    setVisibleCount(RENDER_STEP)
    if (scrollerRef.current) scrollerRef.current.scrollTop = 0
  }, [list?.scope, list?.node, minPct, minTurn, hideSt, localMarket, mode, sort, moreCols])

  useEffect(() => {
    if (!focusCode) return
    const index = rows.findIndex((row) => row.code === focusCode)
    if (index < 0) return
    setVisibleCount((current) => Math.max(current, index + 8))
  }, [focusCode, rows])

  useEffect(() => {
    if (!focusCode) return
    setMinPct("")
    setMinTurn("")
    setHideSt(false)
    setLocalMarket("all")
  }, [focusCode])

  useEffect(() => {
    if (!focusCode) return
    if (!rows.some((row) => row.code === focusCode)) return
    setFlashCode(focusCode)
    const node = focusRef.current
    if (node) node.scrollIntoView({ block: "center", behavior: "smooth" })
    const timer = window.setTimeout(() => {
      setFlashCode((current) => (current === focusCode ? null : current))
      onFocused?.(focusCode)
    }, 4500)
    return () => window.clearTimeout(timer)
  }, [focusCode, rows, onFocused])

  function toggle(key: SortKey) {
    setSort((current) => {
      if (current.key !== key) return { key, dir: key === "name" || key === "code" ? "asc" : "desc" }
      return { key, dir: current.dir === "desc" ? "asc" : "desc" }
    })
  }

  const summary = list?.summary
  const colSpan = columns.length + 4
  const scoreCtx = {
    scope: mode === "watch" ? "codes" : mode === "market" ? "market" : mode === "strategy" ? "strategy" : "board",
    node: mode === "market" ? marketNode : mode === "board" ? list?.node || undefined : undefined,
    codes: mode === "watch" ? stars.join(",") : undefined,
  }
  return (
    <section className="flex min-h-0 min-w-0 flex-1 flex-col rounded-md border border-line bg-panel">
      {loading && (
        <div className="shrink-0 border-b border-line bg-ink/40 px-2 py-1 text-[11px] text-muted">
          {list ? "正在刷新成分…" : "个股加载中…"}
        </div>
      )}
      <header className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-line px-2 py-1">
        <div className="flex rounded-md bg-ink p-0.5 text-[12px]">
          {([
            ["board", "板块成分"],
            ["market", "全市场"],
            ["watch", `自选 ${stars.length}`],
            ["strategy", `策略选股 ${strategyCount}`],
          ] as const).map(([id, label]) => (
            <button
              key={id}
              type="button"
              className={`rounded px-2 py-1.5 sm:py-0.5 ${mode === id ? "bg-panel-2 text-paper" : "text-muted"}`}
              onClick={() => onMode(id)}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[13px]">
          {mode === "board" && backLabel && onBackBoard && (
            <button type="button" className="rounded-md bg-ink px-2 py-0.5 text-[12px] text-paper" onClick={onBackBoard}>
              {backLabel}
            </button>
          )}
          <span>
            {mode === "watch" ? "自选" : mode === "strategy" ? "策略选股" : boardName || "个股"}
            {summary && (
              <span className="ml-2 text-[12px] text-muted">
                {rows.length !== summary.count ? `筛选 ${rows.length} / 共 ${summary.count} 只` : `共 ${summary.count} 只`}
                {` · 涨 ${summary.up} / 跌 ${summary.down} / 平 ${summary.flat}`}
              </span>
            )}
          </span>
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-1.5 text-[12px]">
          {MARKETS.map((item) => {
            const active = mode === "market" ? marketNode === item.node : localMarket === item.id
            return (
              <button
                key={item.id}
                type="button"
                className={`rounded-md px-2 py-1 ${active ? "bg-panel-2 text-paper" : "text-muted"}`}
                onClick={() => {
                  if (mode === "market") onMarket(item.node)
                  else setLocalMarket(item.id)
                }}
              >
                {item.label}
              </button>
            )
          })}
          <label className="ml-1 text-muted">
            涨幅≥
            <input value={minPct} onChange={(event) => setMinPct(event.target.value)} className="num ml-1 w-14 rounded border border-line bg-ink px-1 py-0.5" />
          </label>
          <label className="text-muted">
            换手≥
            <input value={minTurn} onChange={(event) => setMinTurn(event.target.value)} className="num ml-1 w-14 rounded border border-line bg-ink px-1 py-0.5" />
          </label>
          <label className="text-muted">
            <input type="checkbox" className="mr-1" checked={hideSt} onChange={(event) => setHideSt(event.target.checked)} />
            隐藏 ST
          </label>
          <button
            type="button"
            className={`rounded-md px-2 py-1 ${moreCols ? "bg-panel-2 text-paper" : "text-muted"}`}
            onClick={() => setMoreCols((value) => !value)}
          >
            {moreCols ? "收起列" : "更多列"}
          </button>
          <button type="button" className="rounded-md px-2 py-1 text-gold" onClick={onExplain}>适配度说明</button>
        </div>
      </header>
      <p className="shrink-0 px-2 py-0.5 text-[11px] leading-4 text-muted">
        {list?.slice_note || (loading ? "个股加载中" : "")}
        {list?.industry_note ? ` 板块比较：${list.industry_note}。` : ""}
        {error ? ` ${error}` : ""}
      </p>
      <div
        ref={scrollerRef}
        className="scroll min-h-0 w-full max-w-full flex-1 overflow-auto"
        onScroll={(event) => {
          const node = event.currentTarget
          if (node.scrollTop + node.clientHeight < node.scrollHeight - 240) return
          setVisibleCount((current) => (current >= rows.length ? current : current + RENDER_STEP))
        }}
      >
        <table className={`dense w-full border-collapse text-left text-[12px] ${moreCols ? "min-w-[1240px]" : "min-w-[980px]"}`}>
          <thead className="sticky top-0 z-10 bg-panel text-[11px] text-muted">
            <tr>
              <th className="font-normal"> </th>
              {columns.map((column) => {
                const note = COLUMN_NOTES[column.key]
                const button = (
                  <button
                    type="button"
                    title={note ? undefined : column.title}
                    className="inline-flex items-center gap-1"
                    onClick={() => toggle(column.key)}
                  >
                    {column.label}
                    {sort.key === column.key ? (sort.dir === "desc" ? " ↓" : " ↑") : ""}
                  </button>
                )
                return (
                  <th key={column.key} className="font-normal">
                    {note ? <HeaderNote lines={note}>{button}</HeaderNote> : button}
                  </th>
                )
              })}
              <th className="font-normal" title="只有今日涨停池提供连板和几天几板">连板</th>
              <th
                className="font-normal"
                title={mode === "strategy" ? "命中策略的申万一级来源板块" : "申万2021三级。对不上的留空，不用当前板块名，也不用涨停池里的二级简称"}
              >
                {mode === "strategy" ? "来源板块" : "申万三级"}
              </th>
              <th
                className="font-normal"
                title="最多放三个同花顺概念：相关是和当前板块对得上的（同名优先），最热是今日涨幅最高的。同一个只显示一次。其余名额按今日涨幅从高到低补。自选、全市场和策略没有当前板块时先放最热，再按涨幅补。没有今日涨幅的不排到有涨幅的前面。不足三个就显示实际个数。其余题材见悬停。"
              >
                题材
              </th>
            </tr>
          </thead>
          <tbody>
            {visibleRows.map((row) => (
              <tr
                key={row.code}
                ref={row.code === flashCode || row.code === focusCode ? focusRef : undefined}
                className={`cursor-pointer border-t border-line/70 hover:bg-panel-2 ${row.code === flashCode ? "bg-gold/15 ring-1 ring-inset ring-gold/40" : ""}`}
                onClick={() => onOpen(row.code, row.name)}
              >
                <td>
                  <button
                    type="button"
                    aria-pressed={stars.includes(row.code)}
                    aria-label={stars.includes(row.code) ? "移出自选" : "加入自选"}
                    className={`px-1 py-1 text-base leading-none sm:px-0 sm:py-0 sm:text-sm ${stars.includes(row.code) ? "text-gold" : "text-muted"}`}
                    onClick={(event) => {
                      event.stopPropagation()
                      onToggleStar(row.code)
                    }}
                  >
                    {stars.includes(row.code) ? "★" : "☆"}
                  </button>
                </td>
                {columns.map((column) => (
                  <td key={column.key}>{cell(row, column.key, scoreCtx)}</td>
                ))}
                <td className="text-gold">{row.limit_text || "—"}</td>
                <td className="text-muted">
                  {mode === "strategy" ? (
                    row.compare_board ? (
                      <span title={row.strategy_board_zt != null ? `板块涨停 ${row.strategy_board_zt}` : undefined}>
                        {row.compare_board}
                      </span>
                    ) : (
                      "—"
                    )
                  ) : row.industry_name && row.industry_id && onSelectLevel3 ? (
                    <button
                      type="button"
                      className="text-left text-paper underline-offset-2 hover:underline"
                      title="打开这个申万三级成分"
                      onClick={(event) => {
                        event.stopPropagation()
                        onSelectLevel3(row.industry_id!, row.industry_name)
                      }}
                    >
                      {row.industry_name}
                    </button>
                  ) : (
                    row.industry_name || "—"
                  )}
                </td>
                <td className="text-muted">
                  <ThemeCell row={row} onSelect={onSelectTheme} />
                </td>
              </tr>
            ))}
            {visibleRows.length < rows.length && (
              <tr>
                <td colSpan={colSpan} className="px-3 py-2 text-[12px] text-muted">
                  已显示 {visibleRows.length} / {rows.length} 只，继续向下滚动加载其余。
                </td>
              </tr>
            )}
            {rows.length === 0 && (
              <tr>
                <td colSpan={colSpan} className="px-3 py-8 text-sm text-muted">
                  {mode === "watch" && stars.length === 0
                    ? "还没有自选。在个股表里点星标，只保存在这台浏览器。"
                    : mode === "strategy" && !loading
                      ? (list?.slice_note || "当前没有命中策略的股票")
                    : loading
                      ? "个股加载中"
                      : "当前筛选下没有股票"}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  )
}
