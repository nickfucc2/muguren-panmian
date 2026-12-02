import type { Breadth, GlobalQuote, IndexCard } from "../types"
import { num, pct, signed, toneClass } from "../format"
import { Sparkline } from "./Sparkline"

export function IndexStrip({
  items,
  error,
  globalItems,
  globalError,
  breadth,
  breadthError,
}: {
  items: IndexCard[]
  error: string
  globalItems: GlobalQuote[]
  globalError: string
  breadth: Breadth | null
  breadthError: string
}) {
  const breadthCells = [
    ["上涨", breadth?.up, "up"],
    ["下跌", breadth?.down, "down"],
    ["平盘", breadth?.flat, "flat"],
    ["上涨占比", breadth?.up_ratio == null ? null : `${breadth.up_ratio.toFixed(1)}%`, "flat"],
    ["涨停", breadth?.limit_up, "up"],
    ["炸板", breadth?.broken, "flat"],
    ["跌停", breadth?.limit_down, "down"],
    ["炸板率", breadth?.broken_rate == null ? null : `${breadth.broken_rate.toFixed(1)}%`, "flat"],
  ] as const

  return (
    <section className="mt-1">
      {error && <p className="mb-1 rounded-md border border-up/40 bg-up/10 px-2 py-1 text-[12px] text-up">{error}</p>}
      <div className="grid grid-cols-2 gap-1 md:grid-cols-3 xl:grid-cols-5">
        {(items.length ? items : Array.from({ length: 5 }, (_, index) => ({
          symbol: String(index),
          name: "指数",
          price: null,
          pct: null,
          change: null,
          spark: [],
        }))).map((item) => {
          const up = (item.pct ?? 0) >= 0
          return (
            <article key={item.symbol} className="flex items-center gap-2 rounded-md border border-line bg-panel px-2 py-1">
              <div className="min-w-0 flex-1">
                <div className="truncate text-[11px] leading-none text-muted">{item.name}</div>
                <div className={`num mt-0.5 text-base font-medium leading-none ${toneClass(item.pct)}`}>{item.price == null ? "—" : item.price.toFixed(2)}</div>
                <div className={`num text-[11px] leading-none ${toneClass(item.pct)}`}>
                  {pct(item.pct)} <span className="ml-1">{signed(item.change)}</span>
                </div>
              </div>
              <div className="w-16 shrink-0">
                <Sparkline points={item.spark || []} up={up && (item.pct ?? 0) !== 0 ? (item.pct ?? 0) > 0 : up} />
              </div>
            </article>
          )
        })}
      </div>
      <div
        className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-0.5 rounded-md border border-line bg-panel px-2 py-1 text-[11px] leading-none"
        title={breadth?.note || ""}
      >
        {breadthCells.map(([label, value, tone]) => (
          <span key={label}>
            <span className="text-muted">{label}</span>
            <span className={`num ml-1 ${tone === "up" ? "text-up" : tone === "down" ? "text-down" : "text-paper"}`}>
              {value == null ? "—" : typeof value === "number" ? num(value, 0) : value}
            </span>
          </span>
        ))}
        {breadthError && <span className="text-up">{breadthError}</span>}
        <span className="text-line">|</span>
        {globalError && <span className="text-muted">{globalError}</span>}
        {!globalError && globalItems.length === 0 && <span className="text-muted">外围加载中</span>}
        {globalItems.map((item) => (
          <span key={item.symbol} className="text-muted">
            {item.name}
            <span className={`num ml-1 ${toneClass(item.pct)}`}>{pct(item.pct)}</span>
          </span>
        ))}
      </div>
    </section>
  )
}
