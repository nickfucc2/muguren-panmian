import type { GlobalQuote, IndexCard } from "../types"
import { pct, signed, toneClass } from "../format"
import { Sparkline } from "./Sparkline"

export function IndexStrip({
  items,
  error,
  globalItems,
  globalError,
}: {
  items: IndexCard[]
  error: string
  globalItems: GlobalQuote[]
  globalError: string
}) {
  return (
    <section className="mt-3">
      {error && <p className="mb-2 rounded-lg border border-up/40 bg-up/10 px-3 py-2 text-sm text-up">{error}</p>}
      <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-5">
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
            <article key={item.symbol} className="rounded-xl border border-line bg-panel px-3 py-2">
              <div className="text-[12px] text-muted">{item.name}</div>
              <div className={`num mt-0.5 text-xl font-medium ${toneClass(item.pct)}`}>{item.price == null ? "—" : item.price.toFixed(2)}</div>
              <div className={`num text-[12px] ${toneClass(item.pct)}`}>
                {pct(item.pct)} <span className="ml-1">{signed(item.change)}</span>
              </div>
              <Sparkline points={item.spark || []} up={up && (item.pct ?? 0) !== 0 ? (item.pct ?? 0) > 0 : up} />
            </article>
          )
        })}
      </div>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 px-1 text-[12px] text-muted">
        {globalError && <span>{globalError}</span>}
        {!globalError && globalItems.length === 0 && <span>外围指数加载中</span>}
        {globalItems.map((item) => (
          <span key={item.symbol}>
            {item.name}
            <span className={`num ml-1 ${toneClass(item.pct)}`}>{pct(item.pct)}</span>
            {item.quote_date && <span className="num ml-1 text-muted">{item.quote_date.slice(5)}</span>}
          </span>
        ))}
      </div>
    </section>
  )
}
