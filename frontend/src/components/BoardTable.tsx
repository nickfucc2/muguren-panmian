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
  onKind,
  onSelect,
}: {
  kind: "industry" | "concept"
  items: Board[]
  selectedId: string | null
  error: string
  stale: boolean
  source: string
  onKind: (kind: "industry" | "concept") => void
  onSelect: (board: Board) => void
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
              {item === "industry" ? "行业" : "概念"}
            </button>
          ))}
        </div>
        <div className="text-[11px] text-muted">
          {stale ? "沿用稍早快照 · " : ""}
          {source || "板块"}
          <span className="ml-2">点一行后才统计涨跌家数和涨停个数，没点开的行是「—」</span>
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
                    <div>{item.name}</div>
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
                  <td colSpan={11} className="px-3 py-6 text-muted">板块列表还是空的</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
