import type { Breadth } from "../types"
import { num } from "../format"

export function BreadthBar({ data, error }: { data: Breadth | null; error: string }) {
  if (error && !data) {
    return <p className="mt-1.5 rounded-md border border-up/40 bg-panel px-2 py-1 text-[13px] text-up">{error}</p>
  }
  const cells = [
    ["上涨", data?.up],
    ["下跌", data?.down],
    ["平盘", data?.flat],
    ["上涨占比", data?.up_ratio == null ? null : `${data.up_ratio.toFixed(1)}%`],
    ["涨停", data?.limit_up],
    ["炸板", data?.broken],
    ["跌停", data?.limit_down],
    [
      "封板率",
      data?.seal_rate != null
        ? `${data.seal_rate.toFixed(1)}%`
        : data?.broken_rate != null
          ? `${(100 - data.broken_rate).toFixed(1)}%`
          : null,
    ],
  ] as const
  return (
    <section className="mt-1.5 flex flex-wrap items-baseline gap-x-3 gap-y-0.5 rounded-md border border-line bg-panel px-2 py-1" title={data?.note || ""}>
      {cells.map(([label, value]) => (
        <span key={label} className="text-[12px]">
          <span className="text-muted">{label}</span>
          <span className={`num ml-1 ${label === "上涨" || label === "涨停" ? "text-up" : label === "下跌" || label === "跌停" ? "text-down" : "text-paper"}`}>
            {value == null ? "—" : typeof value === "number" ? num(value, 0) : value}
          </span>
        </span>
      ))}
      {error && <span className="text-[11px] text-up">{error}</span>}
    </section>
  )
}
