import { useState, type FormEvent } from 'react'
import { Sparkles, ShieldCheck, MessagesSquare, ShoppingCart, AlertCircle } from 'lucide-react'
import { Logo } from '../ui/Logo'
import { Spinner } from '../ui/Feedback'
import { useAuth } from '../../state/AuthContext'
import { ApiError } from '../../api/client'
import { ALLERGEN_VOCABULARY, DIETS, type Allergen, type Diet } from '../../types'

type Mode = 'login' | 'signup'

const PERKS = [
  {
    icon: MessagesSquare,
    title: 'Order in plain language',
    text: 'Ask for Jain food, a spice level or a budget — Genie handles the rest.',
  },
  {
    icon: ShoppingCart,
    title: 'Real commerce, live cart',
    text: 'Every restaurant, dish and total comes straight from the backend.',
  },
  {
    icon: ShieldCheck,
    title: 'Guardrail protected',
    text: 'Allergens, diets and order confirmations are enforced server-side.',
  },
]

export function AuthScreen() {
  const { signIn, signUp } = useAuth()
  const [mode, setMode] = useState<Mode>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [city, setCity] = useState('')
  const [address, setAddress] = useState('')
  const [diet, setDiet] = useState<Diet>('veg')
  const [allergens, setAllergens] = useState<Allergen[]>([])
  const [budget, setBudget] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const toggleAllergen = (allergen: Allergen) => {
    setAllergens((prev) =>
      prev.includes(allergen) ? prev.filter((a) => a !== allergen) : [...prev, allergen],
    )
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (submitting) return
    setError(null)

    if (!email.includes('@')) return setError('Enter a valid email address.')
    if (password.length < 8) return setError('Password must be at least 8 characters.')

    setSubmitting(true)
    try {
      if (mode === 'login') {
        await signIn(email.trim(), password)
      } else {
        if (!city.trim()) return setError('City is required.')
        await signUp({
          email: email.trim(),
          password,
          diet,
          city: city.trim(),
          allergens,
          budget: budget ? Number(budget) : null,
          address: address.trim() || null,
        })
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong. Please try again.')
    } finally {
      setSubmitting(false)
    }
  }

  const switchMode = (next: Mode) => {
    setMode(next)
    setError(null)
  }

  return (
    <div className="bg-aurora grid min-h-full grid-cols-1 overflow-y-auto lg:grid-cols-[1.05fr_1fr]">
      {/* Brand panel */}
      <section className="relative flex flex-col justify-center gap-8 px-6 py-12 sm:px-12 lg:px-16">
        <div className="pointer-events-none absolute inset-0 bg-dots opacity-40" />
        <div className="relative">
          <Logo size="md" />
          <h2 className="mt-8 max-w-lg text-3xl font-semibold leading-tight tracking-tight text-white sm:text-4xl">
            Order food with <span className="text-gradient">natural language</span>,
            powered by MCP tools.
          </h2>
          <p className="mt-4 max-w-md text-sm leading-relaxed text-ink-500 sm:text-base">
            Twiggy Genie is an AI ordering assistant that searches real restaurants, reads menus,
            builds your cart and places orders — with dietary and allergen guardrails enforced on
            the backend.
          </p>
        </div>

        <img
          src="/genie-mascot.png"
          alt="Twiggy Genie mascot"
          className="pointer-events-none absolute -bottom-2 right-6 hidden w-44 opacity-90 drop-shadow-[0_0_50px_rgba(61,90,254,0.5)] lg:block xl:w-52"
        />

        <ul className="relative grid max-w-lg gap-3">
          {PERKS.map((perk) => (
            <li key={perk.title} className="panel flex items-start gap-3 rounded-2xl p-3.5">
              <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl border border-accent/30 bg-accent/15 text-accent-soft">
                <perk.icon className="h-4.5 w-4.5" />
              </span>
              <span>
                <span className="block text-sm font-semibold text-white">{perk.title}</span>
                <span className="mt-0.5 block text-[13px] leading-relaxed text-ink-500">
                  {perk.text}
                </span>
              </span>
            </li>
          ))}
        </ul>
      </section>

      {/* Form panel */}
      <section className="flex items-center justify-center px-4 py-10 sm:px-8">
        <div className="panel w-full max-w-md rounded-3xl p-6 sm:p-8">
          <div className="mb-6 grid grid-cols-2 gap-1 rounded-xl border border-line bg-ink/60 p-1">
            {(['login', 'signup'] as Mode[]).map((value) => (
              <button
                key={value}
                type="button"
                onClick={() => switchMode(value)}
                className={`rounded-lg px-4 py-2 text-sm font-semibold transition ${
                  mode === value
                    ? 'bg-accent text-white shadow-[0_6px_18px_-8px_rgba(61,90,254,0.9)]'
                    : 'text-ink-500 hover:text-ink-100'
                }`}
              >
                {value === 'login' ? 'Sign in' : 'Create account'}
              </button>
            ))}
          </div>

          <form onSubmit={submit} className="space-y-4" noValidate>
            <Field label="Email">
              <input
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className={inputClass}
                required
              />
            </Field>

            <Field label="Password">
              <input
                type="password"
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="At least 8 characters"
                className={inputClass}
                required
              />
            </Field>

            {mode === 'signup' && (
              <>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <Field label="City">
                    <input
                      type="text"
                      value={city}
                      onChange={(e) => setCity(e.target.value)}
                      placeholder="e.g. Pune"
                      className={inputClass}
                      required
                    />
                  </Field>
                  <Field label="Budget (₹, optional)">
                    <input
                      type="number"
                      min={1}
                      value={budget}
                      onChange={(e) => setBudget(e.target.value)}
                      placeholder="500"
                      className={inputClass}
                    />
                  </Field>
                </div>

                <Field label="Delivery address (optional)">
                  <input
                    type="text"
                    value={address}
                    onChange={(e) => setAddress(e.target.value)}
                    placeholder="Flat, street, area"
                    className={inputClass}
                  />
                </Field>

                <fieldset>
                  <legend className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-500">
                    Diet
                  </legend>
                  <div className="grid grid-cols-2 gap-2">
                    {DIETS.map((option) => (
                      <button
                        key={option.value}
                        type="button"
                        onClick={() => setDiet(option.value)}
                        title={option.hint}
                        className={`rounded-xl border px-3 py-2.5 text-left text-sm transition ${
                          diet === option.value
                            ? 'border-accent bg-accent/15 text-white'
                            : 'border-line bg-ink/40 text-ink-300 hover:border-line-bright'
                        }`}
                      >
                        <span className="block font-medium">{option.label}</span>
                        <span className="block text-[11px] text-ink-500">{option.hint}</span>
                      </button>
                    ))}
                  </div>
                </fieldset>

                <fieldset>
                  <legend className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-500">
                    Avoid allergens
                  </legend>
                  <div className="flex flex-wrap gap-2">
                    {ALLERGEN_VOCABULARY.map((allergen) => {
                      const selected = allergens.includes(allergen)
                      return (
                        <button
                          key={allergen}
                          type="button"
                          onClick={() => toggleAllergen(allergen)}
                          className={`rounded-full border px-3 py-1.5 text-xs font-medium capitalize transition ${
                            selected
                              ? 'border-rose bg-rose/15 text-rose'
                              : 'border-line bg-ink/40 text-ink-300 hover:border-line-bright'
                          }`}
                        >
                          {allergen.replace('_', ' ')}
                        </button>
                      )
                    })}
                  </div>
                </fieldset>
              </>
            )}

            {error && (
              <div className="flex items-start gap-2 rounded-xl border border-rose/30 bg-rose/10 px-3.5 py-2.5 text-sm text-rose">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-accent px-4 py-3 text-sm font-semibold text-white shadow-[0_10px_30px_-12px_rgba(61,90,254,0.9)] transition hover:bg-accent-soft active:scale-[0.98] disabled:opacity-60"
            >
              {submitting && <Spinner />}
              {mode === 'login' ? 'Sign in' : 'Create account'}
              {!submitting && <Sparkles className="h-4 w-4" />}
            </button>
          </form>

          <p className="mt-4 text-center text-xs leading-relaxed text-ink-700">
            {mode === 'login' ? (
              <>
                New here? Switch to{' '}
                <button
                  type="button"
                  onClick={() => switchMode('signup')}
                  className="font-medium text-accent-soft hover:underline"
                >
                  Create account
                </button>
                .
              </>
            ) : (
              <>
                Already registered? Switch to{' '}
                <button
                  type="button"
                  onClick={() => switchMode('login')}
                  className="font-medium text-accent-soft hover:underline"
                >
                  Sign in
                </button>
                .
              </>
            )}
          </p>
        </div>
      </section>
    </div>
  )
}

const inputClass =
  'w-full rounded-xl border border-line bg-ink/60 px-3.5 py-2.5 text-sm text-white placeholder:text-ink-700 transition focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/30'

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-500">
        {label}
      </span>
      {children}
    </label>
  )
}
