import { useEffect, useState, type FormEvent } from 'react'
import { Check, LogOut, Save, ShieldCheck } from 'lucide-react'
import { useAuth } from '../../state/AuthContext'
import { ApiError } from '../../api/client'
import { ALLERGEN_VOCABULARY, DIETS, type Allergen, type Diet } from '../../types'
import { Spinner } from '../ui/Feedback'

export function ProfileView() {
  const { profile, saveProfile, signOut } = useAuth()
  const [diet, setDiet] = useState<Diet>('veg')
  const [allergens, setAllergens] = useState<string[]>([])
  const [city, setCity] = useState('')
  const [address, setAddress] = useState('')
  const [budget, setBudget] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Re-seed the form whenever the server profile changes.
  useEffect(() => {
    if (!profile) return
    setDiet(profile.diet)
    setAllergens(profile.allergens)
    setCity(profile.city)
    setAddress(profile.address ?? '')
    setBudget(profile.budget != null ? String(profile.budget) : '')
  }, [profile])

  const toggleAllergen = (allergen: Allergen) => {
    setSaved(false)
    setAllergens((prev) =>
      prev.includes(allergen) ? prev.filter((a) => a !== allergen) : [...prev, allergen],
    )
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (saving) return
    setError(null)
    setSaved(false)

    if (!city.trim()) {
      setError('City is required.')
      return
    }
    if (budget && Number(budget) <= 0) {
      setError('Budget must be greater than 0.')
      return
    }

    setSaving(true)
    try {
      await saveProfile({
        diet,
        allergens,
        city: city.trim(),
        address: address.trim() || null,
        budget: budget ? Number(budget) : null,
      })
      setSaved(true)
      window.setTimeout(() => setSaved(false), 2500)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not save your profile.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="scroll-thin h-full overflow-y-auto bg-aurora">
      <div className="mx-auto w-full max-w-2xl px-4 py-6 sm:px-6">
        <h2 className="text-lg font-semibold text-white">Profile & settings</h2>
        <p className="mt-1 text-sm text-ink-500">
          These rules are enforced by the backend on every cart and order — Genie cannot override
          them.
        </p>

        <form onSubmit={submit} className="panel mt-5 space-y-5 rounded-2xl p-5" noValidate>
          <fieldset>
            <legend className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-500">
              Diet
            </legend>
            <div className="grid grid-cols-2 gap-2">
              {DIETS.map((option) => (
                <button
                  key={option.value}
                  type="button"
                  onClick={() => {
                    setDiet(option.value)
                    setSaved(false)
                  }}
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
              Allergens to avoid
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
            <p className="mt-2 flex items-center gap-1.5 text-[12px] text-ink-700">
              <ShieldCheck className="h-3.5 w-3.5" />
              Dishes containing a selected allergen are rejected server-side.
            </p>
          </fieldset>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <label className="block">
              <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-500">
                City
              </span>
              <input
                type="text"
                value={city}
                onChange={(e) => {
                  setCity(e.target.value)
                  setSaved(false)
                }}
                className={inputClass}
                required
              />
            </label>
            <label className="block">
              <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-500">
                Budget (₹)
              </span>
              <input
                type="number"
                min={1}
                value={budget}
                onChange={(e) => {
                  setBudget(e.target.value)
                  setSaved(false)
                }}
                placeholder="Optional"
                className={inputClass}
              />
            </label>
          </div>

          <label className="block">
            <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink-500">
              Delivery address
            </span>
            <input
              type="text"
              value={address}
              onChange={(e) => {
                setAddress(e.target.value)
                setSaved(false)
              }}
              placeholder="Flat, street, area"
              className={inputClass}
              maxLength={500}
            />
            <span className="mt-1.5 block text-[11.5px] text-ink-700">
              Delivery distance (and therefore travel ETA) uses real coordinates only when the
              backend can geocode this address — otherwise the ETA shows preparation time alone.
            </span>
          </label>

          {error && (
            <div className="rounded-xl border border-rose/30 bg-rose/10 px-3.5 py-2.5 text-sm text-rose">
              {error}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-3 border-t border-line pt-4">
            <button
              type="submit"
              disabled={saving}
              className="flex items-center gap-2 rounded-xl bg-accent px-4 py-2.5 text-sm font-semibold text-white shadow-[0_10px_30px_-12px_rgba(61,90,254,0.9)] transition hover:bg-accent-soft active:scale-[0.98] disabled:opacity-60"
            >
              {saving ? <Spinner /> : <Save className="h-4 w-4" />}
              {saving ? 'Saving…' : 'Save changes'}
            </button>
            {saved && (
              <span className="flex items-center gap-1.5 text-sm text-mint animate-fade-up">
                <Check className="h-4 w-4" /> Saved
              </span>
            )}
            <button
              type="button"
              onClick={() => void signOut()}
              className="ml-auto flex items-center gap-2 rounded-xl border border-line px-4 py-2.5 text-sm font-medium text-ink-300 transition hover:border-rose/50 hover:text-rose"
            >
              <LogOut className="h-4 w-4" /> Sign out
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

const inputClass =
  'w-full rounded-xl border border-line bg-ink/60 px-3.5 py-2.5 text-sm text-white placeholder:text-ink-700 transition focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/30'
