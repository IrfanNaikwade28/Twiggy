import type { MenuResponse, RestaurantCard as RestaurantData, DishOut } from '../../types'
import type { ToolUi } from '../../state/ChatContext'
import { RestaurantCard, DishCard } from './FoodCards'

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

function isRestaurant(value: unknown): value is RestaurantData {
  const record = asRecord(value)
  return !!record && typeof record.id === 'string' && typeof record.name === 'string'
}

function isDish(value: unknown): value is DishOut {
  const record = asRecord(value)
  return !!record && typeof record.id === 'string' && typeof record.name === 'string' && typeof record.price === 'number'
}

/** Latest successful search_restaurants payload → restaurant cards. */
function extractRestaurants(tools: ToolUi[]): RestaurantData[] {
  for (let i = tools.length - 1; i >= 0; i--) {
    const tool = tools[i]
    if (tool.name !== 'search_restaurants' || tool.status !== 'done') continue
    const record = asRecord(tool.result)
    const list = record && (Array.isArray(record.items) ? record.items : Array.isArray(record.restaurants) ? record.restaurants : null)
    if (list && list.length > 0) return list.filter(isRestaurant)
  }
  return []
}

/** Latest successful get_menu payload → restaurant header + dish cards. */
function extractMenu(tools: ToolUi[]): MenuResponse | null {
  for (let i = tools.length - 1; i >= 0; i--) {
    const tool = tools[i]
    if (tool.name !== 'get_menu' || tool.status !== 'done') continue
    const record = asRecord(tool.result)
    if (record && Array.isArray(record.dishes)) {
      const restaurant = asRecord(record.restaurant)
      return {
        restaurant: (restaurant ?? {}) as unknown as MenuResponse['restaurant'],
        dishes: record.dishes.filter(isDish),
        total: typeof record.total === 'number' ? record.total : record.dishes.length,
      }
    }
  }
  return null
}

/**
 * Renders restaurant and dish recommendation cards from the tool payloads of
 * a message — real backend data, never mocks.
 */
export function ToolCards({ tools }: { tools: ToolUi[] }) {
  const restaurants = extractRestaurants(tools)
  const menu = extractMenu(tools)

  if (restaurants.length === 0 && !menu) return null

  return (
    <div className="space-y-4">
      {restaurants.length > 0 && (
        <div>
          <div className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-ink-500">
            <span className="h-px flex-1 bg-line" />
            Restaurants
            <span className="h-px flex-1 bg-line" />
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {restaurants.map((restaurant) => (
              <RestaurantCard key={restaurant.id} restaurant={restaurant} />
            ))}
          </div>
        </div>
      )}

      {menu && (
        <div>
          <div className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-ink-500">
            <span className="h-px flex-1 bg-line" />
            {menu.restaurant.name ? `Menu · ${menu.restaurant.name}` : 'Menu'}
            <span className="h-px flex-1 bg-line" />
          </div>
          {menu.dishes.length === 0 ? (
            <p className="panel rounded-2xl px-4 py-3 text-[13px] text-ink-500">
              No dishes matched your filters at this restaurant.
            </p>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {menu.dishes.map((dish) => (
                <DishCard key={dish.id} dish={dish} />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
