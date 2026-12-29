import { Fragment, useMemo, useState } from "react"
import { amount, pct, toneClass } from "../format"
import type { AuctionList, AuctionRole, AuctionRow, AuctionThemeGroup, AuctionThemeMember } from "../types"

type RightMode = "board" | "market" | "watch" | "strategy" | "auction"
type SortKey = "score" | "open_pct" | "pct" | "auction_amount" | "vol_ratio" | "auction_turnover" | "unmatched_net"
type FilterTab = "all" | "qualified" | "zt" | "zb"
type ViewMode = "theme" | "flat"

const ROLE_ORDER: Record<string, number> = { 龙头: 0, 中军: 1, 前排: 2 }

function roleBadgeClass(role: AuctionRole) {
  if (role === "龙头") return "border border-up/60 bg-up/20 text-up font-medium"
  if (role === "中军") return "border border-gold/60 bg-gold/15 text-gold font-medium"
  return "border border-[#6ec9d8]/60 bg-[#6ec9d8]/15 text-[#6ec9d8]"
}

function scoreTone(row: AuctionRow) {
  if (row.veto || row.is_one_word) return "border-down/50 bg-down/15 text-down"
  if (row.score == null) return "border-line bg-ink text-muted"
  if (row.qualified) return "border-gold/70 bg-gold/15 text-gold"
  if (row.score >= 70) return "border-up/50 bg-up/15 text-up"
  return "border-line bg-ink/80 text-muted"
}

function breakdownTooltip(row: AuctionRow) {
  const lines = [
    `${row.name}（${row.code}）· ${row.prev_board_label}${row.theme_group ? ` · ${row.theme_group}` : row.industry ? ` · ${row.industry}` : ""}`,
    `竞价综合分：${row.score == null ? "—" : row.score.toFixed(1)}（当前门槛 ≥ ${row.threshold}）`,
  ]
  if (row.role) lines.push(`角色定位：${row.role}${row.role_reason ? `（${row.role_reason}）` : ""}`)
  if (row.is_one_word) lines.push("风险：一字板买不进（自动标记不达标）")
  if (row.veto) lines.push("风控：9:20 核按钮撤单否决（分数封顶 45）")
  for (const item of row.breakdown) {
    lines.push(`${item.label}：${item.score}/${item.max}（${item.note}）`)
  }
  if (!row.live_captured) {
    lines.push("注：盘前 09:15–09:25 实时轨迹未录到，已按可用因子等比折算。")
  }
  return lines.join("\n")
}

function unmatchedText(value: number | null) {
  if (value == null) return "—"
  const sign = value > 0 ? "+" : value < 0 ? "-" : ""
  const abs = Math.abs(value)
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(2)}亿`
  if (abs >= 1e4) return `${sign}${Math.round(abs / 1e4)}万`
  return `${sign}${Math.round(abs)}`
}

interface GroupedBlock {
  group: AuctionThemeGroup
  rows: AuctionRow[]
}

export function AuctionTable({
  list,
  error,
  loading,
  stars,
  strategyCount,
  onMode,
  onOpen,
  onToggleStar,
  onSelectTheme,
}: {
  list: AuctionList | null
  error: string
  loading: boolean
  stars: string[]
  strategyCount: number
  onMode: (mode: RightMode) => void
  onOpen: (code: string, name: string) => void
  onToggleStar: (code: string) => void
  onSelectTheme?: (id: string, name: string) => void
}) {
  const [viewMode, setViewMode] = useState<ViewMode>("theme")
  const [filter, setFilter] = useState<FilterTab>("all")
  const [hideOneWord, setHideOneWord] = useState(true)
  const [sort, setSort] = useState<{ key: SortKey; dir: "asc" | "desc" }>({ key: "score", dir: "desc" })
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({})

  const filteredItems = useMemo(() => {
    return (list?.items || []).filter((row) => {
      if (hideOneWord && row.is_one_word) return false
      if (filter === "qualified" && !row.qualified) return false
      if (filter === "zt" && row.prev_kind !== "zt") return false
      if (filter === "zb" && row.prev_kind !== "zb") return false
      return true
    })
  }, [list, filter, hideOneWord])

  const flatRows = useMemo(() => {
    return [...filteredItems].sort((a, b) => {
      if (sort.key === "score") {
        const aBlock = a.is_one_word || a.veto ? 1 : 0
        const bBlock = b.is_one_word || b.veto ? 1 : 0
        if (aBlock !== bBlock) return aBlock - bBlock
      }
      const av = a[sort.key]
      const bv = b[sort.key]
      if (av == null && bv == null) return 0
      if (av == null) return 1
      if (bv == null) return -1
      return sort.dir === "desc" ? Number(bv) - Number(av) : Number(av) - Number(bv)
    })
  }, [filteredItems, sort])

  const groupedBlocks = useMemo<GroupedBlock[]>(() => {
    if (!filteredItems.length) return []
    const byCode = new Map(filteredItems.map((row) => [row.code, row]))
    const rawGroups = list?.theme_groups || []

    const sortGroupRows = (rows: AuctionRow[]) =>
      [...rows].sort((a, b) => {
        if (sort.key === "score" && sort.dir === "desc") {
          const aBlock = a.is_one_word || a.veto ? 1 : 0
          const bBlock = b.is_one_word || b.veto ? 1 : 0
          if (aBlock !== bBlock) return aBlock - bBlock
          const aRole = a.role ? (ROLE_ORDER[a.role] ?? 9) : 9
          const bRole = b.role ? (ROLE_ORDER[b.role] ?? 9) : 9
          if (aRole !== bRole) return aRole - bRole
        }
        const av = a[sort.key]
        const bv = b[sort.key]
        if (av == null && bv == null) return 0
        if (av == null) return 1
        if (bv == null) return -1
        return sort.dir === "desc" ? Number(bv) - Number(av) : Number(av) - Number(bv)
      })

    if (rawGroups.length) {
      const blocks: GroupedBlock[] = []
      const seen = new Set<string>()
      for (const group of rawGroups) {
        const rows = group.codes
          .map((code) => byCode.get(code))
          .filter((row): row is AuctionRow => Boolean(row))
        if (!rows.length) continue
        rows.forEach((r) => seen.add(r.code))
        blocks.push({ group, rows: sortGroupRows(rows) })
      }
      const leftovers = filteredItems.filter((r) => !seen.has(r.code))
      if (leftovers.length) {
        blocks.push({
          group: {
            name: "其他（独立逻辑）",
            board_id: "",
            count: leftovers.length,
            qualified_count: leftovers.filter((r) => r.qualified).length,
            avg_score: null,
            leaders: [],
            core_army: [],
            frontline: [],
            codes: leftovers.map((r) => r.code),
          },
          rows: sortGroupRows(leftovers),
        })
      }
      return blocks
    }

    // 兜底：若接口尚未返回 theme_groups，按 row.theme_group 即时聚合
    const buckets = new Map<string, AuctionRow[]>()
    for (const row of filteredItems) {
      const key = row.theme_group || "其他（独立逻辑）"
      const arr = buckets.get(key) || []
      arr.push(row)
      buckets.set(key, arr)
    }
    return Array.from(buckets.entries()).map(([name, rows]) => ({
      group: {
        name,
        board_id: rows.find((r) => r.theme_board_id)?.theme_board_id || "",
        count: rows.length,
        qualified_count: rows.filter((r) => r.qualified).length,
        avg_score: null,
        leaders: [],
        core_army: [],
        frontline: [],
        codes: rows.map((r) => r.code),
      },
      rows: sortGroupRows(rows),
    }))
  }, [filteredItems, list?.theme_groups, sort])

  function toggleSort(key: SortKey) {
    setSort((cur) => (cur.key === key ? { key, dir: cur.dir === "desc" ? "asc" : "desc" } : { key, dir: "desc" }))
  }

  function toggleGroup(name: string) {
    setCollapsed((prev) => ({ ...prev, [name]: !prev[name] }))
  }

  const ruleTooltip = [
    list?.note || "昨日涨停+昨日炸板候选池，剔除 ST 与买不进的一字板。",
    "五维 100 分：9:20–9:25 斜率(25) + 9:20 撤单健康(20，核按钮否决) + 爆量比5%~15%(12) + 资金额≥2000万(8) + 竞价换手0.5%~3.5%(5) + 健康开盘区间(10，惩罚≥7%准一字) + 9:24 未匹配承接(10) + 题材大盘共振(10)。",
    "题材角色标注（共振 ≥ 2 家组内）：",
    "· 龙头：昨日涨停且具备高度（连板≥2 或几天几板≥2）的组内最高标杆（全首板组不强造假龙头）。",
    "· 中军：流通市值 ≥ 120 亿（优先 ≥ 150 亿）+ 昨成交 ≥ 12 亿或竞价 ≥ 4000 万 + 昨换手 < 32%（防高换手妖股错标）。",
    "· 前排：非一字、未否决的同题材竞价先锋（竞价分 ≥ 65，按达标与竞价分排序最多 3 只）。",
    "动态阈值：全A 进军≥75 / 震荡≥82 / 撤军≥85。",
  ].join("\n")

  const ztCount = useMemo(() => (list?.items || []).filter((r) => r.prev_kind === "zt").length, [list])
  const zbCount = useMemo(() => (list?.items || []).filter((r) => r.prev_kind === "zb").length, [list])
  const resonantThemeCount = useMemo(
    () => (list?.theme_groups || []).filter((g) => g.name !== "其他（独立逻辑）" && g.count >= 2).length,
    [list?.theme_groups],
  )

  function renderRoleSummaryChips(
    role: AuctionRole,
    members: AuctionThemeMember[],
    visibleSet: Set<string>,
  ) {
    const shown = members.filter((m) => visibleSet.has(m.code))
    if (!shown.length) return null
    return (
      <span className="inline-flex flex-wrap items-center gap-1">
        <span className={`rounded px-1 py-px text-[10px] leading-tight ${roleBadgeClass(role)}`}>{role}</span>
        {shown.map((m) => (
          <button
            key={m.code}
            type="button"
            className="rounded bg-panel-2/80 px-1 py-px text-[11px] text-paper hover:bg-panel-2 hover:text-gold"
            title={m.role_reason || `${m.name}（${m.prev_board_label}）`}
            onClick={(event) => {
              event.stopPropagation()
              onOpen(m.code, m.name)
            }}
          >
            {m.name}
            {role === "龙头" && m.prev_board_label ? (
              <span className="ml-0.5 text-[10px] text-up/90">{m.prev_board_label}</span>
            ) : null}
          </button>
        ))}
      </span>
    )
  }

  function renderRow(row: AuctionRow) {
    const starred = stars.includes(row.code)
    const reasonText = row.prev_reason || ""
    return (
      <tr
        key={row.code}
        className="cursor-pointer border-t border-line/70 hover:bg-panel-2"
        onClick={() => onOpen(row.code, row.name)}
      >
        <td onClick={(event) => event.stopPropagation()}>
          <button
            type="button"
            className={`text-sm ${starred ? "text-gold" : "text-muted hover:text-paper"}`}
            aria-label={starred ? "移出自选" : "加入自选"}
            onClick={() => onToggleStar(row.code)}
          >
            {starred ? "★" : "☆"}
          </button>
        </td>
        <td className="num whitespace-nowrap text-muted">{row.code}</td>
        <td className="whitespace-nowrap">
          <span className="inline-flex items-center gap-1">
            <span className="text-paper">{row.name}</span>
            {row.role && (
              <span
                className={`rounded px-1 py-px text-[10px] leading-tight ${roleBadgeClass(row.role)}`}
                title={row.role_reason || row.role}
              >
                {row.role}
              </span>
            )}
            <span
              className={`rounded px-1 py-px text-[10px] leading-tight ${
                row.prev_kind === "zb" ? "bg-[#6ec9d8]/15 text-[#6ec9d8]" : "bg-gold/15 text-gold"
              }`}
            >
              {row.prev_board_label}
            </span>
          </span>
        </td>
        <td className="num whitespace-nowrap text-right" title={breakdownTooltip(row)}>
          <span className={`inline-block rounded border px-1.5 py-px text-[11px] font-medium ${scoreTone(row)}`}>
            {row.score == null ? "—" : row.score.toFixed(1)}
          </span>
        </td>
        <td className={`num whitespace-nowrap text-right ${toneClass(row.open_pct)}`}>
          {pct(row.open_pct)}
        </td>
        <td className={`num whitespace-nowrap text-right ${toneClass(row.pct)}`}>
          {pct(row.pct)}
        </td>
        <td className={`num whitespace-nowrap text-right ${row.auction_amount != null && row.auction_amount < 1e7 ? "text-muted" : "text-paper"}`}>
          {row.auction_amount == null ? "—" : amount(row.auction_amount)}
        </td>
        <td
          className={`num whitespace-nowrap text-right ${
            row.vol_ratio == null
              ? "text-muted"
              : row.vol_ratio >= 5 && row.vol_ratio <= 15
                ? "text-gold"
                : row.vol_ratio > 30
                  ? "text-down"
                  : "text-paper"
          }`}
        >
          {row.vol_ratio == null ? "—" : `${row.vol_ratio.toFixed(1)}%`}
        </td>
        <td
          className={`num whitespace-nowrap text-right ${
            row.auction_turnover == null
              ? "text-muted"
              : row.auction_turnover > 5
                ? "text-down"
                : "text-paper"
          }`}
        >
          {row.auction_turnover == null ? "—" : `${row.auction_turnover.toFixed(2)}%`}
        </td>
        <td
          className={`num whitespace-nowrap text-right ${toneClass(row.unmatched_net)}`}
          title={
            row.unmatched_net == null
              ? "未录到盘前 09:15–09:25 实时未匹配单"
              : `9:24 未匹配净额 ${unmatchedText(row.unmatched_net)}${row.unmatched_imbalance != null ? `（失衡 ${row.unmatched_imbalance > 0 ? "+" : ""}${row.unmatched_imbalance}%）` : ""}`
          }
        >
          {unmatchedText(row.unmatched_net)}
        </td>
        <td className="max-w-[11.5rem]">
          <div className="flex items-center gap-1">
            {viewMode === "flat" && row.theme_group && row.theme_group !== "其他（独立逻辑）" ? (
              <span className="shrink-0 rounded bg-panel-2 px-1 py-px text-[10px] text-paper/85">
                {row.theme_group}
              </span>
            ) : null}
            {reasonText ? (
              <span className="min-w-0 flex-1 truncate text-[11px] text-paper/85" title={reasonText}>
                {reasonText}
              </span>
            ) : (
              <span className="text-[11px] text-muted">{row.industry || "—"}</span>
            )}
            {row.tags.slice(0, 1).map((tag) => (
              <span
                key={tag}
                className={`shrink-0 rounded px-1 py-px text-[10px] ${
                  tag.includes("否决") || tag.includes("一字") || tag.includes("过热") || tag.includes("压单") || tag.includes("撤单")
                    ? "bg-down/15 text-down"
                    : "bg-ink text-gold/90"
                }`}
              >
                {tag}
              </span>
            ))}
          </div>
        </td>
      </tr>
    )
  }

  return (
    <section className="flex min-h-0 min-w-0 flex-1 flex-col rounded-md border border-line bg-panel">
      {loading && (
        <div className="shrink-0 border-b border-line bg-ink/40 px-2 py-0.5 text-[11px] text-muted">
          {list ? "正在刷新竞价数据…" : "竞价候选池加载中…"}
        </div>
      )}
      <header className="flex shrink-0 flex-col gap-1 border-b border-line px-2 py-1">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-md bg-ink p-0.5 text-[12px]">
            {([
              ["board", "板块成分"],
              ["market", "全市场"],
              ["watch", `自选 ${stars.length}`],
              ["strategy", `进军半路 ${strategyCount}`],
              ["auction", "竞价选股"],
            ] as const).map(([id, label]) => (
              <button
                key={id}
                type="button"
                className={`rounded px-2 py-0.5 ${id === "auction" ? "bg-panel-2 text-paper" : "text-muted hover:text-paper"}`}
                onClick={() => onMode(id)}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="flex min-w-0 flex-wrap items-center gap-1.5 text-[12px]">
            <span className="font-medium text-paper">竞价选股</span>
            {list && (
              <span className="num text-[11.5px] text-muted">
                {list.trade_date.slice(4, 6)}-{list.trade_date.slice(6, 8)}
                {" · "}
                <span className="text-gold">达标 {list.qualified_count}</span>
                /{list.total_count}
                {resonantThemeCount > 0 ? ` · ${resonantThemeCount}主线` : ""}
                {" · 线≥"}
                {list.threshold}
                {list.march ? `(${list.march})` : ""}
              </span>
            )}
            <span
              className="inline-flex h-4 w-4 cursor-help items-center justify-center rounded-full border border-line/80 text-[10px] text-muted hover:border-gold/60 hover:text-paper"
              title={ruleTooltip}
              aria-label="竞价打分与题材角色规则说明"
            >
              ?
            </span>
          </div>
          {list && (
            <span
              className={`ml-auto rounded px-1.5 py-0.5 text-[10.5px] ${
                list.live_captured
                  ? "bg-up/15 text-up"
                  : list.is_preopen_watch
                    ? "bg-gold/15 text-gold"
                    : "bg-ink text-muted"
              }`}
              title={list.note}
            >
              {list.themes_pending
                ? "题材聚簇补齐中…"
                : list.live_captured
                  ? "已录盘前轨迹"
                  : list.is_preopen_watch
                    ? "09:15 启动采样"
                    : "09:25 还原模式"}
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px]">
          <div className="flex rounded bg-ink p-0.5">
            {([
              ["theme", "按题材分组"],
              ["flat", "按评分平铺"],
            ] as const).map(([id, label]) => (
              <button
                key={id}
                type="button"
                className={`rounded px-1.5 py-0.5 ${viewMode === id ? "bg-panel-2 text-paper" : "text-muted hover:text-paper"}`}
                onClick={() => setViewMode(id)}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="flex gap-1">
            {([
              ["all", `全部 ${list?.total_count ?? 0}`],
              ["qualified", `仅达标 ${list?.qualified_count ?? 0}`],
              ["zt", `昨涨停 ${ztCount}`],
              ["zb", `昨炸板 ${zbCount}`],
            ] as const).map(([id, label]) => (
              <button
                key={id}
                type="button"
                className={`rounded px-1.5 py-0.5 ${filter === id ? "bg-panel-2 text-paper" : "text-muted hover:text-paper"}`}
                onClick={() => setFilter(id)}
              >
                {label}
              </button>
            ))}
          </div>
          <label className="flex cursor-pointer items-center gap-1 text-muted">
            <input
              type="checkbox"
              className="accent-gold"
              checked={hideOneWord}
              onChange={(event) => setHideOneWord(event.target.checked)}
            />
            隐藏一字板{list?.one_word_count ? `(${list.one_word_count})` : ""}
          </label>
          <span className="ml-auto hidden truncate text-[11px] text-muted/80 xl:inline" title={ruleTooltip}>
            悬停「龙头/中军/前排」或「竞价分」看依据
          </span>
        </div>
      </header>
      {error && <p className="px-3 py-4 text-sm text-up">{error}</p>}
      {!error && (
        <div className="scroll min-h-0 w-full max-w-full flex-1 overflow-auto">
          <table className="dense w-full border-collapse text-left text-[12px]">
            <thead className="sticky top-0 z-10 bg-panel text-[11px] text-muted">
              <tr>
                <th className="w-6 font-normal" />
                <th className="font-normal">代码</th>
                <th className="font-normal">名称 / 角色</th>
                {(
                  [
                    ["score", "竞价分", "五维 100 分制综合打分（悬停单元格看明细）"],
                    ["open_pct", "竞价涨幅", "09:25 集合竞价开盘涨幅（相对昨收）"],
                    ["pct", "现涨幅", "当前实时 / 收盘涨跌幅"],
                    ["auction_amount", "竞价额", "09:25 集合竞价成交额（≥2000万为健康资金下限）"],
                    ["vol_ratio", "爆量比", "09:25 竞价额 ÷ 昨日全天成交额（5%~15% 最佳，>30% 过热）"],
                    ["auction_turnover", "换手", "09:25 竞价额 ÷ 流通市值（0.5%~3.5% 健康，>5% 过热）"],
                    ["unmatched_net", "未匹配", "09:24:55 买/卖未匹配净额（仅盘前 09:15–09:25 在线时录得）"],
                  ] as const
                ).map(([key, label, tip]) => (
                  <th key={key} className="whitespace-nowrap text-right font-normal" title={tip}>
                    <button
                      type="button"
                      className="inline-flex items-center gap-0.5 hover:text-paper"
                      onClick={() => toggleSort(key)}
                    >
                      {label}
                      {sort.key === key && (sort.dir === "desc" ? "↓" : "↑")}
                    </button>
                  </th>
                ))}
                <th className="font-normal" title="昨日涨停原因（悬停看全文）与竞价信号标签">涨停原因</th>
              </tr>
            </thead>
            <tbody>
              {viewMode === "theme"
                ? groupedBlocks.map(({ group, rows: groupRows }) => {
                    const isCollapsed = Boolean(collapsed[group.name])
                    const visibleSet = new Set(groupRows.map((r) => r.code))
                    const qualInGroup = groupRows.filter((r) => r.qualified).length
                    const isOther = group.name === "其他（独立逻辑）"
                    return (
                      <Fragment key={group.name}>
                        <tr
                          className="cursor-pointer border-t border-line bg-ink/80 hover:bg-ink"
                          onClick={() => toggleGroup(group.name)}
                        >
                          <td colSpan={11} className="px-2 py-1">
                            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px]">
                              <span className="inline-flex items-center gap-1 font-medium text-paper">
                                <span className="text-[10px] text-muted">{isCollapsed ? "▸" : "▾"}</span>
                                <span>{group.name}</span>
                                <span className="num text-[11px] font-normal text-muted">
                                  {groupRows.length}家
                                </span>
                                {qualInGroup > 0 && (
                                  <span className="num rounded bg-gold/15 px-1 py-px text-[10px] font-normal text-gold">
                                    达标 {qualInGroup}
                                  </span>
                                )}
                              </span>
                              {group.board_id && onSelectTheme && (
                                <button
                                  type="button"
                                  className="rounded border border-line/80 px-1.5 py-px text-[10.5px] text-muted hover:border-gold/60 hover:text-paper"
                                  onClick={(event) => {
                                    event.stopPropagation()
                                    onSelectTheme(group.board_id, group.name)
                                  }}
                                >
                                  看板块
                                </button>
                              )}
                              {!isOther && (
                                <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                                  {renderRoleSummaryChips("龙头", group.leaders, visibleSet)}
                                  {renderRoleSummaryChips("中军", group.core_army, visibleSet)}
                                  {renderRoleSummaryChips("前排", group.frontline, visibleSet)}
                                </div>
                              )}
                            </div>
                          </td>
                        </tr>
                        {!isCollapsed && groupRows.map((row) => renderRow(row))}
                      </Fragment>
                    )
                  })
                : flatRows.map((row) => renderRow(row))}
              {filteredItems.length === 0 && (
                <tr>
                  <td colSpan={11} className="px-3 py-8 text-sm text-muted">
                    {loading
                      ? "正在拉取竞价候选池与 09:25 竞价额…"
                      : filter === "qualified"
                        ? `当前全A节奏门槛 ≥ ${list?.threshold ?? 82} 分，暂无达标标的（可切「全部」查看候选与打分明细）。`
                        : "当前筛选下没有候选股票"}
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
