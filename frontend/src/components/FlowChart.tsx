import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { createPortal } from "react-dom"
import { toneClass } from "../format"
import type { FlowSeries } from "../types"

const INFLOW_COLORS = [
  "#ef4d4d",
  "#f57c47",
  "#e8a849",
  "#f2cf66",
  "#df6c8b",
  "#ff9b73",
  "#c9624a",
  "#d7b15a",
  "#e07a7a",
  "#b87449",
]

const OUTFLOW_COLORS = [
  "#1fa971",
  "#33c9a6",
  "#3bb3c3",
  "#5da9e9",
  "#69cf82",
  "#4cc9b0",
  "#5b9bd5",
  "#7fd1ae",
  "#399e85",
  "#7cb7d9",
]

export type FlowSideFilter = "all" | "in" | "out"
type XAxisMode = "auto" | "zoom" | "full"

function yiText(value: number | null | undefined, withUnit = true): string {
  if (value == null || Number.isNaN(value)) return "—"
  const sign = value > 0 ? "+" : ""
  return `${sign}${value.toFixed(2)}${withUnit ? "亿" : ""}`
}

function tickText(value: number): string {
  if (Math.abs(value) < 0.005) return "0"
  const abs = Math.abs(value)
  const digits = abs >= 10 || Math.abs(value - Math.round(value)) < 0.01 ? 0 : 1
  const sign = value > 0 ? "+" : ""
  return `${sign}${value.toFixed(digits)}`
}

function niceStep(range: number, targetSteps: number): number {
  const rough = range / Math.max(targetSteps, 1)
  if (rough <= 0 || !Number.isFinite(rough)) return 1
  const power = Math.pow(10, Math.floor(Math.log10(rough)))
  const norm = rough / power
  const mult = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10
  return mult * power
}

function seriesDelta(item: FlowSeries): { delta: number; firstIndex: number; lastIndex: number } | null {
  let firstIndex = -1
  let lastIndex = -1
  for (let i = 0; i < item.values.length; i += 1) {
    if (item.values[i] != null) {
      if (firstIndex < 0) firstIndex = i
      lastIndex = i
    }
  }
  if (firstIndex < 0 || lastIndex <= firstIndex) return null
  const first = item.values[firstIndex]
  const last = item.values[lastIndex]
  if (first == null || last == null) return null
  return { delta: last - first, firstIndex, lastIndex }
}

function niceBounds(values: number[], expanded: boolean): { yMin: number; yMax: number; ticks: number[] } {
  if (!values.length) {
    return { yMin: -1, yMax: 1, ticks: [1, 0, -1] }
  }
  const rawMin = Math.min(0, ...values)
  const rawMax = Math.max(0, ...values)
  const span = rawMax - rawMin || 1
  const step = niceStep(span, expanded ? 4 : 3)
  const yMax = rawMax > 0 ? Math.ceil((rawMax + span * 0.04) / step) * step : 0
  const yMin = rawMin < 0 ? Math.floor((rawMin - span * 0.04) / step) * step : 0
  const finalMin = yMin === yMax ? -1 : yMin
  const finalMax = yMin === yMax ? 1 : yMax

  const ticks: number[] = []
  for (let v = finalMax; v > step * 0.25; v -= step) {
    ticks.push(Number(v.toFixed(4)))
    if (ticks.length > 6) break
  }
  ticks.push(0)
  for (let v = -step; v >= finalMin - step * 0.25; v -= step) {
    ticks.push(Number(v.toFixed(4)))
    if (ticks.length > 10) break
  }
  // Keep compact view crisp (at most 4 ticks including 0).
  if (!expanded && ticks.length > 4) {
    const compact: number[] = []
    if (finalMax > 0) compact.push(finalMax)
    compact.push(0)
    if (finalMin < 0) {
      if (finalMax === 0 && Math.abs(finalMin) >= step * 2) {
        compact.push(Number((finalMin / 2).toFixed(4)))
      }
      compact.push(finalMin)
    } else if (finalMax >= step * 2) {
      compact.splice(1, 0, Number((finalMax / 2).toFixed(4)))
    }
    return { yMin: finalMin, yMax: finalMax, ticks: compact }
  }
  return { yMin: finalMin, yMax: finalMax, ticks }
}

function FlowCanvas({
  slots,
  minutes,
  visibleSeries,
  colorMap,
  sideFilter,
  xMode,
  activeCode,
  pinnedCode,
  expanded,
  onHoverCode,
  onTogglePin,
}: {
  slots: string[]
  minutes: string[]
  visibleSeries: FlowSeries[]
  colorMap: Map<string, string>
  sideFilter: FlowSideFilter
  xMode: "zoom" | "full"
  activeCode: string | null
  pinnedCode: string | null
  expanded: boolean
  onHoverCode: (code: string | null) => void
  onTogglePin: (code: string) => void
}) {
  const wrapRef = useRef<HTMLDivElement | null>(null)
  const [boxWidth, setBoxWidth] = useState(expanded ? 860 : 420)
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)

  useEffect(() => {
    const el = wrapRef.current
    if (!el) return
    const update = () => {
      const w = Math.round(el.getBoundingClientRect().width)
      if (w > 120) setBoxWidth(w)
    }
    update()
    if (typeof ResizeObserver === "undefined") return
    const ro = new ResizeObserver(update)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const height = expanded ? 290 : 114
  const pad = { l: 42, r: expanded ? 92 : 12, t: 10, b: 18 }
  const width = Math.max(boxWidth, 240)
  const innerW = Math.max(width - pad.l - pad.r, 80)
  const innerH = Math.max(height - pad.t - pad.b, 50)

  const axis = xMode === "full" && slots.length > 0 ? slots : minutes
  const axisIndexMap = useMemo(() => {
    const map = new Map<string, number>()
    axis.forEach((stamp, i) => map.set(stamp, i))
    return map
  }, [axis])

  const allValues = useMemo(
    () => visibleSeries.flatMap((item) => item.values.filter((v): v is number => v != null)),
    [visibleSeries],
  )
  const { yMin, yMax, ticks } = useMemo(() => niceBounds(allValues, expanded), [allValues, expanded])
  const ySpan = yMax - yMin || 1

  const xOf = useCallback(
    (stamp: string) => {
      if (axis.length <= 1) return pad.l + innerW * 0.5
      const idx = axisIndexMap.get(stamp)
      const safe = idx == null ? 0 : idx
      return pad.l + (safe / (axis.length - 1)) * innerW
    },
    [axis.length, axisIndexMap, innerW, pad.l],
  )
  const yOf = useCallback(
    (value: number) => pad.t + ((yMax - value) / ySpan) * innerH,
    [innerH, pad.t, yMax, ySpan],
  )
  const zeroY = yOf(0)

  const minuteXs = useMemo(() => minutes.map((stamp) => xOf(stamp)), [minutes, xOf])

  const xLabels = useMemo(() => {
    if (xMode === "full" && slots.length > 0) {
      return ["09:30", "10:30", "11:30", "14:00", "15:00"].filter((label) => axisIndexMap.has(label))
    }
    if (minutes.length <= 1) return minutes
    const count = Math.min(expanded ? 6 : 4, minutes.length)
    const picked: string[] = []
    for (let i = 0; i < count; i += 1) {
      const idx = Math.round((i * (minutes.length - 1)) / (count - 1))
      const stamp = minutes[idx]
      if (stamp && !picked.includes(stamp)) picked.push(stamp)
    }
    return picked
  }, [xMode, slots.length, axisIndexMap, minutes, expanded])

  const featuredCodes = useMemo(() => {
    const perSide = sideFilter === "all" ? (expanded ? 4 : 3) : expanded ? 6 : 5
    const set = new Set<string>()
    let inCount = 0
    let outCount = 0
    for (const item of visibleSeries) {
      if (item.side === "in" && inCount < perSide) {
        set.add(item.code)
        inCount += 1
      } else if (item.side === "out" && outCount < perSide) {
        set.add(item.code)
        outCount += 1
      }
    }
    return set
  }, [visibleSeries, sideFilter, expanded])

  const orderedSeries = useMemo(() => {
    const rank = (item: FlowSeries) => {
      if (item.code === activeCode) return 3
      if (featuredCodes.has(item.code)) return 2
      return 1
    }
    return [...visibleSeries].sort((a, b) => rank(a) - rank(b))
  }, [visibleSeries, activeCode, featuredCodes])

  function segments(item: FlowSeries): string[] {
    const paths: string[] = []
    let current: string[] = []
    minutes.forEach((stamp, index) => {
      const value = item.values[index]
      if (value == null) {
        if (current.length) {
          paths.push(current.join(" "))
          current = []
        }
        return
      }
      current.push(`${current.length ? "L" : "M"}${xOf(stamp).toFixed(1)},${yOf(value).toFixed(1)}`)
    })
    if (current.length) paths.push(current.join(" "))
    return paths
  }

  const endLabels = useMemo(() => {
    if (!expanded || !minutes.length) return []
    const candidates: { code: string; name: string; color: string; x: number; y: number; active: boolean }[] = []
    for (const item of visibleSeries) {
      const isTarget = activeCode ? item.code === activeCode : featuredCodes.has(item.code)
      if (!isTarget) continue
      let lastIdx = -1
      for (let i = item.values.length - 1; i >= 0; i -= 1) {
        if (item.values[i] != null) {
          lastIdx = i
          break
        }
      }
      if (lastIdx < 0) continue
      const v = item.values[lastIdx]
      const stamp = minutes[lastIdx]
      if (v == null || !stamp) continue
      candidates.push({
        code: item.code,
        name: item.name,
        color: colorMap.get(item.code) || "#e7eee0",
        x: xOf(stamp) + 6,
        y: yOf(v),
        active: item.code === activeCode,
      })
    }
    candidates.sort((a, b) => a.y - b.y)
    const minGap = 16
    const minY = pad.t + 6
    if (candidates[0] && candidates[0].y < minY) candidates[0].y = minY
    for (let i = 1; i < candidates.length; i += 1) {
      if (candidates[i].y - candidates[i - 1].y < minGap) {
        candidates[i].y = candidates[i - 1].y + minGap
      }
    }
    const maxY = height - pad.b - 2
    for (let i = candidates.length - 1; i >= 0; i -= 1) {
      if (candidates[i].y > maxY) candidates[i].y = maxY
      if (i > 0 && candidates[i].y - candidates[i - 1].y < minGap) {
        candidates[i - 1].y = candidates[i].y - minGap
      }
    }
    return candidates
  }, [expanded, minutes, visibleSeries, activeCode, featuredCodes, colorMap, height, pad.b, pad.t, xOf, yOf])

  function handlePointerMove(clientX: number) {
    const el = wrapRef.current
    if (!el || !minuteXs.length) return
    const rect = el.getBoundingClientRect()
    const localX = clientX - rect.left
    if (localX < pad.l - 8 || localX > width - pad.r + 8) {
      setHoverIdx(null)
      return
    }
    let bestIdx = 0
    let bestDist = Infinity
    for (let i = 0; i < minuteXs.length; i += 1) {
      const dist = Math.abs(minuteXs[i] - localX)
      if (dist < bestDist) {
        bestDist = dist
        bestIdx = i
      }
    }
    setHoverIdx(bestIdx)
  }

  const tooltipData = useMemo(() => {
    if (hoverIdx == null || !minutes[hoverIdx]) return null
    const stamp = minutes[hoverIdx]
    const x = minuteXs[hoverIdx] ?? pad.l
    const rows: { code: string; name: string; value: number; color: string; side: "in" | "out" }[] = []
    for (const item of visibleSeries) {
      const v = item.values[hoverIdx]
      if (v == null) continue
      rows.push({
        code: item.code,
        name: item.name,
        value: v,
        color: colorMap.get(item.code) || "#e7eee0",
        side: item.side,
      })
    }
    let picked: typeof rows
    if (activeCode) {
      const exact = rows.find((r) => r.code === activeCode)
      picked = exact ? [exact] : []
    } else if (sideFilter === "all") {
      const ins = rows.filter((r) => r.side === "in").sort((a, b) => b.value - a.value).slice(0, 3)
      const outs = rows.filter((r) => r.side === "out").sort((a, b) => a.value - b.value).slice(0, 3)
      picked = [...ins, ...outs]
    } else if (sideFilter === "in") {
      picked = rows.sort((a, b) => b.value - a.value).slice(0, 5)
    } else {
      picked = rows.sort((a, b) => a.value - b.value).slice(0, 5)
    }
    return { stamp, x, picked }
  }, [hoverIdx, minutes, minuteXs, visibleSeries, colorMap, activeCode, sideFilter, pad.l])

  const placeTooltipLeft = tooltipData ? tooltipData.x > width * 0.56 : false

  return (
    <div
      ref={wrapRef}
      className="relative w-full shrink-0 select-none"
      onMouseMove={(e) => handlePointerMove(e.clientX)}
      onMouseLeave={() => setHoverIdx(null)}
      onTouchMove={(e) => {
        if (e.touches[0]) handlePointerMove(e.touches[0].clientX)
      }}
      onTouchEnd={() => setHoverIdx(null)}
    >
      <svg
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        className="block w-full"
        role="img"
        aria-label="板块主力净流入趋势图"
      >
        {/* Subtle positive / negative shading around the zero baseline */}
        {zeroY > pad.t && (
          <rect
            x={pad.l}
            y={pad.t}
            width={innerW}
            height={Math.max(0, Math.min(zeroY, height - pad.b) - pad.t)}
            fill="rgba(239, 77, 77, 0.032)"
          />
        )}
        {zeroY < height - pad.b && (
          <rect
            x={pad.l}
            y={Math.max(pad.t, zeroY)}
            width={innerW}
            height={Math.max(0, height - pad.b - Math.max(pad.t, zeroY))}
            fill="rgba(31, 169, 113, 0.032)"
          />
        )}

        {/* Horizontal gridlines & nice Y ticks */}
        {ticks.map((tick, idx) => {
          const y = yOf(tick)
          const isZero = Math.abs(tick) < 0.005
          return (
            <g key={`${idx}-${tick.toFixed(3)}`}>
              <line
                x1={pad.l}
                x2={width - pad.r}
                y1={y}
                y2={y}
                stroke={isZero ? "#66745e" : "#2a3326"}
                strokeWidth={isZero ? 1 : 0.75}
                strokeDasharray={isZero ? undefined : "2 3"}
              />
              <text
                x={pad.l - 6}
                y={y + 3}
                textAnchor="end"
                fill={isZero ? "#c7d3be" : "#889680"}
                fontSize="10"
                className="num"
              >
                {tickText(tick)}
              </text>
            </g>
          )
        })}

        {/* Lunch break divider in full-day mode */}
        {xMode === "full" && axisIndexMap.has("11:30") && (
          <line
            x1={xOf("11:30")}
            x2={xOf("11:30")}
            y1={pad.t}
            y2={height - pad.b}
            stroke="#2a3326"
            strokeWidth="0.75"
            strokeDasharray="2 3"
          />
        )}

        {/* X-axis timestamps */}
        {xLabels.map((label, idx) => {
          const x = xOf(label)
          const anchor =
            xLabels.length === 1
              ? "middle"
              : idx === 0
                ? "start"
                : idx === xLabels.length - 1
                  ? "end"
                  : "middle"
          return (
            <text key={label} x={x} y={height - 4} textAnchor={anchor} fill="#889680" fontSize="10" className="num">
              {label}
            </text>
          )
        })}

        {/* Series paths */}
        {orderedSeries.map((item) => {
          const color = colorMap.get(item.code) || "#e7eee0"
          const isActive = item.code === activeCode
          const isFeatured = featuredCodes.has(item.code)
          const opacity = activeCode ? (isActive ? 1 : 0.14) : isFeatured ? 0.92 : 0.25
          const strokeWidth = activeCode ? (isActive ? 2.3 : 1) : isFeatured ? 1.65 : 1
          return (
            <g
              key={item.code}
              className="cursor-pointer"
              onMouseEnter={() => onHoverCode(item.code)}
              onMouseLeave={() => onHoverCode(null)}
              onClick={() => onTogglePin(item.code)}
            >
              {segments(item).map((d, part) => (
                <path
                  key={`${item.code}-${part}`}
                  d={d}
                  fill="none"
                  stroke={color}
                  strokeWidth={strokeWidth}
                  strokeOpacity={opacity}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
              ))}
            </g>
          )
        })}

        {/* End dots */}
        {orderedSeries.map((item) => {
          let lastIdx = -1
          for (let i = item.values.length - 1; i >= 0; i -= 1) {
            if (item.values[i] != null) {
              lastIdx = i
              break
            }
          }
          if (lastIdx < 0) return null
          const stamp = minutes[lastIdx]
          const value = item.values[lastIdx]
          if (!stamp || value == null) return null
          const color = colorMap.get(item.code) || "#e7eee0"
          const isActive = item.code === activeCode
          const isFeatured = featuredCodes.has(item.code)
          const opacity = activeCode ? (isActive ? 1 : 0.16) : isFeatured ? 0.95 : 0.35
          const radius = isActive ? 3.4 : minutes.length === 1 ? 3 : isFeatured ? 2.2 : 1.5
          return (
            <circle
              key={`${item.code}-end`}
              cx={xOf(stamp)}
              cy={yOf(value)}
              r={radius}
              fill={color}
              fillOpacity={opacity}
              stroke={isActive ? "#141814" : "none"}
              strokeWidth={isActive ? 1 : 0}
            />
          )
        })}

        {/* Right-edge direct labels in expanded view */}
        {endLabels.map((lbl) => (
          <text
            key={`${lbl.code}-lbl`}
            x={Math.min(lbl.x, width - pad.r + 6)}
            y={lbl.y + 3}
            fill={lbl.color}
            fontSize="10"
            fontWeight={lbl.active ? 600 : 400}
            className="cursor-pointer"
            onMouseEnter={() => onHoverCode(lbl.code)}
            onMouseLeave={() => onHoverCode(null)}
            onClick={() => onTogglePin(lbl.code)}
          >
            {lbl.name.length > 6 ? `${lbl.name.slice(0, 6)}…` : lbl.name}
          </text>
        ))}

        {/* Interactive crosshair */}
        {tooltipData && (
          <g className="pointer-events-none">
            <line
              x1={tooltipData.x}
              x2={tooltipData.x}
              y1={pad.t}
              y2={height - pad.b}
              stroke="#d7b15a"
              strokeOpacity="0.65"
              strokeWidth="1"
              strokeDasharray="2 2"
            />
            {tooltipData.picked.map((row) => (
              <circle
                key={`${row.code}-hover`}
                cx={tooltipData.x}
                cy={yOf(row.value)}
                r={row.code === activeCode ? 3.8 : 2.6}
                fill={row.color}
                stroke="#141814"
                strokeWidth="1"
              />
            ))}
          </g>
        )}
      </svg>

      {/* Floating crosshair tooltip */}
      {tooltipData && tooltipData.picked.length > 0 && (
        <div
          className="pointer-events-none absolute top-1.5 z-20 min-w-[152px] rounded-md border border-line bg-ink/95 px-2.5 py-1.5 shadow-xl backdrop-blur-xs"
          style={
            placeTooltipLeft
              ? { right: Math.max(width - tooltipData.x + 10, 8) }
              : { left: Math.min(tooltipData.x + 10, Math.max(8, width - 168)) }
          }
        >
          <div className="mb-1 flex items-center justify-between gap-2 border-b border-line/70 pb-0.5 text-[10px] text-muted">
            <span className="num font-medium text-gold">{tooltipData.stamp}</span>
            <span>{pinnedCode ? "已锁定" : "主力净流入"}</span>
          </div>
          <ul className="space-y-0.5">
            {tooltipData.picked.map((row) => (
              <li
                key={row.code}
                className="grid grid-cols-[0.5rem_minmax(0,1fr)_4.6rem] items-center gap-x-1.5 text-[11px] leading-4"
              >
                <span className="h-1.5 w-1.5 rounded-full" style={{ background: row.color }} />
                <span className="truncate text-paper">{row.name}</span>
                <span className={`num text-right ${toneClass(row.value)}`}>{yiText(row.value)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

function FlowRankList({
  title,
  tone,
  items,
  maxAbs,
  colorMap,
  activeCode,
  pinnedCode,
  showDelta,
  expanded,
  firstStamp,
  onHover,
  onTogglePin,
}: {
  title: string
  tone: "in" | "out"
  items: FlowSeries[]
  maxAbs: number
  colorMap: Map<string, string>
  activeCode: string | null
  pinnedCode: string | null
  showDelta: boolean
  expanded: boolean
  firstStamp?: string
  onHover: (code: string | null) => void
  onTogglePin: (code: string) => void
}) {
  const sumYi = items.reduce((acc, item) => acc + (item.net_yi ?? 0), 0)
  // Strict shared CSS grid template so headers and every row align pixel-perfectly across both panes.
  const gridCols = showDelta
    ? "grid-cols-[1.25rem_0.5rem_minmax(0,1fr)_3.75rem_5.25rem] gap-x-2"
    : "grid-cols-[1.15rem_0.45rem_minmax(0,1fr)_4.75rem] gap-x-1.5"
  const padX = expanded ? "px-3.5" : "px-2"
  const rowPy = expanded ? "py-1.5" : showDelta ? "py-1" : "py-[3px]"

  return (
    <div className="min-w-0">
      <div
        className={`sticky top-0 z-10 grid ${gridCols} items-center border-b border-line/80 bg-panel ${padX} py-1 text-[11px]`}
      >
        <div className="col-span-3 flex min-w-0 items-center gap-1.5">
          <span
            className={`h-2.5 w-0.5 shrink-0 rounded-full ${tone === "in" ? "bg-up" : "bg-down"}`}
            aria-hidden="true"
          />
          <span className={`shrink-0 font-medium ${tone === "in" ? "text-up" : "text-down"}`}>{title}</span>
          <span className="num shrink-0 text-[10px] text-muted">{items.length}</span>
          {showDelta && items.length > 0 && (
            <span
              className={`num ml-1 truncate rounded px-1.5 py-px text-[10px] ${
                tone === "in" ? "bg-up/10 text-up/90" : "bg-down/10 text-down/90"
              }`}
              title="当前列合计"
            >
              合 {yiText(sumYi)}
            </span>
          )}
        </div>
        {showDelta ? (
          <>
            <span
              className="text-right text-[10px] text-muted/85"
              title={firstStamp ? `较 ${firstStamp} 净变化（亿元）` : "区间变化（亿元）"}
            >
              变化
            </span>
            <span className="text-right text-[10px] text-muted/85">净额</span>
          </>
        ) : (
          <span
            className={`num text-right text-[10px] ${tone === "in" ? "text-up/85" : "text-down/85"}`}
            title="当前列合计"
          >
            {items.length > 0 ? yiText(sumYi) : "—"}
          </span>
        )}
      </div>
      {items.length === 0 ? (
        <p className={`${padX} py-3 text-[11px] text-muted`}>暂无</p>
      ) : (
        <ul>
          {items.map((item, idx) => {
            const color = colorMap.get(item.code) || "#e7eee0"
            const ratio = maxAbs > 0 && item.net_yi != null ? Math.min(100, (Math.abs(item.net_yi) / maxAbs) * 100) : 0
            const isPinned = pinnedCode === item.code
            const isActive = activeCode === item.code
            const dimmed = Boolean(activeCode && !isActive)
            const diff = showDelta ? seriesDelta(item) : null
            return (
              <li key={item.code} className="border-b border-line/30 last:border-b-0">
                <button
                  type="button"
                  className={`relative grid w-full min-w-0 ${gridCols} items-center overflow-hidden ${padX} ${rowPy} text-left text-[11px] leading-4 transition-colors duration-150 ${
                    isPinned
                      ? "bg-panel-2 ring-1 ring-inset ring-gold/55"
                      : isActive
                        ? "bg-panel-2/85"
                        : "hover:bg-panel-2/55"
                  } ${dimmed ? "opacity-50" : ""}`}
                  onMouseEnter={() => onHover(item.code)}
                  onMouseLeave={() => onHover(null)}
                  onClick={() => onTogglePin(item.code)}
                  title={`${item.name}：主力净流入 ${yiText(item.net_yi)}（点击锁定/取消高亮曲线）`}
                >
                  {/* Proportional horizontal magnitude bar with soft gradient */}
                  <span
                    aria-hidden="true"
                    className={`pointer-events-none absolute inset-y-[1px] left-0 rounded-r-xs bg-gradient-to-r ${
                      tone === "in" ? "from-up/18 to-up/6" : "from-down/18 to-down/6"
                    }`}
                    style={{ width: `${ratio.toFixed(1)}%` }}
                  />
                  <span className="num relative text-right text-[10px] text-muted/75">{idx + 1}</span>
                  <span
                    className="relative mx-auto h-2 w-2 rounded-full"
                    style={{ background: color }}
                  />
                  <span className="relative truncate text-paper">{item.name}</span>
                  {showDelta && (
                    <span
                      className={`num relative text-right text-[10px] ${diff ? toneClass(diff.delta) : "text-muted/60"}`}
                      title={firstStamp ? `较 ${firstStamp} 变化` : "较首点变化"}
                    >
                      {diff ? yiText(diff.delta, false) : "—"}
                    </span>
                  )}
                  <span className={`num relative text-right font-medium ${toneClass(item.net_yi)}`}>
                    {yiText(item.net_yi)}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

export function FlowChart({
  slots,
  minutes,
  series,
  emptyReason,
  kindLabel,
  lastOk,
  sideFilter,
  onSideFilter,
  expanded = false,
  onCloseExpanded,
}: {
  slots: string[]
  minutes: string[]
  series: FlowSeries[]
  emptyReason?: string | null
  kindLabel?: string
  lastOk?: string | null
  sideFilter: FlowSideFilter
  onSideFilter?: (next: FlowSideFilter) => void
  expanded?: boolean
  onCloseExpanded?: () => void
}) {
  const [xModePref, setXModePref] = useState<XAxisMode>("auto")
  const [pinnedCode, setPinnedCode] = useState<string | null>(null)
  const [hoveredCode, setHoveredCode] = useState<string | null>(null)

  const inflow = useMemo(() => series.filter((item) => item.side === "in"), [series])
  const outflow = useMemo(() => series.filter((item) => item.side === "out"), [series])

  const colorMap = useMemo(() => {
    const map = new Map<string, string>()
    inflow.forEach((item, idx) => map.set(item.code, INFLOW_COLORS[idx % INFLOW_COLORS.length]))
    outflow.forEach((item, idx) => map.set(item.code, OUTFLOW_COLORS[idx % OUTFLOW_COLORS.length]))
    return map
  }, [inflow, outflow])

  const visibleSeries = useMemo(() => {
    if (sideFilter === "in") return inflow
    if (sideFilter === "out") return outflow
    return series
  }, [series, inflow, outflow, sideFilter])

  const validPinned = pinnedCode && visibleSeries.some((item) => item.code === pinnedCode) ? pinnedCode : null
  const validHovered = hoveredCode && visibleSeries.some((item) => item.code === hoveredCode) ? hoveredCode : null
  const activeCode = validHovered ?? validPinned
  const activeItem = activeCode ? visibleSeries.find((item) => item.code === activeCode) || null : null
  const activeDelta = activeItem ? seriesDelta(activeItem) : null

  const effectiveXMode: "zoom" | "full" =
    xModePref === "auto" ? (minutes.length >= 2 && minutes.length < 20 ? "zoom" : "full") : xModePref

  const maxInAbs = useMemo(() => {
    const absValues = inflow.map((item) => Math.abs(item.net_yi ?? 0))
    return absValues.length ? Math.max(...absValues) : 0
  }, [inflow])
  const maxOutAbs = useMemo(() => {
    const absValues = outflow.map((item) => Math.abs(item.net_yi ?? 0))
    return absValues.length ? Math.max(...absValues) : 0
  }, [outflow])

  const firstStamp = minutes[0]
  const lastStamp = minutes[minutes.length - 1]

  const togglePin = (code: string) => {
    setPinnedCode((prev) => (prev === code ? null : code))
  }

  useEffect(() => {
    if (!expanded || !onCloseExpanded) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCloseExpanded()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [expanded, onCloseExpanded])

  const renderBody = (isExpanded: boolean) => {
    if (series.length === 0) {
      return (
        <div className="flex flex-1 flex-col items-center justify-center px-4 py-6 text-center">
          <p className="max-w-md text-[12px] leading-5 text-muted">{emptyReason || "暂无分时曲线"}</p>
        </div>
      )
    }

    const padX = isExpanded ? "px-4" : "px-2"

    return (
      <div className="flex min-h-0 flex-1 flex-col">
        {/* Chart header strip: scale toggle + active focus readout */}
        <div className={`flex shrink-0 items-center gap-2 ${padX} pb-1 pt-1 text-[11px]`}>
          <span className="shrink-0 text-[10px] text-muted">单位：亿元</span>
          {activeItem ? (
            <span className="flex min-w-0 items-center gap-1.5 rounded bg-ink/85 px-2 py-0.5 text-[11px] ring-1 ring-line/70">
              <span
                className="h-1.5 w-1.5 shrink-0 rounded-full"
                style={{ background: colorMap.get(activeItem.code) || "#e7eee0" }}
              />
              <span className="truncate text-paper">{activeItem.name}</span>
              <span className={`num shrink-0 font-medium ${toneClass(activeItem.net_yi)}`}>{yiText(activeItem.net_yi)}</span>
              {activeDelta && firstStamp && (
                <span className={`num hidden shrink-0 text-[10px] sm:inline ${toneClass(activeDelta.delta)}`}>
                  较{minutes[activeDelta.firstIndex]} {yiText(activeDelta.delta)}
                </span>
              )}
              {validPinned && (
                <button
                  type="button"
                  className="ml-0.5 text-[10px] text-gold hover:underline"
                  onClick={() => setPinnedCode(null)}
                >
                  取消
                </button>
              )}
            </span>
          ) : (
            <span className="truncate text-[10px] text-muted/80">
              {minutes.length > 0
                ? `已采 ${minutes.length} 点（${firstStamp}${lastStamp && lastStamp !== firstStamp ? `–${lastStamp}` : ""}）· 悬停或点击高亮`
                : ""}
            </span>
          )}
          <div className="ml-auto flex shrink-0 items-center gap-0.5 rounded bg-ink/75 p-0.5 text-[10px] ring-1 ring-line/50">
            <button
              type="button"
              className={`rounded px-1.5 py-0.5 transition-colors ${effectiveXMode === "zoom" ? "bg-panel-2 text-paper" : "text-muted hover:text-paper"}`}
              onClick={() => setXModePref("zoom")}
              title="按已采集时间区间铺满横轴"
            >
              聚焦
            </button>
            <button
              type="button"
              className={`rounded px-1.5 py-0.5 transition-colors ${effectiveXMode === "full" ? "bg-panel-2 text-paper" : "text-muted hover:text-paper"}`}
              onClick={() => setXModePref("full")}
              title="按全天 09:30–15:00 交易时间铺开"
            >
              全天
            </button>
          </div>
        </div>

        {/* Crisp responsive SVG trend chart */}
        <div className={`shrink-0 ${padX}`}>
          <div className={isExpanded ? "rounded-lg border border-line/65 bg-ink/40 px-1 py-1" : "rounded border border-line/45 bg-ink/30"}>
            <FlowCanvas
              slots={slots}
              minutes={minutes}
              visibleSeries={visibleSeries}
              colorMap={colorMap}
              sideFilter={sideFilter}
              xMode={effectiveXMode}
              activeCode={activeCode}
              pinnedCode={validPinned}
              expanded={isExpanded}
              onHoverCode={setHoveredCode}
              onTogglePin={togglePin}
            />
          </div>
        </div>

        {/* Ranked inflow / outflow comparison lists */}
        <div
          className={`scroll mt-1.5 min-h-0 flex-1 overflow-auto border-t border-line/80 ${
            sideFilter === "all" ? "grid grid-cols-2 divide-x divide-line/80" : "block"
          }`}
        >
          {(sideFilter === "all" || sideFilter === "in") && (
            <FlowRankList
              title="主力净流入"
              tone="in"
              items={inflow}
              maxAbs={maxInAbs}
              colorMap={colorMap}
              activeCode={activeCode}
              pinnedCode={validPinned}
              showDelta={isExpanded || sideFilter !== "all"}
              expanded={isExpanded}
              firstStamp={firstStamp}
              onHover={setHoveredCode}
              onTogglePin={togglePin}
            />
          )}
          {(sideFilter === "all" || sideFilter === "out") && (
            <FlowRankList
              title="主力净流出"
              tone="out"
              items={outflow}
              maxAbs={maxOutAbs}
              colorMap={colorMap}
              activeCode={activeCode}
              pinnedCode={validPinned}
              showDelta={isExpanded || sideFilter !== "all"}
              expanded={isExpanded}
              firstStamp={firstStamp}
              onHover={setHoveredCode}
              onTogglePin={togglePin}
            />
          )}
        </div>
      </div>
    )
  }

  return (
    <>
      {renderBody(false)}
      {expanded &&
        onCloseExpanded &&
        createPortal(
          <div
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/65 p-3 sm:p-5"
            onClick={onCloseExpanded}
          >
            <div
              role="dialog"
              aria-modal="true"
              aria-label="板块主力资金分时大图"
              className="flex h-[86vh] w-full max-w-5xl flex-col overflow-hidden rounded-xl border border-line bg-panel shadow-2xl"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
                <div className="flex items-center gap-2.5">
                  <h2 className="text-[14px] font-medium text-paper">
                    板块主力净流入趋势{kindLabel ? ` · ${kindLabel}` : ""}
                  </h2>
                  {lastOk && <span className="num text-[11px] text-muted">更新 {lastOk.slice(11, 16)}</span>}
                  {onSideFilter && (
                    <div className="ml-1 flex items-center gap-1 rounded bg-ink/70 p-0.5 ring-1 ring-line/50">
                      {([
                        ["all", "全部"],
                        ["in", "净流入"],
                        ["out", "净流出"],
                      ] as const).map(([id, label]) => (
                        <button
                          key={id}
                          type="button"
                          className={`rounded px-2 py-0.5 text-[11px] transition-colors ${
                            sideFilter === id
                              ? id === "in"
                                ? "bg-up/20 text-up"
                                : id === "out"
                                  ? "bg-down/20 text-down"
                                  : "bg-panel-2 text-paper"
                              : "text-muted hover:text-paper"
                          }`}
                          onClick={() => onSideFilter(id)}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  className="rounded border border-line px-2.5 py-1 text-[12px] text-paper transition-colors hover:bg-panel-2"
                  onClick={onCloseExpanded}
                >
                  关闭
                </button>
              </div>
              <div className="flex min-h-0 flex-1 flex-col pt-1.5">{renderBody(true)}</div>
            </div>
          </div>,
          document.body,
        )}
    </>
  )
}
