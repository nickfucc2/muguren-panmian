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
    ["涨占比", breadth?.up_ratio == null ? null : `${breadth.up_ratio.toFixed(1)}%`, "flat"],
    ["涨停", breadth?.limit_up, "up"],
    ["炸板", breadth?.broken, "flat"],
    ["跌停", breadth?.limit_down, "down"],
    ["炸板率", breadth?.broken_rate == null ? null : `${breadth.broken_rate.toFixed(1)}%`, "flat"],
  ] as const

  const cards = items.length
    ? items
    : Array.from({ length: 5 }, (_, index) => ({
        symbol: String(index),
        name: "指数",
        price: null,
        pct: null,
        change: null,
        spark: [],
      }))

  return (
    <section className="mt-1">
      {error && <p className="mb-1 rounded-md border border-up/40 bg-up/10 px-2 py-1 text-[12px] text-up">{error}</p>}
      <div
        className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md border border-line bg-panel px-2 py-1"
        title={breadth?.note || ""}
      >
        {cards.map((item, index) => {
          const up = (item.pct ?? 0) >= 0
          return (
            <div key={item.symbol} className="flex min-w-0 items-center gap-1.5">
              {index > 0 && <span className="mr-1 hidden h-4 w-px shrink-0 bg-line/80 sm:block" aria-hidden="true" />}
              <div className="min-w-0 leading-none">
                <div className="truncate text-[10px] text-muted">{item.name}</div>
                <div className="mt-0.5 flex items-baseline gap-1.5">
                  <span className={`num text-[13px] font-medium ${toneClass(item.pct)}`}>
                    {item.price == null ? "—" : item.price.toFixed(2)}
                  </span>
                  <span className={`num text-[11px] ${toneClass(item.pct)}`}>{pct(item.pct)}</span>
                  <span className={`num hidden text-[10px] text-muted xl:inline`}>{signed(item.change)}</span>
                </div>
              </div>
              <div className="hidden w-12 shrink-0 sm:block">
                <Sparkline
                  points={item.spark || []}
                  up={up && (item.pct ?? 0) !== 0 ? (item.pct ?? 0) > 0 : up}
                  className="h-4 w-full"
                />
              </div>
            </div>
          )
        })}

        <span className="hidden h-4 w-px shrink-0 bg-line md:block" aria-hidden="true" />

        {breadthCells.map(([label, value, tone]) => (
          <span key={label} className="shrink-0 text-[11px] leading-none">
            <span className="text-muted">{label}</span>
            <span className={`num ml-1 ${tone === "up" ? "text-up" : tone === "down" ? "text-down" : "text-paper"}`}>
              {value == null ? "—" : typeof value === "number" ? num(value, 0) : value}
            </span>
          </span>
        ))}
        {breadthError && <span className="text-[11px] text-up">{breadthError}</span>}

        <span className="hidden h-4 w-px shrink-0 bg-line lg:block" aria-hidden="true" />

        {globalError && <span className="text-[11px] text-muted">{globalError}</span>}
        {!globalError && globalItems.length === 0 && <span className="text-[11px] text-muted">外围加载中</span>}
        {globalItems.map((item) => (
          <span key={item.symbol} className="shrink-0 text-[11px] leading-none text-muted">
            {item.name}
            <span className={`num ml-1 ${toneClass(item.pct)}`}>{pct(item.pct)}</span>
          </span>
        ))}
      </div>
    </section>
  )
}
