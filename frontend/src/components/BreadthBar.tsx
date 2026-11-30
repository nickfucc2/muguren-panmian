import type { Breadth } from "../types"
import { num } from "../format"

export function BreadthBar({ data, error }: { data: Breadth | null; error: string }) {
  if (error && !data) {
    return <p className="mt-3 rounded-xl border border-up/40 bg-panel px-3 py-3 text-sm text-up">{error}</p>
  }
  const cells = [
    ["上涨", data?.up],
    ["下跌", data?.down],
    ["平盘", data?.flat],
    ["上涨占比", data?.up_ratio == null ? null : `${data.up_ratio.toFixed(1)}%`],
    ["涨停", data?.limit_up],
    ["炸板", data?.broken],
    ["跌停", data?.limit_down],
    ["炸板率", data?.broken_rate == null ? null : `${data.broken_rate.toFixed(1)}%`],
  ] as const
  return (
    <section className="mt-3 rounded-xl border border-line bg-panel px-3 py-2">
      <div className="flex flex-wrap items-end gap-x-5 gap-y-2">
        {cells.map(([label, value]) => (
          <div key={label}>
            <div className="text-[11px] text-muted">{label}</div>
            <div className={`num text-base ${label === "上涨" || label === "涨停" ? "text-up" : label === "下跌" || label === "跌停" ? "text-down" : "text-paper"}`}>
              {value == null ? "—" : typeof value === "number" ? num(value, 0) : value}
            </div>
          </div>
        ))}
      </div>
      <p className="mt-1 text-[11px] text-muted">{data?.note || "涨跌家数加载中"}{error ? ` · ${error}` : ""}</p>
    </section>
  )
}
