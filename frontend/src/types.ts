/**
 * TypeScript mirrors of the backend Pydantic contracts
 * (backend/app/schemas/{auth,commerce,chat}.py). Keep these in sync with the
 * server: the UI must only rely on fields the API actually returns.
 */

export type Diet = 'veg' | 'jain' | 'eggetarian' | 'nonveg'

export const ALLERGEN_VOCABULARY = [
  'dairy',
  'egg',
  'gluten',
  'peanut',
  'shellfish',
  'soy',
  'tree_nut',
] as const

export type Allergen = (typeof ALLERGEN_VOCABULARY)[number]

export const DIETS: { value: Diet; label: string; hint: string }[] = [
  { value: 'veg', label: 'Vegetarian', hint: 'No meat, egg or fish' },
  { value: 'jain', label: 'Jain', hint: 'No root vegetables either' },
  { value: 'eggetarian', label: 'Eggetarian', hint: 'Veg + egg' },
  { value: 'nonveg', label: 'Non-veg', hint: 'Everything' },
]

// ---------------------------------------------------------------------------
// ETA
// ---------------------------------------------------------------------------

export interface EtaEstimate {
  available: boolean
  eta_minutes: number | null
  prep_minutes: number | null
  travel_minutes: number | null
  distance_km: number | null
  reason?: string | null
}

// ---------------------------------------------------------------------------
// Restaurants and menus
// ---------------------------------------------------------------------------

export interface RestaurantCard {
  id: string
  name: string
  city: string
  cuisine: string
  description: string
  rating: number
  price_band: number
  is_open: boolean
  open_hours: string
  eta: EtaEstimate
}

export interface RestaurantListResponse {
  items: RestaurantCard[]
  total: number
  page: number
  page_size: number
}

export interface DishOut {
  id: string
  name: string
  price: number
  veg_type: 'veg' | 'egg' | 'nonveg'
  jain_friendly: boolean
  spice_level: number
  allergens: string[]
  prep_minutes: number
  rating: number
}

export interface MenuRestaurant {
  id: string
  name: string
  city: string
  cuisine: string
  is_open: boolean
}

export interface MenuResponse {
  restaurant: MenuRestaurant
  dishes: DishOut[]
  total: number
}

// ---------------------------------------------------------------------------
// Cart
// ---------------------------------------------------------------------------

export interface CartItemOut {
  dish_id: string
  name: string
  veg_type: 'veg' | 'egg' | 'nonveg'
  jain_friendly: boolean
  allergens: string[]
  unit_price: number
  quantity: number
  line_total: number
  prep_minutes: number
}

export interface CartRestaurant {
  id: string
  name: string
  cuisine: string
  is_open: boolean
}

export interface CartResponse {
  restaurant: CartRestaurant | null
  items: CartItemOut[]
  subtotal: number
  item_count: number
  eta: EtaEstimate
}

// ---------------------------------------------------------------------------
// Orders
// ---------------------------------------------------------------------------

export interface PreviewItem {
  dish_id: string
  name: string
  unit_price: number
  quantity: number
  line_total: number
  veg_type: string
  allergens: string[]
}

export interface OrderPreviewResponse {
  confirmation_id: string
  expires_at: string
  restaurant: CartRestaurant
  items: PreviewItem[]
  subtotal: number
  item_count: number
  eta: EtaEstimate
  requires_extra_confirmation: boolean
}

export interface OrderItemOut {
  dish_id: string
  name: string
  veg_type: string
  allergens: string[]
  unit_price: number
  quantity: number
  line_total: number
}

export type OrderStatus =
  | 'PLACED'
  | 'ACCEPTED'
  | 'PREPARING'
  | 'OUT_FOR_DELIVERY'
  | 'DELIVERED'
  | 'CANCELLED'

export interface OrderDetail {
  id: number
  order_number: string
  status: OrderStatus | string
  restaurant_id: string
  restaurant_name: string | null
  total: number
  eta_minutes: number | null
  delivery_address: string | null
  placed_at: string
  accepted_at: string | null
  delivered_at: string | null
  cancelled_at: string | null
  items: OrderItemOut[]
}

export interface OrderListResponse {
  items: OrderDetail[]
  total: number
}

// ---------------------------------------------------------------------------
// Auth and profile
// ---------------------------------------------------------------------------

export interface TokenResponse {
  token: string
}

export interface ProfileResponse {
  diet: Diet
  allergens: string[]
  city: string
  address: string | null
  lat: number | null
  lng: number | null
  budget: number | null
}

export interface ProfileUpdate {
  diet?: Diet
  allergens?: string[]
  city?: string
  budget?: number | null
  address?: string | null
}

// ---------------------------------------------------------------------------
// Chat
// ---------------------------------------------------------------------------

export type ConfirmationState = 'empty' | 'awaiting' | 'awaiting_extra' | 'approved'

export interface ChatState {
  confirmation_state: ConfirmationState
  pending_confirmation_id: string | null
  pending_total: number | null
  pending_requires_extra: boolean
  pending_expires_at: string | null
  approved_at: string | null
}

export interface ChatToolCall {
  round: number
  id: string | null
  name: string
  arguments: Record<string, unknown>
  is_error: boolean
  result: unknown
  error: string | null
  message: string | null
}

export interface ConversationSummary {
  id: string
  created_at: string
  updated_at: string
  message_count: number
  confirmation_state: string
}

export interface MessageOut {
  role: 'user' | 'assistant'
  content: string
  tool_trace: ChatToolCall[]
  created_at: string
}

export interface ConversationDetail {
  id: string
  created_at: string
  updated_at: string
  state: ChatState
  messages: MessageOut[]
}
