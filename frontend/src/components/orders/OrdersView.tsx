import { useCallback, useEffect, useState } from 'react'
import {
  Ban,
  Bike,
  Check,
  ChefHat,
  ClipboardList,
  MapPin,
  PackageCheck,
  RefreshCw,
  XCircle,
} from 'lucide-react'
import { cancelOrder, getOrder, listOrders } from '../../api/commerce'
import { ApiError } from '../../api/client'
import type { OrderDetail } from '../../types'
import { clockTime, money } from '../../lib/format'
import { Spinner, ErrorBanner } from '../ui/Feedback'
import { VegMark } from '../ui/VegMark'

const STAGES = [
  { key: 'PLACED', label: 'Placed', icon: ClipboardList },
  { key: 'ACCEPTED', label: 'Accepted', icon: Check },
  { key: 'PREPARING', label: 'Preparing', icon: ChefHat },
  { key: 'OUT_FOR_DELIVERY', label: 'Out for delivery', icon: Bike },
  { key: 'DELIVERED', label: 'Delivered', icon: PackageCheck },
] as const

const CANCELLABLE = new Set(['PLACED', 'ACCEPTED'])

function statusBadge(status: string): { text: string; className: string } {
  switch (status) {
    case 'PLACED':
      return { text: 'Placed', className: 'text-accent-soft border-accent/40 bg-accent/10' }
    case 'ACCEPTED':
      return { text: 'Accepted', className: 'text-teal border-teal/40 bg-teal/10' }
    case 'PREPARING':
      return { text: 'Preparing', className: 'text-amber border-amber/40 bg-amber/10' }
    case 'OUT_FOR_DELIVERY':
      return { text: 'Out for delivery', className: 'text-violet border-violet/40 bg-violet/10' }
    case 'DELIVERED':
      return { text: 'Delivered', className: 'text-mint border-mint/40 bg-mint/10' }
    case 'CANCELLED':
      return { text: 'Cancelled', className: 'text-rose border-rose/40 bg-rose/10' }
    default:
      return { text: status.replace(/_/g, ' '), className: 'text-ink-300 border-line bg-panel-2' }
  }
}

function StatusPill({ status }: { status: string }) {
  const badge = statusBadge(status)
  return (
    <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${badge.className}`}>
      {badge.text}
    </span>
  )
}

export function OrdersView() {
  const [orders, setOrders] = useState<OrderDetail[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const refreshList = useCallback(async () => {
    try {
      const result = await listOrders()
      setOrders(result.items)
      setError(null)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load orders.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void refreshList()
  }, [refreshList])

  // Auto-refresh while the view is open (status simulator advances server-side).
  useEffect(() => {
    const id = window.setInterval(() => void refreshList(), 20_000)
    return () => window.clearInterval(id)
  }, [refreshList])

  const selected = orders.find((order) => order.id === selectedId) ?? null

  if (loading && orders.length === 0) {
    return (
      <div className="flex h-full items-center justify-center gap-2 text-sm text-ink-500">
        <Spinner /> Loading orders…
      </div>
    )
  }

  return (
    <div className="scroll-thin h-full overflow-y-auto bg-aurora">
      <div className="mx-auto grid w-full max-w-5xl gap-5 px-4 py-6 sm:px-6 lg:grid-cols-[320px_1fr]">
        {/* List */}
        <section>
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-ink-500">
              Your orders
            </h2>
            <button
              type="button"
              onClick={() => void refreshList()}
              aria-label="Refresh orders"
              className="rounded-lg p-1.5 text-ink-500 transition hover:bg-panel-2 hover:text-white"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
          </div>

          {error && <ErrorBanner message={error} onRetry={() => void refreshList()} />}

          {orders.length === 0 && !error && (
            <div className="panel flex flex-col items-center gap-3 rounded-2xl px-5 py-8 text-center">
              <span className="grid h-12 w-12 place-items-center rounded-xl border border-line bg-ink/50 text-ink-700">
                <PackageCheck className="h-5 w-5" />
              </span>
              <div>
                <p className="text-sm font-semibold text-white">No orders yet</p>
                <p className="mt-1 text-[13px] leading-relaxed text-ink-500">
                  Place your first order from the chat or cart.
                </p>
              </div>
            </div>
          )}

          <ul className="space-y-2.5">
            {orders.map((order) => {
              const active = order.id === selectedId
              return (
                <li key={order.id}>
                  <button
                    type="button"
                    onClick={() => setSelectedId(active ? null : order.id)}
                    className={`w-full rounded-2xl border px-4 py-3 text-left transition ${
                      active
                        ? 'border-accent/60 bg-panel-2 shadow-glow'
                        : 'border-line bg-panel/80 hover:border-line-bright'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-semibold text-white">
                        {order.restaurant_name ?? 'Order'}
                      </span>
                      <StatusPill status={order.status} />
                    </div>
                    <div className="mt-1.5 flex items-center justify-between text-xs text-ink-500">
                      <span className="font-mono">{order.order_number}</span>
                      <span className="tabular-nums text-ink-300">{money(order.total)}</span>
                    </div>
                    <div className="mt-0.5 text-[11px] text-ink-700">
                      {clockTime(order.placed_at)} · {order.items.length} item
                      {order.items.length === 1 ? '' : 's'}
                    </div>
                  </button>
                </li>
              )
            })}
          </ul>
        </section>

        {/* Detail */}
        <section>
          {selected ? (
            <OrderDetailCard
              order={selected}
              onUpdate={(updated) =>
                setOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)))
              }
            />
          ) : (
            <div className="panel hidden flex-col items-center justify-center gap-3 rounded-2xl px-6 py-16 text-center lg:flex">
              <MapPin className="h-5 w-5 text-ink-700" />
              <p className="text-sm text-ink-500">Select an order to see its live status.</p>
            </div>
          )}
        </section>
      </div>
    </div>
  )
}

function OrderDetailCard({
  order,
  onUpdate,
}: {
  order: OrderDetail
  onUpdate: (order: OrderDetail) => void
}) {
  const [confirming, setConfirming] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [cancelling, setCancelling] = useState(false)

  // Keep the selected order fresh while it is open.
  useEffect(() => {
    let cancelled = false
    const id = window.setInterval(async () => {
      try {
        const fresh = await getOrder(order.id)
        if (!cancelled) onUpdate(fresh)
      } catch {
        /* transient poll failure: keep the last known state */
      }
    }, 12_000)
    return () => {
      cancelled = true
      window.clearInterval(id)
    }
  }, [order.id, onUpdate])

  const stageIndex = STAGES.findIndex((stage) => stage.key === order.status)
  const cancelled = order.status === 'CANCELLED'
  const canCancel = CANCELLABLE.has(order.status)

  const handleCancel = async () => {
    if (cancelling) return
    setCancelling(true)
    setActionError(null)
    try {
      const updated = await cancelOrder(order.id)
      onUpdate(updated)
      setConfirming(false)
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : 'Could not cancel the order.')
    } finally {
      setCancelling(false)
    }
  }

  return (
    <div className="panel rounded-2xl p-5 animate-fade-up">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold text-white">{order.restaurant_name ?? 'Order'}</h3>
          <p className="mt-0.5 font-mono text-[13px] text-ink-500">{order.order_number}</p>
        </div>
        <div className="flex items-center gap-2">
          <StatusPill status={order.status} />
          <span className="text-lg font-semibold tabular-nums text-white">{money(order.total)}</span>
        </div>
      </header>

      {/* Status timeline */}
      <div className="mt-5">
        {cancelled ? (
          <div className="flex items-start gap-3 rounded-xl border border-rose/35 bg-rose/10 px-4 py-3.5">
            <XCircle className="mt-0.5 h-4.5 w-4.5 shrink-0 text-rose" />
            <div>
              <p className="text-sm font-semibold text-rose">Order cancelled</p>
              {order.cancelled_at && (
                <p className="mt-0.5 text-[12.5px] text-ink-500">
                  {clockTime(order.cancelled_at)} · no longer being prepared
                </p>
              )}
            </div>
          </div>
        ) : (
          <ol className="space-y-0">
            {STAGES.map((stage, index) => {
              const done = stageIndex > index || stageIndex === -1 ? stageIndex !== -1 && index < stageIndex : false
              const current = index === stageIndex
              const Icon = stage.icon
              return (
                <li key={stage.key} className="flex gap-3">
                  <div className="flex flex-col items-center">
                    <span
                      className={`grid h-8 w-8 shrink-0 place-items-center rounded-full border transition ${
                        current
                          ? 'border-accent bg-accent text-white shadow-glow animate-pulse-soft'
                          : done
                            ? 'border-mint/50 bg-mint/15 text-mint'
                            : 'border-line bg-ink/60 text-ink-700'
                      }`}
                    >
                      {done && !current ? <Check className="h-4 w-4" /> : <Icon className="h-4 w-4" />}
                    </span>
                    {index < STAGES.length - 1 && (
                      <span
                        className={`my-0.5 w-px flex-1 ${done ? 'bg-mint/40' : 'bg-line'}`}
                        style={{ minHeight: 26 }}
                      />
                    )}
                  </div>
                  <div className={`pb-4 ${index === STAGES.length - 1 ? 'pb-0' : ''}`}>
                    <p
                      className={`text-sm font-medium ${
                        current ? 'text-white' : done ? 'text-ink-100' : 'text-ink-700'
                      }`}
                    >
                      {stage.label}
                    </p>
                    {current && order.eta_minutes != null && (
                      <p className="mt-0.5 text-[12.5px] text-ink-500">
                        Estimated ~{order.eta_minutes} min total
                      </p>
                    )}
                  </div>
                </li>
              )
            })}
          </ol>
        )}
      </div>

      {/* Meta */}
      <dl className="mt-4 grid grid-cols-1 gap-x-6 gap-y-2 border-t border-line pt-4 text-[13px] sm:grid-cols-2">
        <MetaRow label="Placed at" value={clockTime(order.placed_at)} />
        {order.accepted_at && <MetaRow label="Accepted at" value={clockTime(order.accepted_at)} />}
        {order.delivered_at && <MetaRow label="Delivered at" value={clockTime(order.delivered_at)} />}
        <MetaRow label="Delivery address" value={order.delivery_address ?? '—'} />
      </dl>

      {/* Items */}
      <div className="mt-4 border-t border-line pt-4">
        <h4 className="mb-2.5 text-xs font-semibold uppercase tracking-wider text-ink-500">
          Items
        </h4>
        <ul className="space-y-2">
          {order.items.map((item) => (
            <li key={item.dish_id} className="flex items-start justify-between gap-3 text-[13px]">
              <span className="flex min-w-0 items-start gap-2">
                <VegMark
                  type={item.veg_type === 'egg' ? 'egg' : item.veg_type === 'nonveg' ? 'nonveg' : 'veg'}
                  size={13}
                />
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
      </div>

      {/* Cancel */}
      {canCancel && (
        <div className="mt-5 border-t border-line pt-4">
          {actionError && (
            <div className="mb-3">
              <ErrorBanner message={actionError} />
            </div>
          )}
          {confirming ? (
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="text-[13px] text-ink-300">Cancel this order?</span>
              <button
                type="button"
                onClick={() => void handleCancel()}
                disabled={cancelling}
                className="flex items-center gap-1.5 rounded-xl bg-rose px-3.5 py-2 text-[13px] font-semibold text-white transition hover:brightness-110 disabled:opacity-60"
              >
                {cancelling ? <Spinner className="h-3.5 w-3.5" /> : <Ban className="h-3.5 w-3.5" />}
                {cancelling ? 'Cancelling…' : 'Yes, cancel order'}
              </button>
              <button
                type="button"
                onClick={() => {
                  setConfirming(false)
                  setActionError(null)
                }}
                className="rounded-xl border border-line px-3.5 py-2 text-[13px] font-medium text-ink-300 transition hover:text-white"
              >
                Keep order
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => setConfirming(true)}
              className="rounded-xl border border-rose/40 px-3.5 py-2 text-[13px] font-medium text-rose transition hover:bg-rose/10"
            >
              Cancel order
            </button>
          )}
        </div>
      )}
    </div>
  )
}

function MetaRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-3 sm:block">
      <dt className="text-ink-700">{label}</dt>
      <dd className="text-ink-100 sm:mt-0.5">{value}</dd>
    </div>
  )
}
