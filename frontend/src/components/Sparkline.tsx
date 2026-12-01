export function Sparkline({ points, up }: { points: number[]; up: boolean }) {
  if (points.length < 2) {
    return <div className="h-6 text-[10px] leading-6 text-muted">暂无分时</div>
  }
  const min = Math.min(...points)
  const max = Math.max(...points)
  const span = max - min || 1
  const coords = points
    .map((point, index) => {
      const x = (index / (points.length - 1)) * 100
      const y = 28 - ((point - min) / span) * 24
      return `${x.toFixed(2)},${y.toFixed(2)}`
    })
    .join(" ")
  return (
    <svg viewBox="0 0 100 32" className="h-6 w-full" preserveAspectRatio="none" aria-hidden="true">
      <polyline
        fill="none"
        stroke={up ? "#ef4d4d" : "#1fa971"}
        strokeWidth="1.7"
        points={coords}
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  )
}
