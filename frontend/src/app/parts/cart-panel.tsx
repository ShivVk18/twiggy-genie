import { Minus, Plus, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { rupees } from '../format'
import type { Cart } from '../types'
import { VegMark } from './veg-mark'

interface Props {
  cart: Cart
  problem: string
  /** While Genie works the cart is his, so the two cannot change it at once. */
  busy: boolean
  setQuantity(dishId: string, quantity: number): void
  onAskForBill(): void
}

export function CartPanel({ cart, problem, busy, setQuantity, onAskForBill }: Props) {
  const empty = !cart.items.length
  return (
    <div className="flex min-h-0 flex-1 flex-col" data-cart-total={cart.total}>
      {empty ? (
        <p className="text-muted-foreground">Nothing here yet. What Genie picks for you shows up here.</p>
      ) : (
        <>
          <p className="text-muted-foreground">From {cart.restaurant?.name}</p>
          <ul className="relative mt-2 min-h-0 flex-1 overflow-y-auto overscroll-contain">
            {cart.items.map((item) => (
              <li key={item.dish_id} data-dish={item.dish_id} className="border-b border-border py-3">
                <div className="flex items-start gap-2.5">
                  <span className="pt-1"><VegMark type={item.veg_type} /></span>
                  <span className="min-w-0 flex-1 break-words">{item.name}</span>
                  <span className="tabular-nums">{rupees(item.line_total)}</span>
                </div>
                <div className="mt-1 flex items-center gap-1">
                  <Button variant="ghost" size="icon" disabled={busy || item.quantity <= 1} aria-label={`One less ${item.name}`} onClick={() => setQuantity(item.dish_id, item.quantity - 1)}><Minus /></Button>
                  <span className="w-7 text-center tabular-nums"><span className="sr-only">Quantity </span>{item.quantity}</span>
                  <Button variant="ghost" size="icon" disabled={busy || item.quantity >= 50} aria-label={`One more ${item.name}`} onClick={() => setQuantity(item.dish_id, item.quantity + 1)}><Plus /></Button>
                  <Button variant="ghost" size="icon" className="ml-auto" disabled={busy} aria-label={`Remove ${item.name}`} onClick={() => setQuantity(item.dish_id, 0)}><Trash2 /></Button>
                </div>
              </li>
            ))}
          </ul>
          <div className="pt-4">
            {cart.eta_minutes !== null && <p className="flex justify-between text-muted-foreground"><span>Delivery time</span><span>About {cart.eta_minutes} min</span></p>}
            <p className="flex items-end justify-between"><span className="pb-1">Total</span><span className="text-4xl font-medium tracking-tighter tabular-nums">{rupees(cart.total)}</span></p>
            <Button variant="outline" className="mt-3 w-full" disabled={busy} onClick={onAskForBill}>Show the bill</Button>
          </div>
        </>
      )}
      {problem && <p role="alert" className="mt-3 font-medium">{problem}</p>}
    </div>
  )
}
