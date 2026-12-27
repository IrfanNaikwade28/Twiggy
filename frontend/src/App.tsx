import { AuthProvider, useAuth } from './state/AuthContext'
import { CartProvider } from './state/CartContext'
import { ChatProvider } from './state/ChatContext'
import { AppShell } from './components/layout/AppShell'
import { AuthScreen } from './components/auth/AuthScreen'
import { Logo } from './components/ui/Logo'

function Root() {
  const { status } = useAuth()

  if (status === 'loading') {
    return (
      <div className="grid h-full place-items-center bg-ink">
        <div className="flex flex-col items-center gap-4 animate-fade-up">
          <Logo />
          <span className="h-1 w-32 overflow-hidden rounded-full bg-panel-2">
            <span className="block h-full w-1/3 animate-shimmer rounded-full bg-gradient-to-r from-accent via-violet to-teal" />
          </span>
        </div>
      </div>
    )
  }

  if (status === 'anon') return <AuthScreen />

  // Providers that need an authenticated session mount only when signed in.
  return (
    <CartProvider>
      <ChatProvider>
        <AppShell />
      </ChatProvider>
    </CartProvider>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <Root />
    </AuthProvider>
  )
}
