import { useState } from 'react'
import {
  ArrowLeft,
  BadgeCheck,
  ChevronRight,
  ClipboardList,
  Minus,
  Plus,
  ShoppingBag,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { useCart } from '../../state/CartContext'
import { ApiError } from '../../api/client'
import { placeOrder, previewOrder } from '../../api/commerce'
import type { OrderDetail, OrderPreviewResponse } from '../../types'
import { etaLabel, money } from '../../lib/format'
import { Spinner } from '../ui/Feedback'
import { VegMark } from '../ui/VegMark'

type Phase = 'cart' | 'preview' | 'placing' | 'placed' | 'failed'

interface CartPanelProps {
  /** Called after a successful placement (mobile drawer closes). */
  onPlaced?: () => void
}

/**
 * Right sidebar: live cart → checkout preview → explicit approval → placed.
 * Every call hits the real commerce API; nothing is simulated.
 */
export function CartPanel({ onPlaced }: CartPanelProps) {
  const { cart, loading, error, busy, setQty, remove, refresh } = useCart()
  const [phase, setPhase] = useState<Phase>('cart')
  const [preview, setPreview] = useState<OrderPreviewResponse | null>(null)
  const [extraAck, setExtraAck] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [placedOrder, setPlacedOrder] = useState<OrderDetail | null>(null)

  const items = cart?.items ?? []
  const itemCount = cart?.item_count ?? 0

  const resetToCart = () => {
    setPhase('cart')
    setPreview(null)
    setExtraAck(false)
    setActionError(null)
    setPlacedOrder(null)
    void refresh()
  }

  const startCheckout = async () => {
    setActionError(null)
    setPhase('preview')
    try {
      const result = await previewOrder()
      setPreview(result)
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : 'Could not preview the order.')
      setPhase('cart')
    }
  }

  const place = async () => {
    if (!preview || phase === 'placing') return
    setPhase('placing')
    setActionError(null)
    try {
      const order = await placeOrder(preview.confirmation_id)
      setPlacedOrder(order)
      setPhase('placed')
      await refresh() // cart is cleared server-side on placement
      onPlaced?.()
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : 'Could not place the order.')
      setPhase('failed')
    }
  }

  // ---------------------------------------------------------------------
  // Success state
  // ---------------------------------------------------------------------
  if (phase === 'placed' && placedOrder) {
    return (
      <div className="flex h-full flex-col">
        <PanelHeader title="Order placed" />
        <div className="flex flex-1 flex-col items-center justify-center gap-4 px-6 text-center animate-pop">
          <span className="grid h-14 w-14 place-items-center rounded-2xl bg-mint/15 text-mint ring-1 ring-mint/40">
            <BadgeCheck className="h-7 w-7" />
          </span>
          <div>
            <p className="text-lg font-semibold text-white">{placedOrder.order_number}</p>
            <p className="mt-1 text-sm text-ink-300">
              {money(placedOrder.total)}
              {placedOrder.eta_minutes ? ` · ~${placedOrder.eta_minutes} min` : ''}
            </p>
            <p className="mt-1 text-[13px] text-ink-500">{placedOrder.restaurant_name}</p>
          </div>
          <button
            type="button"
            onClick={resetToCart}
            className="rounded-xl border border-line px-4 py-2.5 text-sm font-medium text-ink-300 transition hover:text-white"
          >
            Back to cart
          </button>
        </div>
      </div>
    )
  }

  // ---------------------------------------------------------------------
  // Checkout preview state
  // ---------------------------------------------------------------------
  if (phase === 'preview' || phase === 'placing' || phase === 'failed') {
    const needsExtra = preview?.requires_extra_confirmation ?? false
    return (
      <div className="flex h-full flex-col">
        <PanelHeader
          title="Review order"
          action={
            <button
              type="button"
              onClick={resetToCart}
              aria-label="Back to cart"
              className="rounded-lg p-1.5 text-ink-500 transition hover:bg-panel-2 hover:text-white"
            >
              <ArrowLeft className="h-4.5 w-4.5" />
            </button>
          }
        />

        <div className="scroll-thin min-h-0 flex-1 overflow-y-auto px-4 py-4">
          {!preview ? (
            <div className="flex h-40 items-center justify-center gap-2 text-sm text-ink-500">
              <Spinner /> Loading preview…
            </div>
          ) : (
            <div className="space-y-4 animate-fade-up">
              <div className="panel rounded-2xl p-4">
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-sm font-semibold text-white">
                    {preview.restaurant.name}
                  </span>
                  <span className="shrink-0 text-[11px] capitalize text-ink-500">
                    {preview.restaurant.cuisine}
                  </span>
                </div>

                <ul className="mt-3 space-y-2.5">
                  {preview.items.map((item) => (
                    <li key={item.dish_id} className="flex items-start justify-between gap-3 text-[13px]">
                      <span className="flex min-w-0 items-start gap-2">
                        <VegMark type={item.veg_type === 'egg' ? 'egg' : item.veg_type === 'nonveg' ? 'nonveg' : 'veg'} size={13} />
                        <span className="min-w-0">
                          <span className="block text-ink-100">{item.name}</span>
                          <span className="text-[11.5px] text-ink-700">
                            {item.quantity} × {money(item.unit_price)}
                          </span>
                        </span>
                      </span>
                      <span className="shrink-0 tabular-nums text-ink-300">{money(item.line_total)}</span>
                    </li>
                  ))}
                </ul>

                <div className="mt-3.5 space-y-1.5 border-t border-line pt-3 text-[13px]">
                  <Row label={`Subtotal (${preview.item_count} items)`} value={money(preview.subtotal)} />
                  <Row
                    label="Estimated delivery"
                    value={preview.eta.available ? etaLabel(preview.eta.eta_minutes) : '—'}
                    muted
                  />
                  <div className="flex items-center justify-between pt-1.5">
                    <span className="text-sm font-semibold text-white">Total</span>
                    <span className="text-lg font-semibold tabular-nums text-white">
                      {money(preview.subtotal)}
                    </span>
                  </div>
                </div>
              </div>

              {needsExtra && (
                <div className="rounded-xl border border-amber/35 bg-amber/10 px-3.5 py-3 text-[13px] leading-relaxed text-amber">
                  This total is above <strong className="font-semibold">₹2,000</strong> — an extra
                  confirmation is required before placing.
                </div>
              )}

              {(actionError || phase === 'failed') && (
                <div className="rounded-xl border border-rose/30 bg-rose/10 px-3.5 py-3 text-[13px] leading-relaxed text-rose">
                  {actionError ?? 'The order could not be placed.'}
                </div>
              )}
            </div>
          )}
        </div>

        <div className="border-t border-line px-4 py-3.5">
          {needsExtra && !extraAck ? (
            <button
              type="button"
              onClick={() => setExtraAck(true)}
              className="flex w-full items-center justify-center gap-2 rounded-xl border border-amber/50 bg-amber/10 px-4 py-3 text-sm font-semibold text-amber transition hover:bg-amber/20"
            >
              I understand — continue
            </button>
          ) : (
            <button
              type="button"
              onClick={place}
              disabled={!preview || phase === 'placing'}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-mint px-4 py-3 text-sm font-semibold text-ink transition hover:brightness-110 active:scale-[0.98] disabled:opacity-60"
            >
              {phase === 'placing' ? <Spinner /> : <BadgeCheck className="h-4 w-4" />}
              {phase === 'placing'
                ? 'Placing order…'
                : phase === 'failed'
                  ? 'Retry placing order'
                  : `Place order · ${preview ? money(preview.subtotal) : ''}`}
            </button>
          )}
          <p className="mt-2 text-center text-[11px] text-ink-700">
            Nothing is charged now — this confirms the order with the restaurant.
          </p>
        </div>
      </div>
    )
  }

  // ---------------------------------------------------------------------
  // Cart state
  // ---------------------------------------------------------------------
  return (
    <div className="flex h-full flex-col">
      <PanelHeader
        title="Your order"
        subtitle={itemCount > 0 ? `${itemCount} item${itemCount === 1 ? '' : 's'}` : undefined}
      />

      <div className="scroll-thin min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {loading && !cart && (
          <div className="flex h-40 items-center justify-center gap-2 text-sm text-ink-500">
            <Spinner /> Loading cart…
          </div>
        )}

        {!loading && !cart && error && (
          <div className="rounded-xl border border-rose/30 bg-rose/10 px-3.5 py-3 text-[13px] text-rose">
            {error}
          </div>
        )}

        {!loading && cart && items.length === 0 && (
          <div className="flex h-full flex-col items-center justify-center gap-3 px-4 text-center animate-fade-up">
            <span className="grid h-14 w-14 place-items-center rounded-2xl border border-line bg-panel text-ink-700">
              <ShoppingBag className="h-6 w-6" />
            </span>
            <div>
              <p className="text-sm font-semibold text-white">Your cart is empty</p>
              <p className="mt-1 text-[13px] leading-relaxed text-ink-500">
                Ask Genie for a recommendation, or add a dish from any menu.
              </p>
            </div>
          </div>
        )}

        {cart && items.length > 0 && (
          <div className="space-y-4 animate-fade-up">
            {cart.restaurant && (
              <div className="flex items-center gap-2 text-[13px]">
                <Sparkles className="h-3.5 w-3.5 shrink-0 text-violet" />
                <span className="truncate font-medium text-white">{cart.restaurant.name}</span>
                {!cart.restaurant.is_open && (
                  <span className="shrink-0 rounded-full border border-rose/35 bg-rose/10 px-2 py-px text-[10.5px] font-semibold text-rose">
                    Closed
                  </span>
                )}
              </div>
            )}

            <ul className="space-y-2.5">
              {items.map((item) => (
                <li key={item.dish_id} className="panel rounded-xl px-3 py-2.5 animate-fade-up">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex min-w-0 items-start gap-2">
                      <VegMark
                        type={item.veg_type === 'egg' ? 'egg' : item.veg_type === 'nonveg' ? 'nonveg' : 'veg'}
                        size={13}
                      />
                      <span className="min-w-0 text-[13.5px] font-medium leading-snug text-white">
                        {item.name}
                        {item.jain_friendly && (
                          <span className="ml-1.5 rounded-full border border-teal/40 bg-teal/10 px-1.5 py-px text-[10px] font-medium text-teal">
                            Jain
                          </span>
                        )}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        void remove(item.dish_id).then((failure) => setActionError(failure))
                      }}
                      disabled={busy}
                      aria-label={`Remove ${item.name}`}
                      className="shrink-0 rounded-lg p-1 text-ink-700 transition hover:bg-rose/10 hover:text-rose disabled:opacity-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>

                  <div className="mt-2 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1 rounded-lg border border-line bg-ink/50 p-0.5">
                      <button
                        type="button"
                        onClick={() => {
                          const next = item.quantity - 1
                          if (next < 1) {
                            void remove(item.dish_id).then((failure) => setActionError(failure))
                          } else {
                            void setQty(item.dish_id, next).then((failure) => setActionError(failure))
                          }
                        }}
                        disabled={busy}
                        aria-label="Decrease quantity"
                        className="grid h-6 w-6 place-items-center rounded-md text-ink-300 transition hover:bg-panel-2 hover:text-white disabled:opacity-40"
                      >
                        <Minus className="h-3.5 w-3.5" />
                      </button>
                      <span className="w-6 text-center text-[13px] font-semibold tabular-nums text-white">
                        {item.quantity}
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          void setQty(item.dish_id, item.quantity + 1).then((failure) =>
                            setActionError(failure),
                          )
                        }}
                        disabled={busy || item.quantity >= 99}
                        aria-label="Increase quantity"
                        className="grid h-6 w-6 place-items-center rounded-md text-ink-300 transition hover:bg-panel-2 hover:text-white disabled:opacity-40"
                      >
                        <Plus className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    <span className="text-sm font-semibold tabular-nums text-white">
                      {money(item.line_total)}
                    </span>
                  </div>
                </li>
              ))}
            </ul>

            {(actionError || error) && (
              <div className="rounded-xl border border-rose/30 bg-rose/10 px-3.5 py-2.5 text-[13px] leading-relaxed text-rose">
                {actionError ?? error}
              </div>
            )}
          </div>
        )}
      </div>

      {cart && items.length > 0 && (
        <div className="border-t border-line px-4 py-3.5">
          <div className="mb-1 flex items-center justify-between text-[13px]">
            <span className="text-ink-500">Subtotal</span>
            <span className="font-semibold tabular-nums text-white">{money(cart.subtotal)}</span>
          </div>
          <div className="mb-3 flex items-center justify-between text-[12px]">
            <span className="text-ink-500">Estimated delivery</span>
            <span className="text-ink-300">
              {cart.eta.available ? etaLabel(cart.eta.eta_minutes) : (cart.eta.reason ?? '—')}
            </span>
          </div>
          <button
            type="button"
            onClick={() => void startCheckout()}
            disabled={busy}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-accent px-4 py-3 text-sm font-semibold text-white shadow-[0_10px_30px_-12px_rgba(61,90,254,0.9)] transition hover:bg-accent-soft active:scale-[0.98] disabled:opacity-60"
          >
            <ClipboardList className="h-4 w-4" />
            Review & checkout
            <ChevronRight className="h-4 w-4" />
          </button>
        </div>
      )}
    </div>
  )
}

function PanelHeader({
  title,
  subtitle,
  action,
}: {
  title: string
  subtitle?: string
  action?: React.ReactNode
}) {
  return (
    <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-line px-4">
      <div className="flex min-w-0 items-baseline gap-2">
        <h2 className="truncate text-[15px] font-semibold text-white">{title}</h2>
        {subtitle && <span className="shrink-0 text-xs text-ink-500">{subtitle}</span>}
      </div>
      {action}
    </div>
  )
}

function Row({ label, value, muted = false }: { label: string; value: string; muted?: boolean }) {
  return (
    <div className="flex items-center justify-between">
      <span className={muted ? 'text-ink-700' : 'text-ink-500'}>{label}</span>
      <span className={`tabular-nums ${muted ? 'text-ink-500' : 'text-ink-300'}`}>{value}</span>
    </div>
  )
}
