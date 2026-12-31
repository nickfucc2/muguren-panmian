import { useEffect, useRef, useState } from "react"
import { api, EO_AUTH_LOST_EVENT } from "./api"
import { AuctionTable } from "./components/AuctionTable"
import { BoardTable } from "./components/BoardTable"
import { IndexStrip } from "./components/IndexStrip"
import { RhythmBar } from "./components/RhythmBar"
import { SidePanel } from "./components/SidePanel"
import { StockDrawer } from "./components/StockDrawer"
import { StockTable } from "./components/StockTable"
import { TopBar } from "./components/TopBar"
import type { AuctionList, Board, Breadth, FlowPlateRow, GlobalQuote, Indices, Rhythm, SearchHit, Selection, Session, Spec, StockList, Turnover } from "./types"
import { loadWatchlist, saveWatchlist } from "./watchlist"

function messageOf(err: unknown) {
  return err instanceof Error ? err.message : "加载失败"
}

export default function App() {
  const [session, setSession] = useState<Session | null>(null)
  const [indices, setIndices] = useState<Indices | null>(null)
  const [turnover, setTurnover] = useState<Turnover | null>(null)
  const [globals, setGlobals] = useState<GlobalQuote[]>([])
  const [breadth, setBreadth] = useState<Breadth | null>(null)
  const [boards, setBoards] = useState<Board[]>([])
  const [boardsLoading, setBoardsLoading] = useState(false)
  const [level2Parent, setLevel2Parent] = useState<Board | null>(null)
  const [level2Boards, setLevel2Boards] = useState<Board[]>([])
  const [level2Error, setLevel2Error] = useState("")
  const [level2Loading, setLevel2Loading] = useState(false)
  const [boardStats, setBoardStats] = useState<Record<string, StockList["summary"]>>({})
  const [kind, setKind] = useState<"industry" | "concept">("industry")
  const [selection, setSelection] = useState<Selection | null>(null)
  const [mode, setMode] = useState<"board" | "market" | "watch" | "strategy" | "auction">("board")
  const [marketNode, setMarketNode] = useState("hs_a")
  const [stockData, setStockData] = useState<StockList | null>(null)
  const [auctionData, setAuctionData] = useState<AuctionList | null>(null)
  const [auctionLoading, setAuctionLoading] = useState(false)
  const [auctionError, setAuctionError] = useState("")
  const [stars, setStars] = useState<string[]>(() => loadWatchlist())
  const [query, setQuery] = useState("")
  const [hits, setHits] = useState<SearchHit[]>([])
  const [drawer, setDrawer] = useState<{ code: string; name: string } | null>(null)
  const [spec, setSpec] = useState<Spec | null>(null)
  const [showSpec, setShowSpec] = useState(false)
  const [busy, setBusy] = useState(false)
  const [errors, setErrors] = useState({ indices: "", global: "", breadth: "", boards: "", stocks: "" })
  const [stockLoading, setStockLoading] = useState(false)
  const [focusCode, setFocusCode] = useState<string | null>(null)
  // 搜索个股后，左侧申万一级列表要定位并高亮的行业。右侧仍停在这只股票所属的板块。
  const [locateIndustry, setLocateIndustry] = useState<string | null>(null)
  const [locateSeq, setLocateSeq] = useState(0)
  const [rhythmMarch, setRhythmMarch] = useState<Rhythm["march"]>(null)
  const [strategyCount, setStrategyCount] = useState(0)
  const [previewAuthLost, setPreviewAuthLost] = useState(false)
  const isMarch = rhythmMarch === "进军"
  const globalsRef = useRef<GlobalQuote[]>([])
  globalsRef.current = globals
  const stockDataRef = useRef<StockList | null>(null)
  stockDataRef.current = stockData
  const listKey = useRef("")
  const boardsByKind = useRef<{ industry: Board[]; concept: Board[] }>({ industry: [], concept: [] })
  const indexEvery = session?.polls.indices
  const boardEvery = session?.polls.boards
  const stockEvery = session?.polls.stocks
  const heavyEvery = session?.polls.heavy
  const phase = session?.phase

  useEffect(() => {
    saveWatchlist(stars)
  }, [stars])

  useEffect(() => {
    const onLost = () => setPreviewAuthLost(true)
    window.addEventListener(EO_AUTH_LOST_EVENT, onLost)
    return () => window.removeEventListener(EO_AUTH_LOST_EVENT, onLost)
  }, [])

  useEffect(() => {
    let dead = false
    const pull = () => {
      api<Session>("/api/session")
        .then((res) => {
          if (!dead) setSession(res.data)
        })
        .catch(() => {})
    }
    pull()
    const timer = window.setInterval(pull, 20000)
    return () => {
      dead = true
      window.clearInterval(timer)
    }
  }, [])

  useEffect(() => {
    if (!indexEvery) return
    let dead = false
    let timer = 0
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 1500)
        return
      }
      setBusy(true)
      try {
        const res = await api<Indices>("/api/indices")
        if (!dead) {
          setIndices(res.data)
          setErrors((prev) => ({ ...prev, indices: "" }))
        }
      } catch (err) {
        if (!dead) setErrors((prev) => ({ ...prev, indices: messageOf(err) }))
      } finally {
        if (!dead) setBusy(false)
      }
      if (!dead) timer = window.setTimeout(run, indexEvery * 1000)
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [indexEvery, phase])

  useEffect(() => {
    if (!indexEvery) return
    let dead = false
    let timer = 0
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 1500)
        return
      }
      try {
        const res = await api<Turnover>("/api/turnover")
        if (!dead) setTurnover(res.data)
      } catch {
        // 成交额失败不影响指数条，保留上一次成功的值。
      }
      if (!dead) timer = window.setTimeout(run, indexEvery * 1000)
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [indexEvery, phase])

  useEffect(() => {
    if (!heavyEvery) return
    let dead = false
    let timer = 0
    // 美股在 A 股盘中休市不动，亚太低频参考即可：首屏稍晚拉取避免抢占核心通道，后续每 5 分钟刷新一次。
    const globalEveryMs = Math.max(heavyEvery, 300) * 1000
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 5000)
        return
      }
      try {
        const res = await api<{ items: GlobalQuote[] }>("/api/global")
        if (!dead) {
          if (res.data.items?.length) setGlobals(res.data.items)
          setErrors((prev) => ({ ...prev, global: "" }))
        }
      } catch (err) {
        // 外围多为旧数：已有旧照就继续展示，不刷红字 502。
        if (!dead && !globalsRef.current.length) {
          setErrors((prev) => ({ ...prev, global: `外围指数暂不可用：${messageOf(err)}` }))
        }
      }
      if (!dead) timer = window.setTimeout(run, globalEveryMs)
    }
    timer = window.setTimeout(run, globalsRef.current.length ? globalEveryMs : 1200)
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [heavyEvery, phase])

  useEffect(() => {
    if (!heavyEvery) return
    let dead = false
    let timer = 0
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 1500)
        return
      }
      try {
        const res = await api<Breadth>("/api/breadth")
        if (!dead) {
          setBreadth(res.data)
          setErrors((prev) => ({ ...prev, breadth: "" }))
        }
      } catch (err) {
        if (!dead) setErrors((prev) => ({ ...prev, breadth: messageOf(err) }))
      }
      if (!dead) timer = window.setTimeout(run, heavyEvery * 1000)
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [heavyEvery, phase])

  useEffect(() => {
    if (!boardEvery) return
    let dead = false
    let timer = 0
    let first = true
    let refills = 0
    const run = async () => {
      window.clearTimeout(timer)
      if (document.hidden) {
        timer = window.setTimeout(run, 1500)
        return
      }
      if (first && boardsByKind.current[kind].length === 0) setBoardsLoading(true)
      try {
        const res = await api<{ items: Board[]; source: string; pulse_ready?: boolean }>(`/api/boards?kind=${kind}`)
        if (!dead) {
          const items = res.data.items.filter((item) => item.kind === kind)
          boardsByKind.current[kind] = items
          setBoards(items)
          setErrors((prev) => ({ ...prev, boards: "" }))
          const partial = kind === "concept" && items.slice(0, 24).some((item) => item.pct != null && item.up == null)
          const pulseWait = res.data.pulse_ready === false
          if ((partial && refills < 4) || (pulseWait && refills < 40)) {
            refills += 1
            timer = window.setTimeout(run, pulseWait ? 4000 : 2500)
            return
          }
        }
      } catch (err) {
        if (!dead) setErrors((prev) => ({ ...prev, boards: messageOf(err) }))
      } finally {
        if (!dead) setBoardsLoading(false)
        first = false
      }
      if (!dead) timer = window.setTimeout(run, boardEvery * 1000)
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [kind, boardEvery, phase])

  const level2ParentId = level2Parent?.id
  useEffect(() => {
    if (!level2ParentId || kind !== "industry" || !boardEvery) return
    let dead = false
    let timer = 0
    const parentId = level2ParentId
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 1500)
        return
      }
      setLevel2Loading(true)
      try {
        const res = await api<{ items: Board[]; source: string }>(`/api/boards?kind=industry&parent=${parentId}`)
        if (!dead) {
          setLevel2Boards(res.data.items)
          setLevel2Error("")
        }
      } catch (err) {
        if (!dead) setLevel2Error(messageOf(err))
      } finally {
        if (!dead) setLevel2Loading(false)
      }
      if (!dead) timer = window.setTimeout(run, boardEvery * 1000)
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [level2ParentId, kind, boardEvery, phase])

  useEffect(() => {
    if (mode !== "board" || boards.length === 0) return
    if (boards.some((item) => item.kind !== kind)) return
    // 搜索或资金直达等钉住的选择不在左侧榜里，不要改回涨幅第一。
    if (selection?.pinned) return
    // 二级行不在一级榜里。不要因为选不中而改回涨幅第一的一级板块。
    if (level2Parent && kind === "industry") {
      if (selection?.id === level2Parent.id) return
      if (selection && level2Boards.some((item) => item.id === selection.id)) return
      return
    }
    if (selection && selection.kind === kind && boards.some((item) => item.id === selection.id)) return
    const first = boards[0]
    setSelection({ id: first.id, name: first.name, kind })
  }, [boards, kind, mode, selection, level2Parent, level2Boards])

  const boardId = selection?.id || ""
  const watchKey = mode === "watch" ? stars.join(",") : ""
  useEffect(() => {
    if (!stockEvery) return
    const requestKey = `${mode}|${boardId}|${marketNode}|${watchKey}`
    const switched = listKey.current !== requestKey
    listKey.current = requestKey
    if (mode === "auction") return
    if (mode === "board" && !boardId) return
    if (mode === "watch" && watchKey === "") {
      setStockData(null)
      setStockLoading(false)
      setErrors((prev) => ({ ...prev, stocks: "" }))
      return
    }
    if (mode === "strategy" && !isMarch) {
      setStrategyCount(0)
      setStockData({
        scope: "strategy",
        node: null,
        name: "进军半路",
        industry_pct: null,
        industry_note: null,
        leader_code: null,
        truncated: false,
        slice_note: rhythmMarch
          ? `当前全A为「${rhythmMarch}」，进军半路仅在「进军」状态触发，未发起请求。`
          : "正在确认全A节奏状态，仅在「进军」状态发起进军半路请求。",
        summary: { up: 0, down: 0, flat: 0, vs_open: null, limit_up: null, broken: null, limit_down: null, count: 0 },
        items: [],
        source: "",
      })
      setStockLoading(false)
      setErrors((prev) => ({ ...prev, stocks: "" }))
      return
    }
    let dead = false
    let timer = 0
    // 切板块时进入加载态，不沿用上一板块表，避免“闪一下旧数据”。
    if (switched) {
      setStockLoading(true)
      setErrors((prev) => ({ ...prev, stocks: "" }))
    }
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 1500)
        return
      }
      const path = mode === "watch"
        ? `/api/stocks?scope=codes&codes=${watchKey}${boardId ? `&node=${encodeURIComponent(boardId)}` : ""}`
        : mode === "market"
          ? `/api/stocks?scope=market&node=${marketNode}`
          : mode === "strategy"
            ? "/api/stocks?scope=strategy"
            : `/api/stocks?scope=board&node=${boardId}`
      let nextMs = stockEvery * 1000
      try {
        const res = await api<StockList>(path)
        if (!dead) {
          setStockData(res.data)
          setErrors((prev) => ({ ...prev, stocks: "" }))
          if (mode === "strategy") setStrategyCount((res.data.items || []).length)
          if (res.data.themes_pending) nextMs = Math.min(nextMs, 2200)
        }
      } catch (err) {
        if (!dead) {
          const current = stockDataRef.current
          const keep =
            current && (
              (mode === "board" && current.scope === "board" && current.node === boardId) ||
              (mode === "market" && current.scope === "market" && current.node === marketNode) ||
              (mode === "watch" && current.scope === "codes") ||
              (mode === "strategy" && current.scope === "strategy")
            )
          // 当前板块已有成功数据就保留；首次失败才提示错误。
          if (!keep) setErrors((prev) => ({ ...prev, stocks: messageOf(err) }))
        }
      } finally {
        if (!dead) setStockLoading(false)
      }
      if (!dead) timer = window.setTimeout(run, nextMs)
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [mode, boardId, marketNode, watchKey, stockEvery, phase, isMarch, rhythmMarch])

  // 进军半路角标：仅在全A「进军」状态刷新数量，非进军直接归零不发请求
  useEffect(() => {
    if (!isMarch) {
      setStrategyCount(0)
      return
    }
    if (!stockEvery || mode === "strategy") return
    let dead = false
    let timer = 0
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 2500)
        return
      }
      try {
        const res = await api<StockList>("/api/stocks?scope=strategy")
        if (!dead) setStrategyCount((res.data.items || []).length)
      } catch {
        // 保留上次数量，避免接口抖动把角标清空成空白
      }
      if (!dead) timer = window.setTimeout(run, Math.max(stockEvery, 20) * 1000)
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [stockEvery, phase, isMarch, mode])

  // 竞价选股：仅点开该标签页时按需请求，平时零后台轮询；若题材聚簇后台补齐中则 2.2s 快速补拉
  useEffect(() => {
    if (mode !== "auction" || !stockEvery) return
    let dead = false
    let timer = 0
    let refills = 0
    setAuctionLoading(true)
    setAuctionError("")
    const run = async () => {
      if (document.hidden) {
        timer = window.setTimeout(run, 1500)
        return
      }
      let nextMs = (phase === "auction" ? 5 : phase === "morning" || phase === "afternoon" ? Math.max(stockEvery, 20) : Math.max(heavyEvery || 60, 60)) * 1000
      try {
        const res = await api<AuctionList>("/api/auction")
        if (!dead) {
          setAuctionData(res.data)
          setAuctionError("")
          if (res.data.themes_pending && refills < 6) {
            refills += 1
            nextMs = 2200
          }
        }
      } catch (err) {
        if (!dead) setAuctionError(messageOf(err))
      } finally {
        if (!dead) setAuctionLoading(false)
      }
      if (!dead) timer = window.setTimeout(run, nextMs)
    }
    run()
    return () => {
      dead = true
      window.clearTimeout(timer)
    }
  }, [mode, stockEvery, heavyEvery, phase])

  useEffect(() => {
    const text = query.trim()
    if (!text) {
      setHits([])
      return
    }
    const timer = window.setTimeout(() => {
      api<{ items: SearchHit[] }>(`/api/search?q=${encodeURIComponent(text)}`)
        .then((res) => setHits(res.data.items))
        .catch(() => setHits([]))
    }, 220)
    return () => window.clearTimeout(timer)
  }, [query])

  useEffect(() => {
    if (!showSpec || spec) return
    api<Spec>("/api/score/spec").then((res) => setSpec(res.data)).catch(() => {})
  }, [showSpec, spec])

  function toggleStar(code: string) {
    setStars((prev) => (prev.includes(code) ? prev.filter((item) => item !== code) : [code, ...prev]))
  }

  function addStars(codes: string[]) {
    const clean = codes.filter((c) => /^\d{6}$/.test(c))
    if (!clean.length) return
    setStars((prev) => {
      const next = [...prev]
      for (let i = clean.length - 1; i >= 0; i -= 1) {
        if (!next.includes(clean[i])) next.unshift(clean[i])
      }
      return next
    })
  }

  function replaceStars(codes: string[]) {
    const seen = new Set<string>()
    const next: string[] = []
    for (const c of codes) {
      if (/^\d{6}$/.test(c) && !seen.has(c)) {
        seen.add(c)
        next.push(c)
      }
    }
    setStars(next)
  }

  const listMatches = Boolean(
    stockData && (
      (mode === "board" && stockData.scope === "board" && stockData.node === selection?.id) ||
      (mode === "market" && stockData.scope === "market" && stockData.node === marketNode) ||
      (mode === "watch" && stockData.scope === "codes") ||
      (mode === "strategy" && stockData.scope === "strategy")
    ),
  )
  // 只展示匹配当前选择的数据，避免切概念时闪一下旧板块，再被 502 清空。
  const visibleStocks = listMatches ? stockData : null
  const stocksPending = Boolean(stockLoading && !listMatches)

  useEffect(() => {
    if (visibleStocks?.scope === "board" && visibleStocks.node && visibleStocks.summary) {
      const node = visibleStocks.node
      const summary = visibleStocks.summary
      setBoardStats((prev) => ({ ...prev, [node]: summary }))
    }
  }, [visibleStocks])

  const baseBoards = level2Parent && kind === "industry" ? level2Boards : boards
  const shownBoards = baseBoards.map((board) => {
    const summary = board.id ? boardStats[board.id] : undefined
    if (!summary) return board
    return {
      ...board,
      up: summary.up,
      down: summary.down,
      flat: summary.flat,
      vs_open: summary.vs_open,
      limit_up: summary.limit_up,
      broken: summary.broken,
      limit_down: summary.limit_down,
      count: summary.count || board.count,
    }
  })

  // 搜索个股或从资金直达概念后，右侧板块可能不在左侧当前榜里；若已定位申万一级，则左侧高亮对应一级。
  const leftSelectedId = mode !== "board"
    ? null
    : selection && shownBoards.some((board) => board.id === selection.id)
      ? selection.id
      : locateIndustry && kind === "industry" && !level2Parent && shownBoards.some((board) => board.id === locateIndustry)
        ? locateIndustry
        : selection?.id || null

  const openedInBoard = Boolean(
    drawer && mode === "board" && visibleStocks?.items.some((row) => row.code === drawer.code),
  )
  const drawerRow = drawer ? visibleStocks?.items.find((row) => row.code === drawer.code) : undefined
  const drawerLeader = openedInBoard && visibleStocks?.leader_code
    ? visibleStocks.leader_code === drawer?.code
    : mode === "watch" || mode === "market"
      ? drawerRow?.compare_leader ?? null
      : null
  const drawerIndustryPct = openedInBoard
    ? visibleStocks?.industry_pct ?? null
    : mode === "watch" || mode === "market"
      ? drawerRow?.compare_pct ?? null
      : null
  const drawerIndustryName = openedInBoard
    ? selection?.name || ""
    : mode === "watch" || mode === "market"
      ? drawerRow?.compare_board || ""
      : ""

  return (
    <div className="min-h-screen">
      {previewAuthLost && (
        <div className="border-b border-up/50 bg-up/15 px-3 py-2 text-[13px] text-up">
          预览链接鉴权失效（401）。请回 EdgeOne 控制台点「预览」，用带 <span className="num">eo_token</span>{" "}
          的完整新链接打开（约 3 小时有效）。
        </div>
      )}
      <TopBar
        session={session}
        quoteTime={indices?.quote_time || null}
        quoteDate={indices?.quote_date || null}
        busy={busy}
        query={query}
        hits={hits}
        onQuery={setQuery}
        onPick={(hit) => {
          setQuery("")
          setHits([])
          if (hit.type === "stock") {
            if (hit.board_id && hit.board_name) {
              setMode("board")
              setKind("industry")
              // 左边回到申万一级列表（原来停在某个二级列表或概念列表也一样），定位到该股所属一级。
              if (kind !== "industry" && boardsByKind.current.industry.length) {
                setBoards(boardsByKind.current.industry)
              }
              setLevel2Parent(null)
              setLevel2Boards([])
              setLevel2Error("")
              const level1 = hit.parent_id && hit.parent_id.startsWith("sw1_")
                ? hit.parent_id
                : hit.board_id.startsWith("sw1_")
                  ? hit.board_id
                  : null
              setLocateIndustry(level1)
              if (level1) setLocateSeq((seq) => seq + 1)
              setSelection({
                id: hit.board_id,
                name: hit.board_name,
                kind: hit.board_kind === "concept" ? "concept" : "industry",
                pinned: true,
              })
              setFocusCode(hit.code)
              setDrawer(null)
              return
            }
            setFocusCode(null)
            setDrawer({ code: hit.code, name: hit.name })
            return
          }
          setFocusCode(null)
          setLocateIndustry(null)
          setMode("board")
          setKind(hit.kind)
          setLevel2Error("")
          // 搜到申万二级时，带上一级父板块，方便左侧停在二级列表
          if (hit.kind === "industry" && hit.id.startsWith("sw2_") && hit.parent_id) {
            setLevel2Parent({
              id: hit.parent_id,
              name: hit.parent_name || hit.parent_id,
              kind: "industry",
              count: null,
              pct: null,
              amount: null,
              leader_code: null,
              leader_name: null,
              leader_pct: null,
              up: null,
              down: null,
              flat: null,
              speed: null,
              vs_open: null,
              limit_up: null,
              broken: null,
              limit_down: null,
            })
            setLevel2Boards([])
          } else {
            setLevel2Parent(null)
            setLevel2Boards([])
          }
          setSelection({ id: hit.id, name: hit.name, kind: hit.kind, pinned: true })
        }}
      />
      <main className="min-w-0 w-full px-2 pb-1.5">
        <IndexStrip
          items={indices?.items || []}
          error={errors.indices}
          turnover={turnover}
          globalItems={globals}
          globalError={errors.global}
          breadth={breadth}
          breadthError={errors.breadth}
        />
        <RhythmBar session={session} onRhythm={(r) => setRhythmMarch(r.march)} />
        <div className="mt-1 grid min-w-0 grid-cols-1 gap-1.5 xl:h-[calc(100vh-9.15rem)] xl:grid-cols-[minmax(400px,0.82fr)_minmax(0,1.28fr)] xl:[grid-template-rows:minmax(0,0.92fr)_minmax(0,1.08fr)]">
          <div className="order-1 flex h-[38svh] min-h-[240px] min-w-0 flex-col xl:col-start-1 xl:row-start-1 xl:h-full xl:min-h-0">
          <BoardTable
            kind={kind}
            items={shownBoards}
            selectedId={leftSelectedId}
            locateId={mode === "board" && kind === "industry" && !level2Parent ? locateIndustry : null}
            locateSeq={locateSeq}
            error={level2Parent && kind === "industry" ? level2Error : errors.boards}
            source={(level2Parent && kind === "industry" ? level2Boards[0]?.source : boards[0]?.source) || ""}
            drillParent={level2Parent && kind === "industry" ? level2Parent.name : null}
            loading={(boardsLoading && boards.length === 0) || (level2Loading && kind === "industry" && Boolean(level2Parent))}
            onKind={(next) => {
              if (next === kind && !(level2Parent && kind === "industry")) return
              setLocateIndustry(null)
              setKind(next)
              const cached = boardsByKind.current[next]
              setBoards(cached)
              setBoardsLoading(cached.length === 0)
              setLevel2Parent(null)
              setLevel2Boards([])
              setLevel2Error("")
              setSelection(null)
              setMode("board")
              setErrors((prev) => ({ ...prev, boards: "" }))
            }}
            onDrill={(board) => {
              setLocateIndustry(null)
              setKind("industry")
              setMode("board")
              setLevel2Parent(board)
              setLevel2Boards([])
              setLevel2Error("")
              setSelection({ id: board.id, name: board.name, kind: "industry" })
            }}
            onBack={() => {
              setLocateIndustry(null)
              if (level2Parent) {
                setSelection({ id: level2Parent.id, name: level2Parent.name, kind: "industry" })
              }
              setLevel2Parent(null)
              setLevel2Boards([])
              setLevel2Error("")
            }}
            onSelect={(board) => {
              setLocateIndustry(null)
              setFocusCode(null)
              setMode("board")
              setKind(board.kind)
              setSelection({ id: board.id, name: board.name, kind: board.kind })
            }}
          />
          </div>
          <div className="order-2 flex h-[64svh] min-h-[420px] min-w-0 flex-col xl:col-start-2 xl:row-span-2 xl:row-start-1 xl:h-full xl:min-h-0">
        {selection?.pinned && mode === "board" && !boards.some((board) => board.id === selection.id) && !level2Boards.some((board) => board.id === selection.id) && (
          <div className="mb-1 flex flex-wrap items-center gap-2 text-[12px] text-muted">
            <span>
              {selection.id.startsWith("cls")
                ? `当前是财联社资金板块「${selection.name}」，不在左侧申万/同花顺榜里。`
                : `当前是搜索到的板块「${selection.name}」，不在左侧榜单里。`}
            </span>
          </div>
        )}
        <div className="flex min-h-0 flex-1 flex-col">
        {mode === "auction" ? (
          <AuctionTable
            list={auctionData}
            error={auctionError}
            loading={auctionLoading}
            stars={stars}
            strategyCount={strategyCount}
            onMode={setMode}
            onOpen={(code, name) => setDrawer({ code, name })}
            onToggleStar={toggleStar}
            onAddStars={addStars}
            onSelectTheme={(id, name) => {
              setFocusCode(null)
              setMode("board")
              setLevel2Parent(null)
              setLevel2Boards([])
              setLevel2Error("")
              if (kind !== "concept") {
                setKind("concept")
                const cached = boardsByKind.current.concept
                setBoards(cached)
                setBoardsLoading(cached.length === 0)
                setErrors((prev) => ({ ...prev, boards: "" }))
              }
              setSelection({ id, name, kind: "concept" })
            }}
          />
        ) : (
        <StockTable
          key={`${mode}|${mode === "market" ? marketNode : mode === "strategy" ? "strategy" : selection?.id || "watch"}`}
          mode={mode}
          list={visibleStocks}
          error={errors.stocks}
          loading={stockLoading}
          boardName={
            mode === "market"
              ? visibleStocks?.name || "全市场"
              : mode === "strategy"
                ? visibleStocks?.name || "进军半路"
              : mode === "watch"
                ? "自选"
              : stocksPending
                ? `${selection?.name || "板块"}（加载中）`
                : selection?.name || visibleStocks?.name || ""
          }
          stars={stars}
          strategyCount={strategyCount}
          marketNode={marketNode}
          onMarket={(node) => {
            setMode("market")
            setMarketNode(node)
          }}
          onMode={setMode}
          onOpen={(code, name) => setDrawer({ code, name })}
          onToggleStar={toggleStar}
          onAddStars={addStars}
          onReplaceStars={replaceStars}
          onExplain={() => setShowSpec(true)}
          onSelectTheme={(id, name) => {
            setFocusCode(null)
            setMode("board")
            setLevel2Parent(null)
            setLevel2Boards([])
            setLevel2Error("")
            if (kind !== "concept") {
              setKind("concept")
              const cached = boardsByKind.current.concept
              setBoards(cached)
              setBoardsLoading(cached.length === 0)
              setErrors((prev) => ({ ...prev, boards: "" }))
            }
            setSelection({ id, name, kind: "concept" })
          }}
          focusCode={focusCode}
          onFocused={(code) => setFocusCode((current) => (current === code ? null : current))}
        />
        )}
        </div>
          </div>
          <div className="order-3 flex h-[42svh] min-h-[240px] min-w-0 flex-col xl:col-start-1 xl:row-start-2 xl:h-full xl:min-h-0">
          <SidePanel
            session={session}
            board={selection ? { id: selection.id, name: selection.name } : null}
            onOpen={(code, name) => setDrawer({ code, name })}
            onSelectBoard={(targetId, targetName, targetKind) => {
              setFocusCode(null)
              setMode("board")
              setLevel2Parent(null)
              setLevel2Boards([])
              setLevel2Error("")
              if (targetKind === "industry" && targetId.startsWith("sw1_")) {
                if (kind !== "industry") {
                  setKind("industry")
                  const cached = boardsByKind.current.industry
                  setBoards(cached)
                  setBoardsLoading(cached.length === 0)
                  setErrors((prev) => ({ ...prev, boards: "" }))
                }
                setLocateIndustry(targetId)
                setLocateSeq((seq) => seq + 1)
                setSelection({ id: targetId, name: targetName, kind: "industry", pinned: true })
                return
              }
              setLocateIndustry(null)
              if (kind !== "concept") {
                setKind("concept")
                const cached = boardsByKind.current.concept
                setBoards(cached)
                setBoardsLoading(cached.length === 0)
                setErrors((prev) => ({ ...prev, boards: "" }))
              }
              setSelection({ id: targetId, name: targetName, kind: "concept", pinned: true })
            }}
            onSelectFlowBoard={(row: FlowPlateRow) => {
              const norm = (text: string) => text.replace(/\s+/g, "").toUpperCase()
              const stripSuffix = (text: string) => norm(text).replace(/(?:概念股?|板块)$/, "") || norm(text)

              let targetId = row.board_id || row.code
              let targetKind: "industry" | "concept" = row.board_kind === "concept" ? "concept" : "industry"
              let targetName = row.board_name || row.name

              // If backend fell back to cls*, also check already-loaded frontend board lists for a match.
              if (targetId.startsWith("cls")) {
                const pool = targetKind === "industry" ? boardsByKind.current.industry : boardsByKind.current.concept
                const key = norm(row.name)
                const stripped = stripSuffix(row.name)
                const hit =
                  pool.find((item) => norm(item.name) === key) ||
                  (targetKind === "concept" ? pool.find((item) => stripSuffix(item.name) === stripped) : undefined)
                if (hit) {
                  targetId = hit.id
                  targetName = hit.name
                  targetKind = hit.kind
                }
              }

              setFocusCode(null)
              setMode("board")
              setLevel2Parent(null)
              setLevel2Boards([])
              setLevel2Error("")

              if (targetId.startsWith("sw1_")) {
                if (kind !== "industry") {
                  setKind("industry")
                  const cached = boardsByKind.current.industry
                  setBoards(cached)
                  setBoardsLoading(cached.length === 0)
                  setErrors((prev) => ({ ...prev, boards: "" }))
                }
                setLocateIndustry(targetId)
                setLocateSeq((seq) => seq + 1)
                setSelection({ id: targetId, name: targetName, kind: "industry", pinned: true })
                return
              }

              if (targetId.startsWith("ths_")) {
                setLocateIndustry(null)
                if (kind !== "concept") {
                  setKind("concept")
                  const cached = boardsByKind.current.concept
                  setBoards(cached)
                  setBoardsLoading(cached.length === 0)
                  setErrors((prev) => ({ ...prev, boards: "" }))
                }
                setSelection({ id: targetId, name: targetName, kind: "concept", pinned: true })
                return
              }

              setLocateIndustry(null)
              setSelection({ id: targetId, name: targetName, kind: targetKind, pinned: true })
            }}
          />
          </div>
        </div>
        <p className="mt-1.5 text-center text-[11px] text-muted">红涨绿跌。行情仅供复盘，不构成投资建议。</p>
      </main>
      {drawer && (
        <StockDrawer
          key={drawer.code}
          code={drawer.code}
          name={drawer.name}
          industryPct={drawerIndustryPct}
          leader={drawerLeader}
          industryName={drawerIndustryName}
          starred={stars.includes(drawer.code)}
          onToggle={() => toggleStar(drawer.code)}
          onClose={() => setDrawer(null)}
        />
      )}
      {showSpec && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={() => setShowSpec(false)}>
          <div role="dialog" aria-modal="true" aria-label="适配度说明" className="max-h-[80vh] w-full max-w-2xl overflow-auto rounded-xl border border-line bg-ink p-5" onClick={(event) => event.stopPropagation()}>
            <div className="flex items-center justify-between">
              <h2 className="text-lg">适配度说明</h2>
              <button type="button" className="rounded-md border border-line px-2 py-1 text-sm" onClick={() => setShowSpec(false)}>关闭</button>
            </div>
            {!spec && <p className="mt-3 text-sm text-muted">说明加载中</p>}
            {spec?.sections.map((section) => (
              <section key={section.title} className="mt-4">
                <h3 className="text-sm text-gold">{section.title}</h3>
                <p className="mt-1 text-sm leading-6 text-paper/90">{section.body}</p>
              </section>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
