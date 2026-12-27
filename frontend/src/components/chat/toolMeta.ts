/** Presentation metadata for MCP tool calls (icon, label, quick summary). */

import {
  BadgeCheck,
  BookOpen,
  ClipboardList,
  MapPin,
  Pencil,
  Search,
  ShoppingCart,
  ShoppingBag,
  Trash2,
  Wrench,
  XCircle,
  type LucideIcon,
} from 'lucide-react'
import type { ToolUi } from '../../state/ChatContext'
import { money } from '../../lib/format'

interface Meta {
  label: string
  icon: LucideIcon
  tint: string
}

const META: Record<string, Meta> = {
  search_restaurants: {
    label: 'Search restaurants',
    icon: Search,
    tint: 'text-accent-soft bg-accent/15 border-accent/30',
  },
  get_menu: {
    label: 'Read menu',
    icon: BookOpen,
    tint: 'text-violet bg-violet/15 border-violet/30',
  },
  add_to_cart: {
    label: 'Add to cart',
    icon: ShoppingCart,
    tint: 'text-teal bg-teal/15 border-teal/30',
  },
  update_cart_item: {
    label: 'Update cart item',
    icon: Pencil,
    tint: 'text-teal bg-teal/15 border-teal/30',
  },
  remove_from_cart: {
    label: 'Remove from cart',
    icon: Trash2,
    tint: 'text-rose bg-rose/15 border-rose/30',
  },
  view_cart: {
    label: 'View cart',
    icon: ShoppingBag,
    tint: 'text-amber bg-amber/15 border-amber/30',
  },
  preview_order: {
    label: 'Preview order',
    icon: ClipboardList,
    tint: 'text-amber bg-amber/15 border-amber/30',
  },
  place_order: {
    label: 'Place order',
    icon: BadgeCheck,
    tint: 'text-mint bg-mint/15 border-mint/30',
  },
  track_order: {
    label: 'Track order',
    icon: MapPin,
    tint: 'text-accent-soft bg-accent/15 border-accent/30',
  },
  cancel_order: {
    label: 'Cancel order',
    icon: XCircle,
    tint: 'text-rose bg-rose/15 border-rose/30',
  },
}

const FALLBACK: Meta = {
  label: 'Run tool',
  icon: Wrench,
  tint: 'text-ink-300 bg-panel-2 border-line',
}

export function toolMeta(name: string): Meta {
  return META[name] ?? { ...FALLBACK, label: humanize(name) }
}

export function humanize(name: string): string {
  return name
    .split('_')
    .filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ')
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

function listAt(result: unknown, ...keys: string[]): unknown[] | null {
  const record = asRecord(result)
  if (!record) return null
  for (const key of keys) {
    const value = record[key]
    if (Array.isArray(value)) return value
  }
  return null
}

/** Best-effort one-line description of what a tool call did. */
export function toolSummary(tool: ToolUi): string | null {
  const args = asRecord(tool.args) ?? {}
  const done = tool.status === 'done'

  switch (tool.name) {
    case 'search_restaurants': {
      const filters: string[] = []
      if (typeof args.city === 'string') filters.push(args.city)
      if (typeof args.cuisine === 'string') filters.push(args.cuisine)
      if (args.veg === true) filters.push('veg only')
      if (args.open_only === true) filters.push('open now')
      const restaurants = done ? listAt(tool.result, 'items', 'restaurants') : null
      const found = restaurants ? `${restaurants.length} found` : 'searching'
      return filters.length ? `${found} · ${filters.join(' · ')}` : found
    }
    case 'get_menu': {
      const record = asRecord(tool.result)
      const restaurant = asRecord(record?.restaurant)
      const dishes = listAt(tool.result, 'dishes')
      const name = typeof restaurant?.name === 'string' ? restaurant.name : null
      if (dishes) return `${dishes.length} dishes${name ? ` · ${name}` : ''}`
      const id = typeof args.restaurant_id === 'string' ? args.restaurant_id : null
      return id ? `Restaurant ${id}` : null
    }
    case 'add_to_cart':
    case 'update_cart_item': {
      const quantity = typeof args.quantity === 'number' ? args.quantity : 1
      const items = listAt(tool.result, 'items') ?? []
      const hit = items
        .map(asRecord)
        .find((item) => item && item.dish_id === args.dish_id)
      const name = hit && typeof hit.name === 'string' ? hit.name : null
      const suffix = tool.name === 'update_cart_item' ? ` → qty ${quantity}` : ''
      return `${quantity}× ${name ?? String(args.dish_id ?? 'item')}${suffix}`
    }
    case 'remove_from_cart':
      return `Removed ${String(args.dish_id ?? 'item')}`
    case 'view_cart': {
      const record = asRecord(tool.result)
      if (record && typeof record.subtotal === 'number') {
        const count = typeof record.item_count === 'number' ? record.item_count : null
        return count != null ? `${count} item${count === 1 ? '' : 's'} · ${money(record.subtotal)}` : money(record.subtotal)
      }
      return null
    }
    case 'preview_order': {
      const record = asRecord(tool.result)
      if (record && typeof record.subtotal === 'number') {
        const extra = record.requires_extra_confirmation === true ? ' · extra confirmation' : ''
        return `${money(record.subtotal)}${extra}`
      }
      return null
    }
    case 'place_order':
    case 'track_order':
    case 'cancel_order': {
      const record = asRecord(tool.result)
      const number = record && typeof record.order_number === 'string' ? record.order_number : null
      const state = record && typeof record.status === 'string' ? record.status : null
      if (number && state) return `${number} · ${state.replace(/_/g, ' ').toLowerCase()}`
      return number ?? (state ? state.replace(/_/g, ' ').toLowerCase() : null)
    }
    default:
      return null
  }
}
