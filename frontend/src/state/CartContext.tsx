import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import * as commerce from '../api/commerce'
import { ApiError } from '../api/client'
import type { CartResponse } from '../types'
import { useAuth } from './AuthContext'

interface CartContextValue {
  cart: CartResponse | null
  loading: boolean
  /** Cart-level load failure (shown in the panel). */
  error: string | null
  /** True while a mutation is in flight (buttons show spinners). */
  busy: boolean
  /** Returns an error message for the caller to display inline, or null on success. */
  add: (dishId: string, quantity?: number) => Promise<string | null>
  setQty: (dishId: string, quantity: number) => Promise<string | null>
  remove: (dishId: string) => Promise<string | null>
  clear: () => Promise<string | null>
  refresh: () => Promise<void>
}

const CartContext = createContext<CartContextValue | null>(null)

function messageOf(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error) return error.message
  return 'Something went wrong. Please try again.'
}

export function CartProvider({ children }: { children: ReactNode }) {
  const { status } = useAuth()
  const [cart, setCart] = useState<CartResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  const refresh = useCallback(async () => {
    if (status !== 'authed') return
    setLoading(true)
    try {
      const next = await commerce.getCart()
      if (mounted.current) {
        setCart(next)
        setError(null)
      }
    } catch (err) {
      if (mounted.current) setError(messageOf(err))
    } finally {
      if (mounted.current) setLoading(false)
    }
  }, [status])

  // Load the cart whenever a session starts.
  useEffect(() => {
    if (status === 'authed') void refresh()
    else setCart(null)
  }, [status, refresh])

  const mutate = useCallback(
    async (action: () => Promise<CartResponse>): Promise<string | null> => {
      setBusy(true)
      try {
        const next = await action()
        if (mounted.current) {
          setCart(next)
          setError(null)
        }
        return null
      } catch (err) {
        return messageOf(err)
      } finally {
        if (mounted.current) setBusy(false)
      }
    },
    [],
  )

  const add = useCallback(
    (dishId: string, quantity = 1) => mutate(() => commerce.addCartItem(dishId, quantity)),
    [mutate],
  )
  const setQty = useCallback(
    (dishId: string, quantity: number) => mutate(() => commerce.updateCartItem(dishId, quantity)),
    [mutate],
  )
  const remove = useCallback(
    (dishId: string) => mutate(() => commerce.removeCartItem(dishId)),
    [mutate],
  )
  const clear = useCallback(() => mutate(() => commerce.clearCart()), [mutate])

  const value = useMemo<CartContextValue>(
    () => ({ cart, loading, error, busy, add, setQty, remove, clear, refresh }),
    [cart, loading, error, busy, add, setQty, remove, clear, refresh],
  )

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>
}

export function useCart(): CartContextValue {
  const ctx = useContext(CartContext)
  if (!ctx) throw new Error('useCart must be used within CartProvider')
  return ctx
}
