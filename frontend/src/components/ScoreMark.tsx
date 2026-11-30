import type { Adapt } from "../types"

export function ScoreMark({ adapt }: { adapt: Adapt | null | undefined }) {
  if (!adapt || adapt.score == null) {
    return <span className="text-muted">—</span>
  }
  const low = adapt.coverage < 0.45
  return (
    <span className="group relative inline-flex">
      <button
        type="button"
        className={`num rounded px-1.5 py-0.5 text-[13px] font-medium ${low ? "text-gold/80" : "text-gold"} hover:bg-panel-2`}
      >
        {adapt.score.toFixed(1)}
      </button>
      <span className="pointer-events-none absolute bottom-full left-0 z-20 mb-1 hidden w-64 rounded-lg border border-line bg-ink p-2 text-left text-[11px] leading-5 text-paper shadow-xl group-hover:block group-focus-within:block">
        <span className="mb-1 block text-muted">依据 {Math.round(adapt.coverage * 100)}% · {adapt.version}</span>
        {adapt.groups.map((group) => (
          <span key={group.id} className="flex justify-between gap-3">
            <span>{group.label}</span>
            <span className="num text-gold">{group.earned}/{group.max}</span>
          </span>
        ))}
        {adapt.penalties.length > 0 && (
          <span className="mt-1 block border-t border-line pt-1 text-down">
            {adapt.penalties.map((item) => `${item.label} −${item.points}`).join(" · ")}
          </span>
        )}
        {adapt.missing.length > 0 && (
          <span className="mt-1 block text-muted">未计入：{adapt.missing.join("、")}</span>
        )}
      </span>
    </span>
  )
}
