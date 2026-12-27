import type { ReactNode } from 'react'
import { DropdownMenu } from 'radix-ui'
import { Menu } from 'lucide-react'
import { Button } from '@/components/ui/button'

const LINKS = [['/chat', 'Chat'], ['/group', 'Group order'], ['/orders', 'Orders'], ['/profile', 'Profile']]
const LINK = 'rounded-lg px-3 py-2.5 text-muted-foreground transition-colors hover:text-foreground aria-[current]:text-foreground'

/** Room for the mascot on the left, and for buttons of the page on the right. */
export function Header({ genie, children, crowded, onLogOut }: { genie?: ReactNode; children?: ReactNode; /** No room for the name on a small phone. */ crowded?: boolean; onLogOut(): void }) {
  const here = location.pathname
  return (
    <header className="border-b border-border bg-background">
      <div className="flex h-18 items-center gap-2 px-4 sm:gap-3 sm:px-6 lg:h-21">
        {genie}
        <a href="/" className="mr-auto truncate rounded-lg py-2 text-lg font-medium tracking-tight sm:text-xl">{genie ? <><span className="hidden min-[430px]:inline">Twiggy </span><span className={crowded ? 'max-[429px]:sr-only' : undefined}>Genie</span></> : 'Twiggy Genie'}</a>
        {children}
        <nav aria-label="Main" className="hidden items-center lg:flex">
          {LINKS.map(([to, name]) => <a key={to} href={to} aria-current={here === to ? 'page' : undefined} className={LINK}>{name}</a>)}
          <button type="button" onClick={onLogOut} className={`${LINK} cursor-pointer`}>Log out</button>
        </nav>
        <DropdownMenu.Root>
          <DropdownMenu.Trigger asChild>
            <Button variant="ghost" size="icon" aria-label="Menu" className="shrink-0 lg:hidden"><Menu className="size-5" /></Button>
          </DropdownMenu.Trigger>
          <DropdownMenu.Portal>
            <DropdownMenu.Content align="end" sideOffset={6} className="z-50 grid min-w-48 rounded-2xl border border-border bg-background p-2">
              {LINKS.map(([to, name]) => (
                <DropdownMenu.Item key={to} asChild>
                  <a href={to} aria-current={here === to ? 'page' : undefined} className="rounded-lg px-3 py-3 outline-none data-[highlighted]:bg-secondary aria-[current]:font-medium">{name}</a>
                </DropdownMenu.Item>
              ))}
              <DropdownMenu.Item onSelect={onLogOut} className="cursor-pointer rounded-lg px-3 py-3 outline-none data-[highlighted]:bg-secondary">Log out</DropdownMenu.Item>
            </DropdownMenu.Content>
          </DropdownMenu.Portal>
        </DropdownMenu.Root>
      </div>
    </header>
  )
}
