import { useChat } from '../../state/ChatContext'
import { useCart } from '../../state/CartContext'
import { WelcomeScreen } from './WelcomeScreen'
import { MessageList } from './MessageList'
import { Composer } from './Composer'
import type { OrderDetail } from '../../types'
import type { View } from '../layout/AppShell'

export function ChatView({ onNavigate }: { onNavigate: (view: View) => void }) {
  const { messages, send, streaming, applyConversationState, refreshConversations } = useChat()
  const { refresh: refreshCart } = useCart()

  const handleOrderPlaced = (order: OrderDetail) => {
    // The confirmation is consumed server-side: flip the conversation state,
    // drop the (now empty) cart and refresh the history list.
    applyConversationState({
      confirmation_state: 'approved',
      pending_confirmation_id: null,
      pending_total: null,
      pending_requires_extra: false,
      pending_expires_at: null,
      approved_at: order.placed_at,
    })
    void refreshCart()
    void refreshConversations()
  }

  return (
    <div className="flex h-full flex-col">
      {messages.length === 0 ? (
        <div className="scroll-thin min-h-0 flex-1 overflow-y-auto bg-aurora">
          <WelcomeScreen onPick={send} />
        </div>
      ) : (
        <MessageList
          onOrderPlaced={handleOrderPlaced}
          onTrack={() => onNavigate('orders')}
        />
      )}
      <Composer onSend={send} disabled={streaming} />
    </div>
  )
}
