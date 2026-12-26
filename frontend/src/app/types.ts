/** What the API sends. The Python side is in backend/app/schemas.py. */

export type Diet = 'jain' | 'veg' | 'eggetarian' | 'nonveg'

export interface Profile {
  diet: Diet | null
  allergens: string[]
  city: string | null
  address: string | null
  budget: number | null
}
export interface Me {
  email: string
  name: string
  is_guest: boolean
  profile: Profile
}

export interface CartItem {
  dish_id: string
  name: string
  price: number
  quantity: number
  line_total: number
  veg_type: string
}
export interface Cart {
  restaurant: { id: string; name: string } | null
  items: CartItem[]
  total: number
  eta_minutes: number | null
}
export interface Preview extends Cart {
  expires_at: string
  address: string
  needs_second_confirmation: boolean
  over_budget: boolean
  over_budget_by: number
}

export type Status = 'PLACED' | 'ACCEPTED' | 'PREPARING' | 'OUT_FOR_DELIVERY' | 'DELIVERED' | 'CANCELLED'
export interface OrderBrief {
  id: string
  status: Status
  restaurant: { id: string; name: string }
  total: number
  address: string
  created_at: string
}
export interface Order extends OrderBrief {
  items: { dish_id: string; name: string; price: number; quantity: number }[]
  history: { status: Status; created_at: string }[]
}

export interface SavedMessage {
  id: number
  role: 'user' | 'assistant' | 'tool'
  content: string
  tool: string | null
  ok: boolean | null
  code: string | null
  input: Record<string, unknown> | null
  result: Record<string, unknown> | null
  ms: number | null
}
export interface SavedChat {
  id: string
  bill: 'open' | 'changed' | 'expired' | null
  busy: boolean
  messages: SavedMessage[]
}

export type ChatEvent =
  | { event: 'text'; data: { text: string } }
  | { event: 'tool_start'; data: { id: string; tool: string; input: Record<string, unknown>; summary: string } }
  | { event: 'tool_end'; data: { id: string; tool: string; ok: boolean; code: string | null; summary: string; result: Record<string, unknown> | null; ms: number } }
  | { event: 'cart'; data: Cart }
  | { event: 'preview'; data: Preview }
  | { event: 'order_placed'; data: { order_id: string; total: number } }
  | { event: 'error'; data: { code: string; message: string } }
  | { event: 'done'; data: { conversation_id: string; awaiting_confirmation: boolean } }
