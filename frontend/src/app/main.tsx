import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './app.css'
import { askEarly } from './api'
import { App } from './app'
import { chatId, lastMe } from './memory'

/** What each page asks for first. Written exactly as the page writes it. */
const NEEDS: Record<string, string[]> = {
  '/home': ['/api/search?limit=100', '/api/orders', '/api/cart'],
  '/chat': ['/api/cart', ...(chatId.get() ? [`/api/chat/${chatId.get()}`] : [])],
  '/orders': ['/api/orders'],
  '/connect': ['/api/me/tokens'],
  '/group': location.hash.length > 1 ? [] : ['/api/groups/mine'],
}
// All at once, not one after the other. Someone who is not logged in would only get refusals.
if (lastMe.get()) askEarly(['/api/me', ...(NEEDS[location.pathname] ?? [])])

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
