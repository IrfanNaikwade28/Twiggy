import ReactMarkdown from 'react-markdown'
import type { UiMessage } from '../../state/ChatContext'
import { ToolTimeline } from './ToolTimeline'
import { ToolCards } from '../cards/ToolCards'
import { ApprovalCard } from './ApprovalCard'
import { ThinkingDots, ErrorBanner } from '../ui/Feedback'
import type { OrderDetail } from '../../types'

interface MessageBubbleProps {
  message: UiMessage
  onOrderPlaced: (order: OrderDetail) => void
  onTrack: () => void
}

export function MessageBubble({ message, onOrderPlaced, onTrack }: MessageBubbleProps) {
  if (message.role === 'user') {
    return (
      <div className="flex justify-end px-4 py-2.5 sm:px-6">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-gradient-to-br from-accent to-violet px-4 py-2.5 text-[14.5px] leading-relaxed text-white shadow-[0_10px_30px_-16px_rgba(61,90,254,0.9)] animate-fade-up sm:max-w-[70%]">
          <span className="whitespace-pre-wrap break-words">{message.text}</span>
        </div>
      </div>
    )
  }

  const awaiting =
    message.state?.confirmation_state === 'awaiting' ||
    message.state?.confirmation_state === 'awaiting_extra'
  const approved = message.state?.confirmation_state === 'approved'

  return (
    <div className="flex gap-3 px-4 py-2.5 sm:px-6">
      <span className="mt-1 grid h-8 w-8 shrink-0 place-items-center overflow-hidden rounded-full border border-line bg-panel">
        <img src="/genie-mascot.png" alt="" aria-hidden className="h-7 w-7 object-cover" />
      </span>

      <div className="min-w-0 flex-1 space-y-3">
        {message.tools.length > 0 && <ToolTimeline tools={message.tools} />}

        {message.status === 'streaming' && !message.text && <ThinkingDots />}

        {message.text && (
          <div className="md animate-fade-up">
            <ReactMarkdown>{message.text}</ReactMarkdown>
          </div>
        )}

        <ToolCards tools={message.tools} />

        {message.state && (awaiting || approved) && (
          <ApprovalCard state={message.state} onPlaced={onOrderPlaced} onTrack={onTrack} />
        )}

        {message.status === 'error' && (
          <ErrorBanner
            message={message.errorMessage ?? 'The assistant could not respond. Please try again.'}
          />
        )}

        {message.status === 'streaming' && message.text && (
          <span className="inline-block h-4 w-2 translate-y-0.5 animate-pulse-soft rounded-sm bg-accent-soft" />
        )}
      </div>
    </div>
  )
}
