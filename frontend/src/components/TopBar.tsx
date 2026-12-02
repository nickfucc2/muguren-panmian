import type { SearchHit, Session } from "../types"
import { clock } from "../format"

function hitLabel(hit: SearchHit): string {
  if (hit.type === "stock") return hit.code
  if (hit.label) return hit.label
  if (hit.path?.includes("申万一级")) return "申万一级"
  if (hit.path?.includes("申万二级")) return "申万二级"
  if (hit.path?.includes("申万三级")) return "申万三级"
  if (hit.kind === "industry") return "申万"
  return "概念"
}

export function TopBar({
  session,
  quoteTime,
  quoteDate,
  busy,
  stale,
  query,
  hits,
  onQuery,
  onPick,
}: {
  session: Session | null
  quoteTime: string | null
  quoteDate: string | null
  busy: boolean
  stale: boolean
  query: string
  hits: SearchHit[]
  onQuery: (value: string) => void
  onPick: (hit: SearchHit) => void
}) {
  const active = session?.active
  const poll = session?.polls.indices
  return (
    <header className="sticky top-0 z-30 border-b border-line/80 bg-ink/90 backdrop-blur">
      <div className="mx-auto flex max-w-[1680px] flex-wrap items-center gap-2 px-3 py-1">
        <div className="flex items-center gap-2">
          <span className="grid h-7 w-7 place-items-center rounded border border-seal text-sm text-paper" aria-hidden="true">
            牧
          </span>
          <div className="leading-none">
            <div className="text-sm font-medium">牧股人</div>
            <div className="mt-0.5 text-[11px] text-muted">短线盘面</div>
          </div>
        </div>
        <div className="relative w-[168px] shrink-0 sm:w-[200px] md:w-[220px]">
          <input
            value={query}
            onChange={(event) => onQuery(event.target.value)}
            placeholder="个股 / 概念 / 板块"
            aria-label="搜索个股、概念或申万板块"
            className="w-full rounded-md border border-line bg-panel px-2 py-1 text-[13px] outline-none placeholder:text-muted"
          />
          {query.trim() && (
            <ul className="absolute z-40 mt-1 max-h-80 w-[min(320px,70vw)] overflow-auto rounded-lg border border-line bg-panel py-1 shadow-2xl" role="listbox">
              {hits.length === 0 && <li className="px-3 py-2 text-sm text-muted">没有匹配</li>}
              {hits.map((hit) => (
                <li key={hit.type === "stock" ? hit.code : hit.id}>
                  <button
                    type="button"
                    className="flex w-full items-center justify-between gap-3 px-3 py-1.5 text-left text-sm hover:bg-panel-2"
                    onClick={() => onPick(hit)}
                  >
                    <span className="min-w-0">
                      <span className="block truncate">{hit.name}</span>
                      {hit.type === "stock" && hit.board_path && (
                        <span className="block truncate text-[11px] text-muted">{hit.board_path}</span>
                      )}
                      {hit.type === "board" && hit.path && (
                        <span className="block truncate text-[11px] text-muted">{hit.path}</span>
                      )}
                    </span>
                    <span className="num shrink-0 text-[11px] text-muted">{hitLabel(hit)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-muted">
          <span className="inline-flex items-center gap-1.5 text-paper">
            <span className={`h-1.5 w-1.5 rounded-full ${active ? "bg-up" : "bg-muted"}`} />
            {session?.label || "读取时段"}
          </span>
          <span className="num">行情 {clock(quoteTime)}</span>
          {quoteDate && <span className="num">{quoteDate}</span>}
          <span>{busy ? "更新中" : stale ? "沿用稍早快照" : active ? `约 ${poll} 秒刷新` : "收盘快照"}</span>
          <span title="腾讯指数 · 东财外围/涨停 · 申万行业">腾讯 · 东财 · 申万</span>
        </div>
      </div>
    </header>
  )
}
