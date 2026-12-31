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
  parts?: AdaptPart[]
  groups?: { id: string; label: string; earned: number; max: number }[]
  penalties?: { id: string; label: string; points: number; note: string }[]
  missing?: string[]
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

export interface Turnover {
  amount: number | null
  change: number | null
  prev_amount: number | null
  prev_date: string | null
  compare_at: string | null
  mode: "same_time" | "full_day" | "unavailable"
  symbols?: string[]
  as_of?: string | null
  note: string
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
  seal_rate?: number | null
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
  persist_5?: number | null
  ret_5?: number | null
  ret_5_rank?: number | null
  ret_5_total?: number | null
  amt_ratio?: number | null
  amt_ratio_at?: string | null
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
  limit_tag?: "涨停" | "炸板" | "回封" | null
  industry_name: string
  industry_id?: string
  theme_tags?: { id: string; name: string; pct: number | null; role: "relevant" | "hot" | "both" | "extra" }[]
  theme_others?: { name: string; pct: number | null }[]
  market: string
  st: boolean
  score: number | null
  adapt: Adapt
  compare_pct?: number | null
  compare_board?: string | null
  compare_leader?: boolean | null
  strategy_board_id?: string | null
  strategy_board_zt?: number | null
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

export interface StrategyMeta {
  march: string | null
  action: string | null
  active: boolean
  rules: {
    march: string
    min_board_zt: number
    ladder: string
    score_min: number
    pct_lo: number
    pct_hi: number
  }
  qualified_boards: { id: string; name: string; zt_n: number; heights: string[]; truncated?: boolean }[]
  reason: string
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
  strategy?: StrategyMeta
  themes_pending?: boolean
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
  sw1_id?: string
  sw1_name?: string
  theme_group?: string
  theme_board_id?: string
  theme_label?: string
  market: string
  days?: number | null
  count_in_days?: number | null
  board_label?: string | null
  reason?: string | null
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
  by_theme?: { name: string; count: number; board_id?: string; stocks: LimitReviewStock[] }[]
  by_industry: { name: string; count: number; board_id?: string; stocks: LimitReviewStock[] }[]
  by_time: LimitReviewStock[]
}

export interface Limits {
  quote_date: string | null
  zt: LimitRow[]
  zb: LimitRow[]
  dt: LimitRow[]
  zt_total: number | null
  zb_total: number | null
  dt_total: number | null
  ladder: { key: string; label: string; count: number; stocks: LimitRow[] }[]
  review?: LimitReview
  themes_pending?: boolean
  source: string
  note: string
}

export interface FlowLeader {
  code: string
  name: string
  pct: number | null
}

export interface FlowPlateRow {
  code: string
  name: string
  net: number
  net_yi: number
  pct: number | null
  up: number | null
  down: number | null
  limit_up: number | null
  limit_down: number | null
  leader: FlowLeader | null
  board_id?: string
  board_kind?: "industry" | "concept"
  board_name?: string
  board_source?: "sw" | "ths" | "cls"
}

export interface FlowSummary {
  total: number
  inflow_count: number
  outflow_count: number
  flat_count: number
  inflow_yi: number
  outflow_yi: number
  net_yi: number
}

export interface Flow {
  kind: "industry" | "concept" | string
  date: string
  updated_at?: string | null
  unit: string
  source: string
  note: string
  summary: FlowSummary
  inflow: FlowPlateRow[]
  outflow: FlowPlateRow[]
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

export interface HotConcept {
  name: string
  pct: number | null
  code?: string
}

export interface HotItem {
  rank: number | null
  code: string
  name: string
  pct?: number | null
  heat?: number | null
  hint?: string | null
  score?: number | null
  adapt?: Adapt | null
  note_kind?: "limit" | "concept" | ""
  reason?: string | null
  board_label?: string | null
  concepts?: HotConcept[]
}

export interface HotColumn {
  id: string
  name: string
  note: string
  items: HotItem[]
}

export interface HotMerged {
  code: string
  name: string
  pct?: number | null
  eastmoney?: number | null
  guba?: number | null
  ths?: number | null
  hit: number
  score?: number | null
  adapt?: Adapt | null
  note_kind?: "limit" | "concept" | ""
  reason?: string | null
  board_label?: string | null
  concepts?: HotConcept[]
}

export interface Hot {
  columns: HotColumn[]
  merged: HotMerged[]
  errors: string[]
  note: string
  node?: string | null
  notes_pending?: boolean
}

export interface Spec {
  version: string
  total_max: number
  sections: { title: string; body: string }[]
}

export type SearchHit =
  | {
      type: "board"
      id: string
      name: string
      kind: "industry" | "concept"
      path: string
      label?: string
      parent_id?: string | null
      parent_name?: string | null
    }
  | {
      type: "stock"
      code: string
      name: string
      market: string
      pinyin: string
      quote_id: string
      board_id?: string
      board_name?: string
      board_kind?: "industry" | "concept"
      board_path?: string
      parent_id?: string
      parent_name?: string
    }

export interface Selection {
  id: string
  name: string
  kind: "industry" | "concept"
  pinned?: boolean
}

export interface AuctionBreakdownItem {
  key: string
  label: string
  score: number
  max: number
  note: string
}

export type AuctionRole = "龙头" | "中军" | "前排"

export interface AuctionThemeMember {
  code: string
  name: string
  prev_board_label: string
  score: number | null
  open_pct: number | null
  pct: number | null
  role_reason: string
}

export interface AuctionThemeGroup {
  name: string
  board_id: string
  count: number
  qualified_count: number
  avg_score: number | null
  leaders: AuctionThemeMember[]
  core_army: AuctionThemeMember[]
  frontline: AuctionThemeMember[]
  codes: string[]
}

export interface AuctionRow {
  code: string
  name: string
  market: string
  st: boolean
  prev_kind: "zt" | "zb" | string
  prev_boards: number
  prev_ct?: number
  prev_board_label: string
  prev_reason: string
  price: number | null
  open: number | null
  open_pct: number | null
  pct: number | null
  auction_amount: number | null
  prev_amount: number | null
  prev_turnover?: number | null
  float_mv?: number | null
  vol_ratio: number | null
  auction_turnover: number | null
  unmatched_net: number | null
  unmatched_imbalance: number | null
  is_one_word: boolean
  veto: boolean
  score: number | null
  threshold: number
  qualified: boolean
  live_captured: boolean
  industry: string
  board_id: string
  theme_group?: string
  theme_board_id?: string
  role?: AuctionRole | null
  role_reason?: string
  tags: string[]
  breakdown: AuctionBreakdownItem[]
}

export interface AuctionList {
  trade_date: string
  prev_date: string
  phase: string
  march: "进军" | "震荡" | "撤军" | null
  action: string | null
  threshold: number
  live_captured: boolean
  is_preopen_watch: boolean
  qualified_count: number
  total_count: number
  one_word_count: number
  note: string
  items: AuctionRow[]
  theme_groups?: AuctionThemeGroup[]
  themes_pending?: boolean
  source: string
}
