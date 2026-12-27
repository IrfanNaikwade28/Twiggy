import { ArrowUpRight } from 'lucide-react'

const SUGGESTIONS: { text: string; dot: string }[] = [
  { text: 'Find Jain food near me', dot: 'bg-teal' },
  { text: 'Something spicy under ₹300', dot: 'bg-amber' },
  { text: 'Find vegetarian restaurants in Pune', dot: 'bg-violet' },
]

export function WelcomeScreen({ onPick }: { onPick: (text: string) => void }) {
  return (
    <div className="flex min-h-full flex-col items-center justify-center px-5 py-10 text-center animate-fade-up">
      <img
        src="/genie-mascot.png"
        alt=""
        aria-hidden
        className="w-32 drop-shadow-[0_0_60px_rgba(61,90,254,0.55)] sm:w-40"
      />
      <h2 className="mt-5 text-2xl font-semibold tracking-tight text-white sm:text-3xl">
        Twiggy <span className="text-gradient">Genie</span>
      </h2>
      <p className="mt-2 max-w-md text-sm leading-relaxed text-ink-500 sm:text-[15px]">
        Tell me what you’re craving — I’ll search real restaurants, check menus against your diet
        and allergens, and build your cart.
      </p>

      <div className="mt-8 flex w-full max-w-lg flex-col items-stretch gap-3 sm:flex-row sm:flex-wrap sm:justify-center">
        {SUGGESTIONS.map((suggestion) => (
          <button
            key={suggestion.text}
            type="button"
            onClick={() => onPick(suggestion.text)}
            className="panel group flex items-center gap-3 rounded-full px-4 py-3 text-left text-sm text-ink-300 transition hover:-translate-y-0.5 hover:border-line-bright hover:text-white sm:flex-1 sm:basis-[calc(50%-6px)]"
          >
            <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${suggestion.dot}`} />
            <span className="min-w-0 flex-1">{suggestion.text}</span>
            <ArrowUpRight className="h-4 w-4 shrink-0 text-ink-700 transition group-hover:text-accent-soft" />
          </button>
        ))}
      </div>

      <p className="mt-8 max-w-sm text-[11px] leading-relaxed text-ink-700">
        Genie only adds dishes that match your dietary profile — allergen and diet rules are
        enforced by the backend, not just this chat.
      </p>
    </div>
  )
}
