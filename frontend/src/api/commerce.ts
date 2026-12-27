/** Commerce endpoints (backend/app/api/{restaurants,cart,orders}.py). */

import { apiFetch } from './client'
import type {
  CartResponse,
  DishOut,
  MenuResponse,
  OrderDetail,
  OrderListResponse,
  OrderPreviewResponse,
  RestaurantListResponse,
} from '../types'

function query(params: Record<string, string | number | boolean | undefined | null>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '' || value === false) continue
    search.set(key, String(value))
  }
  const qs = search.toString()
  return qs ? `?${qs}` : ''
}

export interface RestaurantQuery {
  city?: string
  cuisine?: string
  veg?: boolean
  price_band?: number
  min_price_band?: number
  max_price_band?: number
  min_rating?: number
  max_eta?: number
  open_only?: boolean
  page?: number
  page_size?: number
}

export function searchRestaurants(q: RestaurantQuery = {}): Promise<RestaurantListResponse> {
  return apiFetch<RestaurantListResponse>(`/api/restaurants${query({ ...q })}`)
}

export interface MenuQuery {
  diet?: string
  veg_only?: boolean
  exclude_allergens?: string[]
  min_price?: number
  max_price?: number
}

export function getMenu(restaurantId: string, q: MenuQuery = {}): Promise<MenuResponse> {
  const params: Record<string, string | number | boolean | undefined> = {
    diet: q.diet,
    veg_only: q.veg_only,
    min_price: q.min_price,
    max_price: q.max_price,
  }
  let qs = query(params)
  for (const allergen of q.exclude_allergens ?? []) {
    qs += `${qs ? '&' : '?'}exclude_allergen=${encodeURIComponent(allergen)}`
  }
  return apiFetch<MenuResponse>(`/api/restaurants/${restaurantId}/menu${qs}`)
}

// ---------------------------------------------------------------------------
// Cart
// ---------------------------------------------------------------------------

export function getCart(): Promise<CartResponse> {
  return apiFetch<CartResponse>('/api/cart')
}

export function addCartItem(dishId: string, quantity = 1): Promise<CartResponse> {
  return apiFetch<CartResponse>('/api/cart/items', {
    method: 'POST',
    body: { dish_id: dishId, quantity },
  })
}

export function updateCartItem(dishId: string, quantity: number): Promise<CartResponse> {
  return apiFetch<CartResponse>(`/api/cart/items/${dishId}`, {
    method: 'PATCH',
    body: { quantity },
  })
}

export function removeCartItem(dishId: string): Promise<CartResponse> {
  return apiFetch<CartResponse>(`/api/cart/items/${dishId}`, { method: 'DELETE' })
}

export function clearCart(): Promise<CartResponse> {
  return apiFetch<CartResponse>('/api/cart', { method: 'DELETE' })
}

// ---------------------------------------------------------------------------
// Orders
// ---------------------------------------------------------------------------

export function previewOrder(): Promise<OrderPreviewResponse> {
  return apiFetch<OrderPreviewResponse>('/api/orders/preview', { method: 'POST' })
}

export function placeOrder(confirmationId: string): Promise<OrderDetail> {
  return apiFetch<OrderDetail>('/api/orders', {
    method: 'POST',
    body: { confirmation_id: confirmationId },
  })
}

export function listOrders(): Promise<OrderListResponse> {
  return apiFetch<OrderListResponse>('/api/orders')
}

export function getOrder(orderId: number): Promise<OrderDetail> {
  return apiFetch<OrderDetail>(`/api/orders/${orderId}`)
}

export function cancelOrder(orderId: number): Promise<OrderDetail> {
  return apiFetch<OrderDetail>(`/api/orders/${orderId}/cancel`, { method: 'POST' })
}

export type { DishOut }
