export interface Session {
  phase: string
  label: string
  active: boolean
  recap_ready: boolean
  polls: { indices: number; boards: number; stocks: number; heavy: number }
  now: string
  tz: string
}

export interface AdaptPart {
  id: string
  label: string
  earned: number
  max: number
  note: string
}

export interface Adapt {
  score: number | null
  coverage: number
  parts: AdaptPart[]
  groups: { id: string; label: string; earned: number; max: number }[]
  penalties: { id: string; label: string; points: number; note: string }[]
  missing: string[]
  version: string
}

export interface IndexCard {
  symbol: string
  name: string
  price: number | null
  pct: number | null
  change: number | null
  spark: number[]
  quote_time?: string | null
  quote_date?: string | null
}

export interface Indices {
  items: IndexCard[]
  quote_time: string | null
  quote_date: string | null
  session: string
}

export interface GlobalQuote {
  symbol: string
  name: string
  price: number | null
  pct: number | null
  change: number | null
  quote_time?: string | null
  quote_date?: string | null
}

export interface Breadth {
  up: number | null
  down: number | null
  flat: number | null
  up_ratio: number | null
  limit_up: number | null
  broken: number | null
  limit_down: number | null
  broken_rate: number | null
  quote_date: string | null
  errors: string[]
  note: string
}

export interface Board {
  id: string
  name: string
  kind: "industry" | "concept"
  count: number | null
  pct: number | null
  amount: number | null
  leader_code: string | null
  leader_name: string | null
  leader_pct: number | null
  up: number | null
  down: number | null
  flat: number | null
  speed: number | null
  vs_open: number | null
  limit_up: number | null
  broken: number | null
  limit_down: number | null
  pinyin?: string
  initials?: string
  source?: string
  level?: number | null
  parent_id?: string | null
  parent_name?: string | null
  net?: number | null
  net_ratio?: number | null
}

export interface Stock {
  code: string
  name: string
  price: number | null
  pct: number | null
  change: number | null
  speed: number | null
  turnover: number | null
  volume_ratio: number | null
  amplitude: number | null
  float_mv: number | null
  amount: number | null
  amount_rank: number | null
  limit_text: string | null
  industry_name: string
  industry_id?: string
  market: string
  st: boolean
  score: number | null
  adapt: Adapt
  compare_pct?: number | null
  compare_board?: string | null
  compare_leader?: boolean | null
  open: number | null
  high: number | null
  low: number | null
  prev_close: number | null
  time: string
  vs_open: number | null
}

export interface StockSummary {
  up: number
  down: number
  flat: number
  vs_open: number | null
  limit_up: number | null
  broken: number | null
  limit_down: number | null
  count: number
}

export interface StockList {
  scope: string
  node: string | null
  name: string
  industry_pct: number | null
  industry_note: string | null
  leader_code: string | null
  truncated: boolean
  slice_note: string
  summary: StockSummary
  items: Stock[]
  source: string
}

export interface Detail {
  quote: Stock
  concepts: { code: string; name: string; pct: number | null }[] | null
  concepts_error: string | null
  industry_name: string
  limit_text: string | null
  source: string
}

export interface LimitRow {
  code: string
  name: string
  price: number | null
  pct: number | null
  amount: number | null
  turnover: number | null
  boards: number | null
  first_time: string | null
  last_time: string | null
  seal: number | null
  broken: number | null
  industry: string
  industry_raw?: string
  market: string
  board_label?: string
  shape?: "yizi" | "t" | null
}

export interface WindStock {
  code: string
  name: string
  boards?: number | null
  board_label?: string
  first_time?: string | null
  pct?: number | null
  shape?: "yizi" | "t" | null
  broken?: number | null
}

export interface WindCard {
  name: string
  count: number
  max_boards?: number
  max_label?: string
  stocks: WindStock[]
}

export interface WindFocus {
  summary: {
    zt_count: number | null
    zb_count: number | null
    broken_rate: number | null
    promotion_rate: number | null
    promoted?: number | null
    yesterday_zt?: number | null
    auction_pct: number | null
  }
  cards: WindCard[]
  ladder: { key: string; label: string; count: number; stocks: LimitRow[] }[]
  note: string
}

export interface Rhythm {
  as_of: string
  phase: string
  march: "进军" | "撤军" | "震荡" | null
  new_high: boolean | null
  action: string | null
  blocked: boolean
  full_a: {
    code: string
    name: string
    price: number
    pct: number | null
    anchor_high: number
    anchor_low: number
    anchor_date: string
  }
  first_board: {
    code: string
    name: string
    price: number
    pct: number | null
    prior_high: number | null
    prior_high_date: string | null
    new_high: boolean | null
    missing_years: number[]
  }
  source: string
  note: string
}

export interface BoardLadder {
  node: string
  count: number
  member_count: number
  truncated: boolean
  ladder: Limits["ladder"]
  note: string
  source: string
}

export interface LimitReviewStock {
  code: string
  name: string
  boards?: number | null
  first_time?: string | null
  industry?: string | null
  pct?: number | null
}

export interface LimitReview {
  by_height: { key?: string; label?: string; count?: number; stocks: LimitReviewStock[] }[]
  by_industry: { name: string; count: number; stocks: LimitReviewStock[] }[]
  by_time: LimitReviewStock[]
}

export interface Limits {
  quote_date: string | null
  scope?: "market" | "board"
  node?: string | null
  scope_name?: string | null
  zt: LimitRow[]
  zb: LimitRow[]
  dt: LimitRow[]
  zt_total: number | null
  zb_total: number | null
  dt_total: number | null
  ladder: { key: string; label: string; count: number; stocks: LimitRow[] }[]
  wind?: WindFocus
  review?: LimitReview
  source: string
  note: string
}

export interface Flow {
  kind: string
  source: string
  items: Board[]
  note: string
}

export interface LhbRow {
  code: string
  name: string
  reason: string
  pct: number | null
  close: number | null
  net: number | null
  buy: number | null
  sell: number | null
  date: string
}

export interface Lhb {
  date: string
  items: LhbRow[]
  source: string
  empty: string
}

export interface Move {
  code: string
  name: string
  kind: string
  detail: string
  time: string
  live: boolean
  pct?: number | null
  strength?: number | null
}

export interface Unusual {
  mode: string
  scope?: "market" | "board"
  node?: string | null
  live: Move[]
  live_note: string
  scan: Move[]
  scan_note: string
  errors: string[]
}

export interface Recap {
  ready: boolean
  message?: string
  quote_date?: string
  title?: string
  text?: string
  breadth?: Breadth
  industries?: { name: string; pct: number | null; leader_name?: string | null }[]
  concepts?: { name: string; pct: number | null; leader_name?: string | null }[]
  ladder?: { label: string; count: number }[]
  review?: LimitReview
  source?: string
}

export interface Spec {
  version: string
  total_max: number
  sections: { title: string; body: string }[]
}

export type SearchHit =
  | { type: "board"; id: string; name: string; kind: "industry" | "concept"; path: string }
  | { type: "stock"; code: string; name: string; market: string; pinyin: string; quote_id: string }

export interface Selection {
  id: string
  name: string
  kind: "industry" | "concept"
  pinned?: boolean
}
