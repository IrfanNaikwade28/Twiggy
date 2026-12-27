import { Loader2 } from 'lucide-react'

export function Spinner({ className = 'h-4 w-4' }: { className?: string }) {
  return <Loader2 className={`${className} animate-spin`} aria-hidden />
}

export function ThinkingDots({ label }: { label?: string }) {
  return (
    <div className="flex items-center gap-2.5 text-sm text-ink-500" role="status">
      <span className="flex gap-1">
        <span className="h-1.5 w-1.5 animate-[pulse-soft_1.2s_ease-in-out_infinite] rounded-full bg-accent-soft" />
        <span className="h-1.5 w-1.5 animate-[pulse-soft_1.2s_ease-in-out_0.2s_infinite] rounded-full bg-violet" />
        <span className="h-1.5 w-1.5 animate-[pulse-soft_1.2s_ease-in-out_0.4s_infinite] rounded-full bg-teal" />
      </span>
      <span className="shimmer-text">{label ?? 'Genie is thinking…'}</span>
    </div>
  )
}

export function ErrorBanner({
  message,
  onRetry,
}: {
  message: string
  onRetry?: () => void
}) {
  return (
    <div className="flex items-start justify-between gap-3 rounded-xl border border-rose/30 bg-rose/10 px-3.5 py-2.5 text-sm text-rose">
      <span className="min-w-0">{message}</span>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="shrink-0 font-medium text-white underline underline-offset-2 hover:text-rose"
        >
          Retry
        </button>
      )}
    </div>
  )
}
