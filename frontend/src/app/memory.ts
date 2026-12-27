import type { Me } from './types'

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
/** Genie does not read his replies aloud. */
export const muted = {
  get: () => read(tab, 'genie:muted') === 'yes',
  set: (is: boolean) => write(tab, 'genie:muted', is ? 'yes' : ''),
}
/** The host's link to share. The server keeps only its hash, so this browser has the one copy. */
export const groupLink = {
  get: (id: string) => {
    const [group, token] = read(long, 'genie:group').split(':')
    return group === id && token ? token : ''
  },
  set: (id: string, token: string) => write(long, 'genie:group', `${id}:${token}`),
}
/** Who is using this tab, so that the next page can be drawn before the server has answered. */
export const lastMe = {
  get: (): Me | undefined => {
    try {
      return JSON.parse(read(tab, 'genie:me')) as Me
    } catch {
      return undefined
    }
  },
  set: (me: Me | null) => write(tab, 'genie:me', me ? JSON.stringify(me) : ''),
}
