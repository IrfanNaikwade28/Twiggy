/** Indian food-labelling mark: green veg, amber egg, rose non-veg. */

type VegType = 'veg' | 'egg' | 'nonveg'

const STYLES: Record<VegType, { border: string; dot: string; label: string }> = {
  veg: { border: 'border-mint', dot: 'bg-mint', label: 'Vegetarian' },
  egg: { border: 'border-amber', dot: 'bg-amber', label: 'Contains egg' },
  nonveg: { border: 'border-rose', dot: 'bg-rose', label: 'Non-vegetarian' },
}

export function VegMark({ type, size = 14 }: { type: VegType; size?: number }) {
  const style = STYLES[type] ?? STYLES.veg
  return (
    <span
      title={style.label}
      aria-label={style.label}
      className={`inline-grid shrink-0 place-items-center rounded-[4px] border-2 ${style.border}`}
      style={{ width: size, height: size }}
    >
      <span className={`rounded-full ${style.dot}`} style={{ width: size / 2.4, height: size / 2.4 }} />
    </span>
  )
}

export function dietBadge(type: VegType): { text: string; className: string } {
  if (type === 'veg') return { text: 'Veg', className: 'text-mint border-mint/35 bg-mint/10' }
  if (type === 'egg') return { text: 'Egg', className: 'text-amber border-amber/35 bg-amber/10' }
  return { text: 'Non-veg', className: 'text-rose border-rose/35 bg-rose/10' }
}
