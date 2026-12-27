import type { ReactNode } from 'react'
import { DropdownMenu } from 'radix-ui'
import { House, LogOut, Menu, MessageCircle, Plug, ReceiptText, Settings, Users } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useWide } from '../use-wide'

const LINKS = [
  ['/home', 'Home', House],
  ['/chat', 'Chat', MessageCircle],
  ['/group', 'Group order', Users],
  ['/orders', 'Orders', ReceiptText],
  ['/connect', 'Connect', Plug],
  ['/profile', 'Profile', Settings],
] as const
const ROUND = 'grid size-12 cursor-pointer place-items-center rounded-full bg-ivory text-foreground transition-colors hover:bg-disc aria-[current]:bg-espresso aria-[current]:text-ivory'

interface Props {
  genie?: ReactNode
  /** Buttons of the page. */
  children?: ReactNode
  /** No room for the name on a small phone. */
  crowded?: boolean
  onLogOut(): void
}

/** A rail on the left of a wide screen, and a bar at the top of a small one. */
export function Header(props: Props) {
  return useWide() ? <Rail {...props} /> : <Bar {...props} />
}

function Rail({ genie, children, onLogOut }: Props) {
  const here = location.pathname
  return (
    <header data-rail className="on-sand fixed top-4 bottom-4 left-4 z-30 flex max-h-[64rem] w-22 flex-col items-center gap-3 overflow-y-auto rounded-[2rem] bg-background py-5">
      <a href="/" aria-label="Twiggy Genie" title="Twiggy Genie" className="rounded-2xl">
        {genie ?? <img src="/favicon.svg" alt="" className="size-12" />}
      </a>
      {children}
      <nav aria-label="Main" className="my-auto grid gap-2.5 py-2">
        {LINKS.map(([to, name, Icon]) => (
          <a key={to} href={to} aria-label={name} title={name} aria-current={here === to ? 'page' : undefined} className={ROUND}><Icon className="size-5" /></a>
        ))}
      </nav>
      <button type="button" aria-label="Log out" title="Log out" onClick={onLogOut} className={ROUND}><LogOut className="size-5" /></button>
    </header>
  )
}

function Bar({ genie, children, crowded, onLogOut }: Props) {
  const here = location.pathname
  return (
    <header className="border-b border-border bg-background">
      <div className="flex h-18 items-center gap-2 px-4 sm:gap-3 sm:px-6">
        {genie}
        <a href="/" className="mr-auto truncate rounded-lg py-2 text-lg font-medium tracking-tight sm:text-xl">{genie ? <><span className="hidden min-[430px]:inline">Twiggy </span><span className={crowded ? 'max-[429px]:sr-only' : undefined}>Genie</span></> : 'Twiggy Genie'}</a>
        {children}
        <DropdownMenu.Root>
          <DropdownMenu.Trigger asChild>
            <Button variant="ghost" size="icon" aria-label="Menu" className="shrink-0"><Menu className="size-5" /></Button>
          </DropdownMenu.Trigger>
          <DropdownMenu.Portal>
            <DropdownMenu.Content align="end" sideOffset={6} className="z-50 grid min-w-48 rounded-2xl border border-border bg-background p-2">
              {LINKS.map(([to, name, Icon]) => (
                <DropdownMenu.Item key={to} asChild>
                  <a href={to} aria-current={here === to ? 'page' : undefined} className="flex items-center gap-3 rounded-lg px-3 py-3 outline-none data-[highlighted]:bg-secondary aria-[current]:font-medium"><Icon aria-hidden="true" className="size-4.5" />{name}</a>
                </DropdownMenu.Item>
              ))}
              <DropdownMenu.Item onSelect={onLogOut} className="flex cursor-pointer items-center gap-3 rounded-lg px-3 py-3 outline-none data-[highlighted]:bg-secondary"><LogOut aria-hidden="true" className="size-4.5" />Log out</DropdownMenu.Item>
            </DropdownMenu.Content>
          </DropdownMenu.Portal>
        </DropdownMenu.Root>
      </div>
    </header>
  )
}
