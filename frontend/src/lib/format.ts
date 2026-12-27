/** Small formatting helpers shared across the UI. */

export function money(value: number): string {
  return `₹${value.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`
}

export function priceBand(band: number): string {
  return '₹'.repeat(Math.min(Math.max(band, 1), 4))
}

export function etaLabel(etaMinutes: number | null | undefined): string {
  if (etaMinutes == null) return 'ETA unavailable'
  return `~${etaMinutes} min`
}

export function spiceLabel(level: number): string {
  if (level <= 0) return 'Mild'
  if (level === 1) return 'Medium'
  if (level === 2) return 'Spicy'
  return 'Very spicy'
}

export function relativeTime(iso: string): string {
  const then = new Date(iso).getTime()
  if (Number.isNaN(then)) return ''
  const diff = Date.now() - then
  const minutes = Math.floor(diff / 60_000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  const days = Math.floor(hours / 24)
  if (days < 7) return `${days}d ago`
  return new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })
}

export function clockTime(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
}

/** mm:ss remaining until `iso`; null when expired or unparsable. */
export function countdown(iso: string | null): string | null {
  if (!iso) return null
  const target = new Date(iso).getTime()
  if (Number.isNaN(target)) return null
  const remaining = target - Date.now()
  if (remaining <= 0) return null
  const totalSeconds = Math.ceil(remaining / 1000)
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return `${minutes}:${String(seconds).padStart(2, '0')}`
}

export function shortAddress(address: string | null | undefined, city: string): string {
  if (!address) return city
  return address.length > 42 ? `${address.slice(0, 40)}…` : address
}
