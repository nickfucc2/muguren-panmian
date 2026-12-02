export function Sparkline({
  points,
  up,
  className = "h-6 w-full",
}: {
  points: number[]
  up: boolean
  className?: string
}) {
  if (points.length < 2) {
    return <div className={className} aria-hidden="true" />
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
    <svg viewBox="0 0 100 32" className={className} preserveAspectRatio="none" aria-hidden="true">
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
