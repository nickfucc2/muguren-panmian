import { useState } from "react"
import { api } from "../api"
import type { Adapt } from "../types"

const breakdownCache = new Map<string, Adapt>()

function hasBreakdown(adapt: Adapt | null | undefined): boolean {
  return Boolean(adapt && Array.isArray(adapt.groups))
}

export function ScoreMark({
  adapt,
  code,
  scope,
  node,
  codes,
}: {
  adapt: Adapt | null | undefined
  code?: string
  scope?: string
  node?: string
  codes?: string
}) {
  const cacheKey = code && scope ? `${scope}|${node || ""}|${codes || ""}|${code}` : ""
  const [detail, setDetail] = useState<Adapt | null>(() => (cacheKey ? breakdownCache.get(cacheKey) || null : null))
  const [loading, setLoading] = useState(false)
  const shown = detail && detail.score === adapt?.score ? detail : adapt

  if (!adapt || adapt.score == null) {
    return <span className="text-muted">—</span>
  }
  const low = adapt.coverage < 0.45
  const groups = shown?.groups || []
  const penalties = shown?.penalties || []
  const missing = shown?.missing || []
  const ready = hasBreakdown(shown)

  async function loadBreakdown() {
    if (!code || !scope || ready || loading) return
    const cached = cacheKey ? breakdownCache.get(cacheKey) : undefined
    if (cached && cached.score === adapt?.score) {
      setDetail(cached)
      return
    }
    setLoading(true)
    try {
      const params = new URLSearchParams({ code, scope })
      if (node) params.set("node", node)
      if (codes) params.set("codes", codes)
      const res = await api<{ adapt: Adapt }>(`/api/adapt?${params.toString()}`)
      if (res.data.adapt) {
        if (cacheKey) breakdownCache.set(cacheKey, res.data.adapt)
        setDetail(res.data.adapt)
      }
    } catch {
      // 悬停失败时仍显示分数，明细留空。
    } finally {
      setLoading(false)
    }
  }

  return (
    <span
      className="group relative inline-flex"
      onMouseEnter={() => {
        void loadBreakdown()
      }}
      onFocus={() => {
        void loadBreakdown()
      }}
    >
      <button
        type="button"
        className={`num rounded px-1.5 py-0.5 text-[13px] font-medium ${low ? "text-gold/80" : "text-gold"} hover:bg-panel-2`}
      >
        {adapt.score.toFixed(1)}
      </button>
      <span className="pointer-events-none absolute bottom-full left-0 z-20 mb-1 hidden w-64 rounded-lg border border-line bg-ink p-2 text-left text-[11px] leading-5 text-paper shadow-xl group-hover:block group-focus-within:block">
        <span className="mb-1 block text-muted">依据 {Math.round((shown?.coverage ?? adapt.coverage) * 100)}% · {shown?.version || adapt.version}</span>
        {ready ? (
          <>
            {groups.map((group) => (
              <span key={group.id} className="flex justify-between gap-3">
                <span>{group.label}</span>
                <span className="num text-gold">{group.earned}/{group.max}</span>
              </span>
            ))}
            {penalties.length > 0 && (
              <span className="mt-1 block border-t border-line pt-1 text-down">
                {penalties.map((item) => `${item.label} −${item.points}`).join(" · ")}
              </span>
            )}
            {missing.length > 0 && (
              <span className="mt-1 block text-muted">未计入：{missing.join("、")}</span>
            )}
          </>
        ) : (
          <span className="block text-muted">{loading ? "明细加载中…" : "悬停加载明细"}</span>
        )}
      </span>
    </span>
  )
}
