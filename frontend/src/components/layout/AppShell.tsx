import { useEffect, useState } from 'react'
import { X } from 'lucide-react'
import { Sidebar } from './Sidebar'
import { Header } from './Header'
import { ChatView } from '../chat/ChatView'
import { OrdersView } from '../orders/OrdersView'
import { ProfileView } from '../profile/ProfileView'
import { CartPanel } from '../cart/CartPanel'
import { useCart } from '../../state/CartContext'

export type View = 'chat' | 'orders' | 'profile'

export function AppShell() {
  const [view, setView] = useState<View>('chat')
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [cartOpen, setCartOpen] = useState(false)
  const { refresh } = useCart()

  // A placed order empties the cart server-side; make sure the panel reflects
  // it as soon as we navigate to Orders.
  useEffect(() => {
    if (view === 'orders') void refresh()
  }, [view, refresh])

  // Lock body scroll while a drawer is open.
  useEffect(() => {
    document.body.style.overflow = sidebarOpen || cartOpen ? 'hidden' : ''
    return () => {
      document.body.style.overflow = ''
    }
  }, [sidebarOpen, cartOpen])

  return (
    <div className="flex h-full w-full overflow-hidden bg-ink">
      {/* Desktop sidebar */}
      <div className="hidden lg:flex">
        <Sidebar view={view} onNavigate={setView} />
      </div>

      {/* Mobile sidebar drawer */}
      {sidebarOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden" role="dialog" aria-modal="true">
          <div
            className="absolute inset-0 bg-black/70 backdrop-blur-sm animate-fade-up"
            onClick={() => setSidebarOpen(false)}
          />
          <div className="relative h-full animate-[fade-up_0.25s_cubic-bezier(0.22,1,0.36,1)]">
            <Sidebar
              view={view}
              onNavigate={setView}
              onCloseDrawer={() => setSidebarOpen(false)}
              drawer
            />
          </div>
        </div>
      )}

      {/* Main column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <Header
          view={view}
          onNavigate={setView}
          onOpenSidebar={() => setSidebarOpen(true)}
          onOpenCart={() => setCartOpen(true)}
        />
        <main className="relative min-w-0 flex-1 overflow-hidden bg-navy">
          {view === 'chat' && <ChatView onNavigate={setView} />}
          {view === 'orders' && <OrdersView />}
          {view === 'profile' && <ProfileView />}
        </main>
      </div>

      {/* Desktop cart panel (chat view only, wide screens) */}
      {view === 'chat' && (
        <aside className="hidden w-[344px] shrink-0 border-l border-line bg-navy xl:flex xl:flex-col">
          <CartPanel />
        </aside>
      )}

      {/* Mobile cart drawer */}
      {cartOpen && view === 'chat' && (
        <div className="fixed inset-0 z-40 flex justify-end xl:hidden" role="dialog" aria-modal="true">
          <div
            className="absolute inset-0 bg-black/70 backdrop-blur-sm animate-fade-up"
            onClick={() => setCartOpen(false)}
          />
          <div className="relative flex h-full w-full max-w-[380px] flex-col border-l border-line bg-navy animate-[fade-up_0.25s_cubic-bezier(0.22,1,0.36,1)]">
            <button
              type="button"
              onClick={() => setCartOpen(false)}
              aria-label="Close cart"
              className="absolute right-3 top-3 z-10 rounded-lg p-1.5 text-ink-500 transition hover:bg-panel-2 hover:text-white"
            >
              <X className="h-4.5 w-4.5" />
            </button>
            <CartPanel onPlaced={() => setCartOpen(false)} />
          </div>
        </div>
      )}
    </div>
  )
}
