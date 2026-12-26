const NAMES: Record<string, string> = { veg: 'Veg', egg: 'Egg', nonveg: 'Non-veg' }

/** The marks used on Indian food labels, told apart by shape: circle, half circle, triangle. */
export function VegMark({ type }: { type: string }) {
  return (
    <svg viewBox="0 0 16 16" role="img" aria-label={NAMES[type] ?? type} className="size-4 shrink-0 text-primary">
      <title>{NAMES[type] ?? type}</title>
      <rect x="1" y="1" width="14" height="14" rx="2.5" fill="none" stroke="currentColor" strokeWidth="1.6" />
      {type === 'veg' && <circle cx="8" cy="8" r="3.4" fill="currentColor" />}
      {type === 'egg' && <path d="M4.4 9.8a3.6 3.6 0 0 1 7.2 0z" fill="currentColor" />}
      {type === 'nonveg' && <path d="M8 4.2l4 7.2H4z" fill="currentColor" />}
    </svg>
  )
}
