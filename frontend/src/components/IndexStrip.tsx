import type { ReactNode } from "react"
import type { Breadth, GlobalQuote, IndexCard, Turnover } from "../types"
import { num, pct, toneClass, turnoverAmountText, turnoverChangeText, turnoverChangeYi } from "../format"
import { Sparkline } from "./Sparkline"

const INDEX_ORDER = ["sh000001", "sz399001", "sz399006", "sh000688", "bj899050"]
const GLOBAL_ORDER = ["NDX", "DJIA", "HSI", "N225"]

function byOrder<T extends { symbol: string }>(items: T[], order: string[]): T[] {
  const ranked = order.flatMap((symbol) => items.filter((item) => item.symbol === symbol))
  const rest = items.filter((item) => !order.includes(item.symbol))
  return [...ranked, ...rest]
}

function Divider({ className = "" }: { className?: string }) {
  return <span className={`hidden h-3.5 w-px shrink-0 bg-line/80 sm:block ${className}`} aria-hidden="true" />
}

function Cell({
  label,
  children,
  title,
  aria,
  divider,
}: {
  label: string
  children: ReactNode
  title?: string
  aria: string
  divider?: boolean
}) {
  return (
    <div className="flex shrink-0 items-center" title={title || undefined}>
      {divider && <Divider className="mr-2" />}
      <div className="shrink-0 leading-none" aria-label={aria}>
        <div className="whitespace-nowrap text-[10px] text-muted">{label}</div>
        <div className="num mt-0.5 whitespace-nowrap text-[13.5px] font-medium">{children}</div>
      </div>
    </div>
  )
}

export function IndexStrip({
  items,
  error,
  turnover,
  globalItems,
  globalError,
  breadth,
  breadthError,
}: {
  items: IndexCard[]
  error: string
  turnover: Turnover | null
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
  const sealRateVal =
    breadth?.seal_rate != null
      ? breadth.seal_rate
      : breadth?.broken_rate != null
        ? 100 - breadth.broken_rate
        : null
  const sealRate = sealRateVal == null ? null : `${sealRateVal.toFixed(1)}%`
  const sealRateTone =
    sealRateVal == null ? "text-muted" : sealRateVal >= 75 ? "text-up" : sealRateVal < 60 ? "text-down" : "text-gold"
  const turnoverReady = turnover?.amount != null && turnover.change != null && turnover.amount > 0
  const turnoverYi = turnoverReady && turnover?.change != null ? turnoverChangeYi(turnover.change) : 0
  const turnoverTone = !turnoverReady || turnoverYi === 0 ? "text-paper" : turnoverYi > 0 ? "text-up" : "text-down"
  const turnoverTitle =
    turnover?.prev_date && turnover.compare_at
      ? `较 ${turnover.prev_date} ${turnover.compare_at}。${turnover.note || ""}`
      : turnover?.note || ""

  const cards = items.length
    ? byOrder(items, INDEX_ORDER)
    : Array.from({ length: 5 }, (_, index) => ({
        symbol: String(index),
        name: "指数",
        price: null,
        pct: null,
        change: null,
        spark: [] as number[],
      }))
  const globals = byOrder(globalItems, GLOBAL_ORDER)

  return (
    <section className="mt-1">
      {error && <p className="mb-1 rounded-md border border-up/40 bg-up/10 px-2 py-1 text-[12px] text-up">{error}</p>}
      <div
        className="flex w-full min-w-0 flex-wrap items-center justify-start gap-x-2.5 gap-y-1.5 rounded-md border border-line bg-panel px-2.5 py-1 xl:flex-nowrap xl:justify-between xl:gap-x-2"
        title={breadth?.note || ""}
      >
        <div className="flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1.5 xl:flex-nowrap">
          <Cell label="涨/跌/平/上涨" aria="涨跌平与上涨比例">
            <span className="text-up">{upCount == null ? "—" : num(upCount, 0)}</span>
            <span className="text-muted">/</span>
            <span className="text-down">{downCount == null ? "—" : num(downCount, 0)}</span>
            <span className="text-muted">/</span>
            <span className="text-paper">{flatCount == null ? "—" : num(flatCount, 0)}</span>
            <span className="text-muted">/</span>
            <span className="text-up">{upRatio ?? "—"}</span>
          </Cell>

          <Cell label="涨停/炸板/跌停/封板率" aria="涨停炸板跌停与封板率" divider>
            <span className="text-up">{limitUp == null ? "—" : num(limitUp, 0)}</span>
            <span className="text-muted">/</span>
            <span className="text-[#6ec9d8]">{broken == null ? "—" : num(broken, 0)}</span>
            <span className="text-muted">/</span>
            <span className="text-down">{limitDown == null ? "—" : num(limitDown, 0)}</span>
            <span className="text-muted">/</span>
            <span className={sealRateTone}>{sealRate ?? "—"}</span>
          </Cell>
          {breadthError && <span className="shrink-0 text-[11px] text-up">{breadthError}</span>}
        </div>

        <Cell label="两市成交额/较昨" aria="两市成交额较昨同期" title={turnoverTitle} divider>
          {turnoverReady ? (
            <>
              <span className="text-paper">{turnoverAmountText(turnover?.amount)}</span>
              <span className="text-muted">/</span>
              <span className={turnoverTone}>{turnoverChangeText(turnover?.change)}</span>
            </>
          ) : (
            <span className="text-paper">—</span>
          )}
        </Cell>

        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1.5 xl:flex-nowrap xl:gap-x-2.5">
          {cards.map((item) => {
            const up = (item.pct ?? 0) >= 0
            return (
              <div key={item.symbol} className="flex shrink-0 items-center gap-1">
                <Divider className="mr-1.5" />
                <div className="leading-none">
                  <div className="whitespace-nowrap text-[10px] text-muted">{item.name}</div>
                  <div className="mt-0.5 flex items-baseline gap-1 whitespace-nowrap">
                    <span className={`num text-[12.5px] font-medium ${toneClass(item.pct)}`}>
                      {item.price == null ? "—" : item.price.toFixed(2)}
                    </span>
                    <span className={`num text-[10.5px] ${toneClass(item.pct)}`}>{pct(item.pct)}</span>
                  </div>
                </div>
                <div className="hidden w-7 shrink-0 2xl:block 2xl:w-9">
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

        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1.5 xl:flex-nowrap xl:gap-x-2.5">
          {globalError && globals.length === 0 && <span className="shrink-0 text-[11px] text-muted">{globalError}</span>}
          {!globalError && globals.length === 0 && <span className="shrink-0 text-[11px] text-muted">外围加载中</span>}
          {globals.map((item) => (
            <div key={item.symbol} className="flex shrink-0 items-center">
              <Divider className="mr-1.5" />
              <div className="leading-none" aria-label={`${item.name} ${pct(item.pct)}`}>
                <div className="whitespace-nowrap text-[10px] text-muted">{item.name}</div>
                <div className={`num mt-0.5 whitespace-nowrap text-[12.5px] font-medium ${toneClass(item.pct)}`}>
                  {pct(item.pct)}
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}
