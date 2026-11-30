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
  stale,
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
  stale: boolean
  source: string
  drillParent: string | null
  loading: boolean
  onKind: (kind: "industry" | "concept") => void
  onSelect: (board: Board) => void
  onDrill: (board: Board) => void
  onBack: () => void
}) {
  return (
    <section className="rounded-xl border border-line bg-panel">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3 py-2">
        <div className="flex rounded-lg bg-ink p-0.5 text-sm">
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
              返回申万一级
            </button>
          )}
          <span>{stale ? "沿用稍早快照 · " : ""}{source || "板块"}</span>
          <span>{drillParent ? `申万二级 · ${drillParent}` : "行业榜是申万2021一级，点「二级」看更细的行业"}</span>
        </div>
      </header>
      {error && <p className="px-3 py-4 text-sm text-up">{error}</p>}
      {!error && (
        <div className="scroll max-h-[340px] overflow-auto">
          <table className="w-full min-w-[760px] border-collapse text-left text-[13px]">
            <thead className="sticky top-0 bg-panel text-[11px] text-muted">
              <tr>
                {["名称", "涨", "跌", "平", "均涨幅", "较开盘", "涨速", "涨停", "炸板", "跌停", "领涨"].map((label) => (
                  <th key={label} className="px-2 py-1.5 font-normal">{label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr
                  key={item.id}
                  className={`cursor-pointer border-t border-line/70 hover:bg-panel-2 ${selectedId === item.id ? "bg-panel-2 shadow-[inset_3px_0_0_#c73e3a]" : ""}`}
                  onClick={() => onSelect(item)}
                >
                  <td className="px-2 py-1.5">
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
                  <td className="num px-2 text-up">{cell(item.up)}</td>
                  <td className="num px-2 text-down">{cell(item.down)}</td>
                  <td className="num px-2 text-muted">{cell(item.flat)}</td>
                  <td className={`num px-2 ${toneClass(item.pct)}`}>{pct(item.pct)}</td>
                  <td className={`num px-2 ${toneClass(item.vs_open)}`}>{pct(item.vs_open)}</td>
                  <td className={`num px-2 ${toneClass(item.speed)}`}>{pct(item.speed)}</td>
                  <td className="num px-2">{cell(item.limit_up)}</td>
                  <td className="num px-2">{cell(item.broken)}</td>
                  <td className="num px-2">{cell(item.limit_down)}</td>
                  <td className="px-2">
                    <span>{item.leader_name || "—"}</span>
                    <span className={`num ml-1 ${toneClass(item.leader_pct)}`}>{item.leader_pct == null ? "" : pct(item.leader_pct)}</span>
                  </td>
                </tr>
              ))}
              {items.length === 0 && (
                <tr>
                  <td colSpan={11} className="px-3 py-6 text-muted">{loading ? "申万二级加载中" : "板块列表还是空的"}</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
