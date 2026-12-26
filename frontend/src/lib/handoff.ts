/**
 * Text typed on the landing page, for the chat to send once the visitor is in.
 *
 * Not in the address: then any link on any site could make Genie send a message for whoever
 * clicks it. This storage can only be written by our own pages, in the same tab.
 */
const KEY = 'genie:ask'

export function leaveRequest(text: string) {
  try {
    if (text) sessionStorage.setItem(KEY, text)
  } catch { /* storage is switched off: the chat just opens empty */ }
}

export function takeRequest(): string {
  try {
    const text = sessionStorage.getItem(KEY) ?? ''
    sessionStorage.removeItem(KEY)
    return text.slice(0, 1000)
  } catch {
    return ''
  }
}
