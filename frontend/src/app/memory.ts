/** What this browser remembers. None of it is secret: the server checks who may read a chat. */

const read = (store: () => Storage, key: string) => {
  try {
    return store().getItem(key) ?? ''
  } catch {
    return ''
  }
}
const write = (store: () => Storage, key: string, value: string) => {
  try {
    if (value) store().setItem(key, value)
    else store().removeItem(key)
  } catch { /* storage is switched off: only a reload would notice */ }
}
const long = () => localStorage
const tab = () => sessionStorage

export const chatId = {
  get: () => read(long, 'genie:chat'),
  set: (id: string) => write(long, 'genie:chat', id),
}
/** Typed but not sent. */
export const draft = {
  get: () => read(tab, 'genie:draft'),
  set: (text: string) => write(tab, 'genie:draft', text),
}
