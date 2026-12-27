import { MessageSquarePlus, User, Package, LogOut, X, Clock3 } from 'lucide-react'
import { Logo } from '../ui/Logo'
import { useChat } from '../../state/ChatContext'
import { useAuth } from '../../state/AuthContext'
import { relativeTime } from '../../lib/format'
import type { View } from './AppShell'

interface SidebarProps {
  view: View
  onNavigate: (view: View) => void
  onCloseDrawer?: () => void
  drawer?: boolean
}

export function Sidebar({ view, onNavigate, onCloseDrawer, drawer = false }: SidebarProps) {
  const { conversations, titles, activeId, startNew, openConversation, historyLoading } = useChat()
  const { profile, signOut } = useAuth()

  const handleNewChat = () => {
    startNew()
    onNavigate('chat')
    onCloseDrawer?.()
  }

  return (
    <div className="flex h-full w-[276px] shrink-0 flex-col border-r border-line bg-navy">
      {/* Brand + close (drawers) */}
      <div className="flex items-center justify-between px-4 pb-3 pt-4">
        <Logo showTagline />
        {drawer && (
          <button
            type="button"
            onClick={onCloseDrawer}
            aria-label="Close menu"
            className="rounded-lg p-1.5 text-ink-500 transition hover:bg-panel-2 hover:text-white"
          >
            <X className="h-4.5 w-4.5" />
          </button>
        )}
      </div>

      {/* New chat */}
      <div className="px-3 pb-2">
        <button
          type="button"
          onClick={handleNewChat}
          className="flex w-full items-center justify-center gap-2 rounded-xl bg-accent px-4 py-2.5 text-sm font-semibold text-white shadow-[0_8px_24px_-10px_rgba(61,90,254,0.8)] transition hover:bg-accent-soft active:scale-[0.98]"
        >
          <MessageSquarePlus className="h-4 w-4" />
          New chat
        </button>
      </div>

      {/* History */}
      <nav className="scroll-thin min-h-0 flex-1 overflow-y-auto px-3 py-2" aria-label="Chat history">
        <div className="px-1.5 pb-2 text-[11px] font-semibold uppercase tracking-wider text-ink-700">
          Recent chats
        </div>
        {conversations.length === 0 && (
          <div className="px-1.5 py-2 text-[13px] leading-relaxed text-ink-700">
            {historyLoading ? 'Loading…' : 'Your conversations will appear here.'}
          </div>
        )}
        <ul className="space-y-1">
          {conversations.map((conversation) => {
            const active = conversation.id === activeId && view === 'chat'
            const title = titles[conversation.id] ?? `${conversation.message_count} messages`
            return (
              <li key={conversation.id}>
                <button
                  type="button"
                  onClick={() => {
                    void openConversation(conversation.id)
                    onNavigate('chat')
                    onCloseDrawer?.()
                  }}
                  className={`group flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left transition ${
                    active
                      ? 'bg-panel-2 text-white shadow-[inset_0_0_0_1px_var(--color-line-bright)]'
                      : 'text-ink-300 hover:bg-panel/70 hover:text-white'
                  }`}
                >
                  <Clock3
                    className={`h-3.5 w-3.5 shrink-0 ${active ? 'text-accent-soft' : 'text-ink-700'}`}
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] font-medium">{title}</span>
                    <span className="block text-[11px] text-ink-700">
                      {relativeTime(conversation.updated_at)}
                      {conversation.confirmation_state === 'awaiting' ||
                      conversation.confirmation_state === 'awaiting_extra'
                        ? ' · approval pending'
                        : ''}
                    </span>
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      </nav>

      {/* Footer: profile + nav */}
      <div className="border-t border-line p-3">
        <button
          type="button"
          onClick={() => {
            onNavigate('orders')
            onCloseDrawer?.()
          }}
          className={`mb-1 flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm transition ${
            view === 'orders'
              ? 'bg-panel-2 text-white'
              : 'text-ink-300 hover:bg-panel/70 hover:text-white'
          }`}
        >
          <Package className="h-4 w-4 text-ink-500" />
          Orders
        </button>
        <button
          type="button"
          onClick={() => {
            onNavigate('profile')
            onCloseDrawer?.()
          }}
          className={`mb-2 flex w-full items-center gap-2.5 rounded-xl px-3 py-2 text-sm transition ${
            view === 'profile'
              ? 'bg-panel-2 text-white'
              : 'text-ink-300 hover:bg-panel/70 hover:text-white'
          }`}
        >
          <User className="h-4 w-4 text-ink-500" />
          Profile & settings
        </button>

        <div className="flex items-center gap-2.5 rounded-xl bg-panel/60 px-3 py-2.5">
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-gradient-to-br from-accent to-violet text-[13px] font-bold text-white">
            {(profile?.city ?? 'G').charAt(0).toUpperCase()}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[13px] font-medium capitalize text-white">
              {profile?.city ?? '—'}
            </span>
            <span className="block truncate text-[11px] capitalize text-ink-500">
              {profile?.diet ?? ''} · {profile?.allergens?.length ?? 0} allergen
              {profile?.allergens?.length === 1 ? '' : 's'} avoided
            </span>
          </span>
          <button
            type="button"
            onClick={() => void signOut()}
            title="Sign out"
            aria-label="Sign out"
            className="rounded-lg p-1.5 text-ink-500 transition hover:bg-panel-2 hover:text-rose"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  )
}
