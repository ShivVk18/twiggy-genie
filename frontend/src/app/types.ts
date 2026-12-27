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
  /** Empty for right away. The words are the server's, in India's time. */
  deliver_at: string | null
  deliver_at_ist: string | null
  replaces_order_id: string | null
  schedule_from: string
  schedule_until: string
}

export type Status = 'SCHEDULED' | 'SCHEDULE_FAILED' | 'PLACED' | 'ACCEPTED' | 'PREPARING' | 'OUT_FOR_DELIVERY' | 'DELIVERED' | 'CANCELLED'
export interface OrderBrief {
  id: string
  status: Status
  restaurant: { id: string; name: string }
  total: number
  address: string
  created_at: string
  deliver_at: string | null
  deliver_at_ist: string | null
  release_at: string | null
  expected_at_ist: string | null
  is_late: boolean
  reason: string | null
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
  | { event: 'order_placed'; data: { order_id: string; total: number; status: Status; replaced_order_id: string | null } }
  | { event: 'error'; data: { code: string; message: string } }
  | { event: 'done'; data: { conversation_id: string; reply_id: number | null; awaiting_confirmation: boolean } }

export interface GroupItem extends CartItem {
  note: string | null
  blocked: boolean
}
export interface GroupMember {
  id: string
  name: string
  is_host: boolean
  is_you: boolean
  items: GroupItem[]
  total: number
}
export interface Group {
  id: string
  version: number
  status: 'open' | 'locked' | 'placed' | 'cancelled' | 'expired'
  you_are_host: boolean
  your_diet: Diet | null
  your_allergens: string[]
  restaurant: { id: string; name: string }
  can_join: boolean
  most_people: number
  expires_at: string
  members: GroupMember[]
  total: number
  tracking: { status: Status; history: Order['history'] } | null
  order_id: string | null
}
export interface GroupLink {
  group_id: string | null
  host_name: string
  restaurant: { id: string; name: string }
}
export interface GroupDish {
  id: string
  name: string
  price: number
  allergens: string[]
  veg_type: string
  rating: number
  allowed: boolean
  blocked_reason: string | null
}
export interface GroupRestaurant {
  id: string
  name: string
  cuisine: string
  rating: number
}
export interface GroupBill {
  confirmation_id: string
  expires_at: string
  address: string
  eta_minutes: number | null
  needs_second_confirmation: boolean
  people: { member_id: string; name: string; items: GroupItem[]; total: number }[]
  total: number
}
export type GroupAnswer = { placed: true; order_id: string; total: number } | { placed: false; confirmation_id: string; total: number }

export interface FoundRestaurant {
  id: string
  name: string
  cuisine: string
  dishes: { id: string; name: string; price: number; veg_type: string; rating: number; eta_minutes: number | null }[]
}
export interface TokenInfo {
  id: string
  kind: string
  name: string | null
  created_at: string
  expires_at: string
}
