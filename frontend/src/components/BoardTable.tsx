import type { Board } from "../types"
import { num, pct, toneClass } from "../format"

function cell(value: number | null | undefined, digits = 0) {
  if (value == null) return "—"
  return num(value, digits)
}

export function BoardTable({
  kind,
  items,
  selectedId,
  error,
  source,
  drillParent,
  loading,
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
  onKind: (kind: "industry" | "concept") => void
  onSelect: (board: Board) => void
  onDrill: (board: Board) => void
  onBack: () => void
}) {
  return (
    <section className="flex min-h-0 min-w-0 flex-1 flex-col rounded-md border border-line bg-panel">
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-1 border-b border-line px-2 py-1">
        <div className="flex rounded-md bg-ink p-0.5 text-[13px]">
          {(["industry", "concept"] as const).map((item) => (
            <button
              key={item}
              type="button"
              className={`rounded-md px-3 py-1 ${kind === item ? "bg-panel-2 text-paper" : "text-muted"}`}
              onClick={() => onKind(item)}
            >
              {item === "industry" ? "申万一级" : "概念"}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
          {drillParent && (
            <button type="button" className="rounded-md bg-ink px-2 py-1 text-paper" onClick={onBack}>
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
        <div className="scroll min-h-0 w-full max-w-full flex-1 overflow-auto">
          <table className="dense w-full min-w-[640px] border-collapse text-left text-[12px]">
            <thead className="sticky top-0 bg-panel text-[11px] text-muted">
              <tr>
                <th className="font-normal">名称</th>
                {["涨", "跌", "平"].map((label) => (
                  <th key={label} className="compact-count font-normal">{label}</th>
                ))}
                <th className="font-normal">均涨幅</th>
                {kind === "industry" && <th className="font-normal">较开盘</th>}
                {kind === "industry" && <th className="font-normal">涨速</th>}
                {["涨停", "炸板", "跌停"].map((label) => (
                  <th key={label} className="compact-count font-normal">{label}</th>
                ))}
                <th className="font-normal">领涨</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr
                  key={item.id}
                  className={`cursor-pointer border-t border-line/70 hover:bg-panel-2 ${selectedId === item.id ? "bg-panel-2 shadow-[inset_3px_0_0_#c73e3a]" : ""}`}
                  onClick={() => onSelect(item)}
                >
                  <td>
                    <div className="flex items-center gap-2">
                      <span>{item.name}</span>
                      {kind === "industry" && !drillParent && (
                        <button
                          type="button"
                          className="rounded bg-ink px-1.5 py-0.5 text-[11px] text-gold"
                          onClick={(event) => {
                            event.stopPropagation()
                            onDrill(item)
                          }}
                        >
                          二级
                        </button>
                      )}
                    </div>
                    <div className="text-[11px] text-muted">{item.count == null ? "" : `${item.count} 家`}</div>
                  </td>
                  <td className="compact-count num text-up">{cell(item.up)}</td>
                  <td className="compact-count num text-down">{cell(item.down)}</td>
                  <td className="compact-count num text-muted">{cell(item.flat)}</td>
                  <td className={`num ${toneClass(item.pct)}`}>{pct(item.pct)}</td>
                  {kind === "industry" && <td className={`num ${toneClass(item.vs_open)}`}>{pct(item.vs_open)}</td>}
                  {kind === "industry" && <td className={`num ${toneClass(item.speed)}`}>{pct(item.speed)}</td>}
                  <td className="compact-count num">{cell(item.limit_up)}</td>
                  <td className="compact-count num">{cell(item.broken)}</td>
                  <td className="compact-count num">{cell(item.limit_down)}</td>
                  <td>
                    <span>{item.leader_name || "—"}</span>
                    <span className={`num ml-1 ${toneClass(item.leader_pct)}`}>{item.leader_pct == null ? "" : pct(item.leader_pct)}</span>
                  </td>
                </tr>
              ))}
              {items.length === 0 && (
                <tr>
                  <td colSpan={kind === "industry" ? 11 : 9} className="px-3 py-6 text-muted">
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
