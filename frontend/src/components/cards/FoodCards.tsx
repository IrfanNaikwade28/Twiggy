import { useState } from 'react'
import { Clock3, Star, Plus, Check, AlertCircle } from 'lucide-react'
import type { RestaurantCard as RestaurantData } from '../../types'
import { etaLabel, money, priceBand } from '../../lib/format'
import { VegMark } from '../ui/VegMark'
import { Spinner } from '../ui/Feedback'
import { useCart } from '../../state/CartContext'

/** Restaurant recommendation card rendered inside the chat. */
export function RestaurantCard({ restaurant }: { restaurant: RestaurantData }) {
  const open = restaurant.is_open
  return (
    <article className="panel flex min-w-0 flex-col rounded-2xl p-4 transition hover:border-line-bright">
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h4 className="truncate text-[15px] font-semibold text-white">{restaurant.name}</h4>
          <p className="mt-0.5 truncate text-xs capitalize text-ink-500">
            {restaurant.cuisine} · {restaurant.city}
          </p>
        </div>
        <span
          className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
            open
              ? 'border-mint/35 bg-mint/10 text-mint'
              : 'border-rose/35 bg-rose/10 text-rose'
          }`}
        >
          {open ? 'Open' : 'Closed'}
        </span>
      </header>

      <p className="mt-2.5 line-clamp-2 text-[13px] leading-relaxed text-ink-300">
        {restaurant.description}
      </p>

      <div className="mt-3 flex flex-wrap items-center gap-x-3.5 gap-y-2 text-[12.5px] text-ink-300">
        <span className="flex items-center gap-1 font-medium text-amber">
          <Star className="h-3.5 w-3.5 fill-amber text-amber" />
          {restaurant.rating.toFixed(1)}
        </span>
        <span className="text-ink-500">{priceBand(restaurant.price_band)}</span>
        <span className="flex items-center gap-1 text-ink-500">
          <Clock3 className="h-3.5 w-3.5" />
          {etaLabel(restaurant.eta.eta_minutes)}
        </span>
        <span className="truncate text-ink-700">{restaurant.open_hours}</span>
      </div>
    </article>
  )
}

/** Dish card with a working add-to-cart action (real backend call). */
export function DishCard({ dish }: { dish: import('../../types').DishOut }) {
  const { add, cart } = useCart()
  const [state, setState] = useState<'idle' | 'busy' | 'added' | 'error'>('idle')
  const [error, setError] = useState<string | null>(null)

  const inCart = cart?.items.find((item) => item.dish_id === dish.id)?.quantity ?? 0

  const handleAdd = async () => {
    if (state === 'busy') return
    setState('busy')
    const failure = await add(dish.id, 1)
    if (failure) {
      setError(failure)
      setState('error')
      return
    }
    setError(null)
    setState('added')
    window.setTimeout(() => setState('idle'), 1600)
  }

  const allergens = dish.allergens ?? []

  return (
    <article className="panel flex min-w-0 flex-col rounded-2xl p-4 transition hover:border-line-bright">
      <header className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-2.5">
          <VegMark type={dish.veg_type} />
          <div className="min-w-0">
            <h4 className="text-[14.5px] font-semibold leading-snug text-white">{dish.name}</h4>
            <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px] text-ink-500">
              {dish.jain_friendly && (
                <span className="rounded-full border border-teal/40 bg-teal/10 px-1.5 py-px font-medium text-teal">
                  Jain friendly
                </span>
              )}
              <span className="capitalize">{dish.veg_type}</span>
              {dish.rating > 0 && (
                <span className="flex items-center gap-0.5 text-amber">
                  <Star className="h-3 w-3 fill-amber text-amber" />
                  {dish.rating.toFixed(1)}
                </span>
              )}
            </p>
          </div>
        </div>
        <span className="shrink-0 text-[15px] font-semibold tabular-nums text-white">
          {money(dish.price)}
        </span>
      </header>

      <div className="mt-2.5 flex flex-wrap gap-1.5">
        {allergens.length > 0 ? (
          allergens.map((allergen) => (
            <span
              key={allergen}
              className="rounded-full border border-amber/30 bg-amber/10 px-2 py-0.5 text-[10.5px] font-medium capitalize text-amber"
              title={`Contains ${allergen}`}
            >
              {allergen.replace('_', ' ')}
            </span>
          ))
        ) : (
          <span className="rounded-full border border-line bg-panel-2 px-2 py-0.5 text-[10.5px] text-ink-700">
            no listed allergens
          </span>
        )}
      </div>

      <footer className="mt-3.5 flex items-center justify-between gap-3">
        <span className="flex items-center gap-1 text-[11.5px] text-ink-700">
          <Clock3 className="h-3.5 w-3.5" />
          {dish.prep_minutes} min
        </span>
        <button
          type="button"
          onClick={handleAdd}
          disabled={state === 'busy'}
          className={`flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[12.5px] font-semibold transition ${
            state === 'added'
              ? 'bg-mint/15 text-mint ring-1 ring-mint/40'
              : 'bg-accent text-white hover:bg-accent-soft active:scale-95'
          } disabled:opacity-60`}
        >
          {state === 'busy' && <Spinner className="h-3.5 w-3.5" />}
          {state === 'added' && <Check className="h-3.5 w-3.5" />}
          {state === 'idle' && <Plus className="h-3.5 w-3.5" />}
          {state === 'error' ? 'Retry' : state === 'added' ? 'Added' : state === 'busy' ? 'Adding' : 'Add'}
          {inCart > 0 && state !== 'added' && (
            <span className="rounded-full bg-white/15 px-1.5 text-[10.5px] tabular-nums">{inCart}</span>
          )}
        </button>
      </footer>

      {state === 'error' && error && (
        <p className="mt-2.5 flex items-start gap-1.5 rounded-lg border border-rose/30 bg-rose/10 px-2.5 py-1.5 text-[11.5px] text-rose">
          <AlertCircle className="mt-px h-3.5 w-3.5 shrink-0" />
          {error}
        </p>
      )}
    </article>
  )
}
