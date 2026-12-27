import { useEffect, useState } from 'react'
import { AlertTriangle, BadgeCheck, ClipboardList, ShieldCheck } from 'lucide-react'
import type { ChatState, OrderDetail } from '../../types'
import { placeOrder } from '../../api/commerce'
import { ApiError } from '../../api/client'
import { countdown, money } from '../../lib/format'
import { Spinner } from '../ui/Feedback'

interface ApprovalCardProps {
  state: ChatState
  /** Called after a successful placement (refresh cart / flip state). */
  onPlaced: (order: OrderDetail) => void
  /** Navigate to the orders view to track. */
  onTrack: () => void
}

type Phase = 'ready' | 'placing' | 'placed' | 'error'

/**
 * Explicit order-approval card driven by the conversation's server-side
 * confirmation state (`awaiting` / `awaiting_extra`). A second, deliberate
 * step is required above the high-value threshold.
 */
export function ApprovalCard({ state, onPlaced, onTrack }: ApprovalCardProps) {
  const [phase, setPhase] = useState<Phase>('ready')
  const [extraAck, setExtraAck] = useState(false)
  const [order, setOrder] = useState<OrderDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [tick, setTick] = useState(0)

  const pending = state.confirmation_state === 'awaiting' || state.confirmation_state === 'awaiting_extra'
  const needsExtra = state.pending_requires_extra || state.confirmation_state === 'awaiting_extra'

  // Expiry countdown ticker.
  useEffect(() => {
    if (!pending || phase === 'placed') return
    const id = window.setInterval(() => setTick((t) => t + 1), 1000)
    return () => window.clearInterval(id)
  }, [pending, phase])

  void tick
  const remaining = countdown(state.pending_expires_at)

  if (state.confirmation_state === 'approved' && phase !== 'placed') {
    return (
      <div className="flex items-center gap-2.5 rounded-2xl border border-mint/35 bg-mint/10 px-4 py-3 text-sm text-mint animate-fade-up">
        <BadgeCheck className="h-4.5 w-4.5 shrink-0" />
        Order placed — check your orders for live status.
      </div>
    )
  }

  if (phase === 'placed' && order) {
    return (
      <div className="panel overflow-hidden rounded-2xl border-mint/40 animate-pop" style={{ borderColor: 'rgba(52,211,153,0.4)' }}>
        <div className="flex items-start gap-3 px-4 py-3.5">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-mint/15 text-mint">
            <BadgeCheck className="h-5 w-5" />
          </span>
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-white">Order confirmed</p>
            <p className="mt-0.5 text-[13px] text-ink-300">
              <span className="font-mono text-mint">{order.order_number}</span> · {money(order.total)}
              {order.eta_minutes ? ` · ~${order.eta_minutes} min` : ''}
            </p>
          </div>
          <button
            type="button"
            onClick={onTrack}
            className="shrink-0 rounded-full bg-mint/15 px-3 py-1.5 text-xs font-semibold text-mint ring-1 ring-mint/40 transition hover:bg-mint/25"
          >
            Track
          </button>
        </div>
      </div>
    )
  }

  if (!pending) return null

  const place = async () => {
    if (!state.pending_confirmation_id || phase === 'placing') return
    setPhase('placing')
    setError(null)
    try {
      const placed = await placeOrder(state.pending_confirmation_id)
      setOrder(placed)
      setPhase('placed')
      onPlaced(placed)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not place the order.')
      setPhase('error')
    }
  }

  return (
    <div className="panel overflow-hidden rounded-2xl animate-fade-up">
      <div className="flex items-center gap-2 border-b border-line/70 bg-accent/10 px-4 py-2.5">
        <ClipboardList className="h-4 w-4 text-accent-soft" />
        <span className="text-[11px] font-semibold uppercase tracking-wider text-accent-soft">
          {needsExtra ? 'Extra confirmation required' : 'Confirm your order'}
        </span>
        {remaining && (
          <span className="ml-auto text-[11px] tabular-nums text-ink-500">
            expires in {remaining}
          </span>
        )}
      </div>

      <div className="px-4 py-3.5">
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-sm text-ink-300">Order total</span>
          <span className="text-xl font-semibold tabular-nums text-white">
            {state.pending_total != null ? money(state.pending_total) : '—'}
          </span>
        </div>

        {needsExtra && (
          <div className="mt-3 flex items-start gap-2.5 rounded-xl border border-amber/35 bg-amber/10 px-3.5 py-2.5 text-[13px] leading-relaxed text-amber">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              This order is above <strong className="font-semibold">₹2,000</strong>. Please confirm
              explicitly before Genie places it.
            </span>
          </div>
        )}

        {error && (
          <p className="mt-3 rounded-xl border border-rose/30 bg-rose/10 px-3.5 py-2.5 text-[13px] text-rose">
            {error}
          </p>
        )}

        <div className="mt-4 flex flex-col gap-2 sm:flex-row">
          {needsExtra && !extraAck ? (
            <button
              type="button"
              onClick={() => setExtraAck(true)}
              className="flex flex-1 items-center justify-center gap-2 rounded-xl border border-amber/50 bg-amber/10 px-4 py-2.5 text-sm font-semibold text-amber transition hover:bg-amber/20"
            >
              <ShieldCheck className="h-4 w-4" />
              I understand — continue
            </button>
          ) : (
            <button
              type="button"
              onClick={place}
              disabled={phase === 'placing'}
              className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-mint px-4 py-2.5 text-sm font-semibold text-ink transition hover:brightness-110 active:scale-[0.98] disabled:opacity-60"
            >
              {phase === 'placing' ? <Spinner /> : <BadgeCheck className="h-4 w-4" />}
              {phase === 'placing' ? 'Placing order…' : `Place order${state.pending_total != null ? ` · ${money(state.pending_total)}` : ''}`}
            </button>
          )}
          {needsExtra && extraAck && (
            <button
              type="button"
              onClick={() => setExtraAck(false)}
              className="rounded-xl border border-line px-4 py-2.5 text-sm font-medium text-ink-300 transition hover:text-white"
            >
              Back
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
