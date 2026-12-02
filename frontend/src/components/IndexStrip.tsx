import type { Breadth, GlobalQuote, IndexCard } from "../types"
import { num, pct, toneClass } from "../format"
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
  const upCount = breadth?.up
  const downCount = breadth?.down
  const flatCount = breadth?.flat
  const upRatio = breadth?.up_ratio == null ? null : `${Math.round(breadth.up_ratio)}%`
  const limitUp = breadth?.limit_up
  const broken = breadth?.broken
  const limitDown = breadth?.limit_down
  const brokenRate = breadth?.broken_rate == null ? null : `${breadth.broken_rate.toFixed(1)}%`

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
        className="flex flex-col gap-1 rounded-md border border-line bg-panel px-2 py-1 xl:flex-row xl:items-center xl:gap-3"
        title={breadth?.note || ""}
      >
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2.5 gap-y-1">
          {cards.map((item, index) => {
            const up = (item.pct ?? 0) >= 0
            return (
              <div key={item.symbol} className="flex min-w-0 items-center gap-1">
                {index > 0 && <span className="mr-1.5 hidden h-3.5 w-px shrink-0 bg-line/80 sm:block" aria-hidden="true" />}
                <div className="min-w-0 leading-none">
                  <div className="truncate text-[10px] text-muted">{item.name}</div>
                  <div className="mt-0.5 flex items-baseline gap-1">
                    <span className={`num text-[13px] font-medium ${toneClass(item.pct)}`}>
                      {item.price == null ? "—" : item.price.toFixed(2)}
                    </span>
                    <span className={`num text-[11px] ${toneClass(item.pct)}`}>{pct(item.pct)}</span>
                  </div>
                </div>
                <div className="hidden w-10 shrink-0 lg:block">
                  <Sparkline
                    points={item.spark || []}
                    up={up && (item.pct ?? 0) !== 0 ? (item.pct ?? 0) > 0 : up}
                    className="h-3.5 w-full"
                  />
                </div>
              </div>
            )
          })}
        </div>

        <div className="flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1 xl:justify-end">
          <div className="shrink-0 leading-none" aria-label="涨跌平与上涨比例">
            <div className="text-[10px] text-muted">涨/跌/平/上涨比例</div>
            <div className="num mt-0.5 text-[13px] font-medium">
              <span className="text-up">{upCount == null ? "—" : num(upCount, 0)}</span>
              <span className="text-muted">/</span>
              <span className="text-down">{downCount == null ? "—" : num(downCount, 0)}</span>
              <span className="text-muted">/</span>
              <span className="text-paper">{flatCount == null ? "—" : num(flatCount, 0)}</span>
              <span className="text-muted">/</span>
              <span className="text-up">{upRatio ?? "—"}</span>
            </div>
          </div>

          <div className="ml-3 shrink-0 leading-none sm:ml-4" aria-label="涨停炸板跌停">
            <div className="text-[10px] text-muted">涨停/炸板/跌停/炸板率</div>
            <div className="num mt-0.5 text-[13px] font-medium">
              <span className="text-up">{limitUp == null ? "—" : num(limitUp, 0)}</span>
              <span className="text-muted">/</span>
              <span className="text-[#6ec9d8]">{broken == null ? "—" : num(broken, 0)}</span>
              <span className="text-muted">/</span>
              <span className="text-down">{limitDown == null ? "—" : num(limitDown, 0)}</span>
              <span className="text-muted">/</span>
              <span className="text-gold">{brokenRate ?? "—"}</span>
            </div>
          </div>
          {breadthError && <span className="text-[11px] text-up">{breadthError}</span>}

          <span className="hidden h-3.5 w-px shrink-0 bg-line lg:block" aria-hidden="true" />

          {globalError && <span className="text-[11px] text-muted">{globalError}</span>}
          {!globalError && globalItems.length === 0 && <span className="text-[11px] text-muted">外围加载中</span>}
          {globalItems.map((item) => (
            <span key={item.symbol} className="shrink-0 text-[11px] leading-none text-muted">
              {item.name}
              <span className={`num ml-1 ${toneClass(item.pct)}`}>{pct(item.pct)}</span>
            </span>
          ))}
        </div>
      </div>
    </section>
  )
}
