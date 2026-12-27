import { useEffect, useRef } from 'react'
import { useChat } from '../../state/ChatContext'
import { MessageBubble } from './MessageBubble'
import type { OrderDetail } from '../../types'

interface MessageListProps {
  onOrderPlaced: (order: OrderDetail) => void
  onTrack: () => void
}

/** Scrollable message list with stick-to-bottom while the user is at the end. */
export function MessageList({ onOrderPlaced, onTrack }: MessageListProps) {
  const { messages } = useChat()
  const containerRef = useRef<HTMLDivElement>(null)
  const stickToBottom = useRef(true)

  useEffect(() => {
    const el = containerRef.current
    if (!el || !stickToBottom.current) return
    el.scrollTop = el.scrollHeight
  }, [messages])

  const handleScroll = () => {
    const el = containerRef.current
    if (!el) return
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight
    stickToBottom.current = distance < 160
  }

  return (
    <div
      ref={containerRef}
      onScroll={handleScroll}
      className="scroll-thin min-h-0 flex-1 overflow-y-auto"
    >
      <div className="mx-auto w-full max-w-3xl space-y-1 py-4">
        {messages.map((message) => (
          <MessageBubble
            key={message.key}
            message={message}
            onOrderPlaced={onOrderPlaced}
            onTrack={onTrack}
          />
        ))}
      </div>
    </div>
  )
}
