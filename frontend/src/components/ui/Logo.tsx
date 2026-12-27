/** Wordmark + mascot branding. */

interface LogoProps {
  size?: 'sm' | 'md'
  showTagline?: boolean
}

export function Logo({ size = 'md', showTagline = false }: LogoProps) {
  const mascot = size === 'md' ? 'h-9 w-9' : 'h-7 w-7'
  const text = size === 'md' ? 'text-lg' : 'text-[15px]'
  return (
    <div className="flex items-center gap-2.5">
      <img
        src="/genie-mascot.png"
        alt=""
        aria-hidden
        className={`${mascot} drop-shadow-[0_0_14px_rgba(61,90,254,0.45)]`}
      />
      <div className="leading-tight">
        <div className={`${text} font-semibold tracking-tight text-white`}>
          Twiggy <span className="text-gradient">Genie</span>
        </div>
        {showTagline && (
          <div className="text-[11px] font-medium tracking-wide text-ink-500">
            AI food ordering
          </div>
        )}
      </div>
    </div>
  )
}
