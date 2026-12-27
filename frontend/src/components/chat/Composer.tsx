import { useRef, useState, type KeyboardEvent } from 'react'
import { ArrowUp, Square } from 'lucide-react'

interface ComposerProps {
  onSend: (text: string) => void
  disabled: boolean
}

const MAX_LENGTH = 4000

export function Composer({ onSend, disabled }: ComposerProps) {
  const [value, setValue] = useState('')
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  const resize = () => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`
  }

  const submit = () => {
    const text = value.trim()
    if (!text || disabled) return
    onSend(text)
    setValue('')
    requestAnimationFrame(resize)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      submit()
    }
  }

  return (
    <div className="border-t border-line bg-navy/95 px-3 pb-4 pt-3 sm:px-6">
      <div className="mx-auto flex w-full max-w-3xl items-end gap-2 rounded-2xl border border-line bg-panel px-3 py-2 shadow-panel transition focus-within:border-accent/60 focus-within:shadow-glow">
        <textarea
          ref={textareaRef}
          rows={1}
          value={value}
          maxLength={MAX_LENGTH}
          onChange={(e) => {
            setValue(e.target.value)
            resize()
          }}
          onKeyDown={onKeyDown}
          placeholder={disabled ? 'Genie is responding…' : 'Order something…  (Enter to send)'}
          aria-label="Message Genie"
          className="scroll-thin max-h-40 min-h-[40px] flex-1 resize-none bg-transparent px-1 py-2 text-sm leading-relaxed text-white placeholder:text-ink-700 focus:outline-none"
        />
        <button
          type="button"
          onClick={submit}
          disabled={disabled || !value.trim()}
          aria-label={disabled ? 'Generating response' : 'Send message'}
          className={`grid h-9 w-9 shrink-0 place-items-center rounded-xl transition ${
            disabled || !value.trim()
              ? 'bg-panel-2 text-ink-700'
              : 'bg-accent text-white shadow-[0_8px_20px_-8px_rgba(61,90,254,0.9)] hover:bg-accent-soft active:scale-95'
          }`}
        >
          {disabled ? <Square className="h-3.5 w-3.5 fill-current" /> : <ArrowUp className="h-4.5 w-4.5" />}
        </button>
      </div>
      <div className="mx-auto mt-1.5 flex max-w-3xl justify-between px-1 text-[10.5px] text-ink-700">
        <span>Genie can make mistakes — review your cart before ordering.</span>
        <span className="tabular-nums">{value.length}/{MAX_LENGTH}</span>
      </div>
    </div>
  )
}
