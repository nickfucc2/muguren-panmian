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

function SearchIcon({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden="true"
      focusable="false"
    >
      <circle cx="8.5" cy="8.5" r="5.25" stroke="currentColor" strokeWidth="1.5" />
      <path d="M12.4 12.4 16.2 16.2" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  )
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
      <div className="relative mx-auto flex max-w-[1680px] flex-wrap items-center gap-x-3 gap-y-1 px-3 py-1">
        <div className="flex min-w-0 items-center gap-2">
          <span className="grid h-7 w-7 shrink-0 place-items-center rounded border border-seal text-sm text-paper" aria-hidden="true">
            牧
          </span>
          <div className="min-w-0 leading-none">
            <div className="truncate text-sm font-medium">牧股人</div>
            <div className="mt-0.5 truncate text-[11px] text-muted">短线盘面</div>
          </div>
        </div>

        {/* 桌面：绝对居中；窄屏：跟在品牌后，不再贴死左边 */}
        <div className="relative mx-auto w-[168px] shrink-0 sm:w-[200px] md:absolute md:left-1/2 md:mx-0 md:w-[220px] md:-translate-x-1/2">
          <SearchIcon className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted/55" />
          <input
            value={query}
            onChange={(event) => onQuery(event.target.value)}
            placeholder="个股 / 概念 / 板块"
            aria-label="搜索个股、概念或申万板块"
            className="w-full rounded-md border border-line bg-panel py-1 pl-7 pr-2 text-[13px] outline-none placeholder:text-muted/70"
          />
          {query.trim() && (
            <ul className="absolute left-1/2 z-40 mt-1 max-h-80 w-[min(320px,70vw)] -translate-x-1/2 overflow-auto rounded-lg border border-line bg-panel py-1 shadow-2xl" role="listbox">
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

        <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-x-3 gap-y-1 text-[12px] text-muted">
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
