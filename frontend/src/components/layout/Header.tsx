import { useEffect, useRef, useState } from 'react'
import { MapPin, Menu, ShoppingBag, User, Package, LogOut, ChevronDown } from 'lucide-react'
import { useAuth } from '../../state/AuthContext'
import { useCart } from '../../state/CartContext'
import { shortAddress } from '../../lib/format'
import type { View } from './AppShell'

interface HeaderProps {
  view: View
  onNavigate: (view: View) => void
  onOpenSidebar: () => void
  onOpenCart: () => void
}

const TITLES: Record<View, string> = {
  chat: 'Genie',
  orders: 'Your orders',
  profile: 'Profile & settings',
}

export function Header({ view, onNavigate, onOpenSidebar, onOpenCart }: HeaderProps) {
  const { profile, signOut } = useAuth()
  const { cart } = useCart()
  const [menuOpen, setMenuOpen] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)

  // Close the avatar menu on outside click or Escape.
  useEffect(() => {
    if (!menuOpen) return
    const onDown = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) setMenuOpen(false)
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMenuOpen(false)
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [menuOpen])

  const itemCount = cart?.item_count ?? 0
  const showCartButton = view === 'chat'

  return (
    <header className="glass z-20 flex h-14 shrink-0 items-center gap-3 border-b border-line px-3 sm:px-4">
      {/* Mobile: drawer trigger */}
      <button
        type="button"
        onClick={onOpenSidebar}
        aria-label="Open menu"
        className="rounded-lg p-2 text-ink-300 transition hover:bg-panel-2 hover:text-white lg:hidden"
      >
        <Menu className="h-5 w-5" />
      </button>

      <h1 className="min-w-0 truncate text-[15px] font-semibold text-white">{TITLES[view]}</h1>

      {/* Delivery location */}
      <button
        type="button"
        onClick={() => onNavigate('profile')}
        title="Change delivery location"
        className="ml-1 hidden min-w-0 max-w-[340px] items-center gap-1.5 rounded-full border border-line bg-panel/70 px-3 py-1.5 text-xs text-ink-300 transition hover:border-line-bright hover:text-white sm:flex"
      >
        <MapPin className="h-3.5 w-3.5 shrink-0 text-accent-soft" />
        <span className="truncate">
          {shortAddress(profile?.address, profile?.city ?? 'Set your city')}
        </span>
      </button>

      <div className="flex-1" />

      {/* Cart indicator */}
      {showCartButton && (
        <button
          type="button"
          onClick={onOpenCart}
          aria-label={`Open cart, ${itemCount} items`}
          className="relative rounded-xl border border-line bg-panel/70 p-2 text-ink-300 transition hover:border-line-bright hover:text-white xl:hidden"
        >
          <ShoppingBag className="h-4.5 w-4.5" />
          {itemCount > 0 && (
            <span className="absolute -right-1.5 -top-1.5 grid h-4.5 min-w-4.5 place-items-center rounded-full bg-accent px-1 text-[10px] font-bold text-white">
              {itemCount > 99 ? '99+' : itemCount}
            </span>
          )}
        </button>
      )}

      {/* Avatar menu */}
      <div className="relative" ref={menuRef}>
        <button
          type="button"
          onClick={() => setMenuOpen((open) => !open)}
          aria-label="Account menu"
          aria-expanded={menuOpen}
          className="flex items-center gap-1 rounded-xl border border-line bg-panel/70 p-1.5 pr-2 transition hover:border-line-bright"
        >
          <span className="grid h-7 w-7 place-items-center rounded-lg bg-gradient-to-br from-accent to-violet text-xs font-bold text-white">
            {(profile?.city ?? 'G').charAt(0).toUpperCase()}
          </span>
          <ChevronDown className="h-3.5 w-3.5 text-ink-500" />
        </button>

        {menuOpen && (
          <div className="absolute right-0 top-[calc(100%+8px)] z-30 w-52 overflow-hidden rounded-2xl border border-line bg-panel p-1.5 shadow-panel animate-pop">
            <div className="border-b border-line px-3 py-2.5">
              <div className="truncate text-sm font-medium text-white">{profile?.city ?? '—'}</div>
              <div className="truncate text-xs capitalize text-ink-500">
                {profile?.diet} diet{profile?.budget ? ` · ₹${profile.budget} budget` : ''}
              </div>
            </div>
            <button
              type="button"
              onClick={() => {
                setMenuOpen(false)
                onNavigate('profile')
              }}
              className="mt-1 flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-ink-300 transition hover:bg-panel-2 hover:text-white"
            >
              <User className="h-4 w-4" /> Profile & settings
            </button>
            <button
              type="button"
              onClick={() => {
                setMenuOpen(false)
                onNavigate('orders')
              }}
              className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-ink-300 transition hover:bg-panel-2 hover:text-white"
            >
              <Package className="h-4 w-4" /> Orders
            </button>
            <button
              type="button"
              onClick={() => {
                setMenuOpen(false)
                void signOut()
              }}
              className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-ink-300 transition hover:bg-rose/10 hover:text-rose"
            >
              <LogOut className="h-4 w-4" /> Sign out
            </button>
          </div>
        )}
      </div>
    </header>
  )
}
