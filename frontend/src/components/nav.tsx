import { useEffect, useRef, useState, type MouseEvent } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { Menu, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { goTo } from '@/mascot/engine'
import { useMascot } from '@/mascot/store'

const LINKS = ['About', 'Ask', 'Safety', 'Confirm', 'Track', 'Features', 'Connect']

export function Nav() {
  const [open, setOpen] = useState(false)
  const toggle = useRef<HTMLButtonElement>(null)
  const { section } = useMascot()

  useEffect(() => {
    if (!open) return
    const key = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      setOpen(false)
      toggle.current?.focus()
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [open])

  const go = (id: string) => (e: MouseEvent) => {
    e.preventDefault()
    setOpen(false)
    history.replaceState(null, '', `#${id}`)
    goTo(id)
  }
  const link = (l: string, i: number, big?: boolean) => (
    <a
      key={l}
      href={`#${l.toLowerCase()}`}
      onClick={go(l.toLowerCase())}
      aria-current={section === i + 1 ? 'true' : undefined}
      className={cn('rounded-lg px-3 py-2 md:px-2 lg:px-3 text-muted-foreground transition-colors hover:text-foreground aria-[current]:text-foreground', big && 'py-3 text-xl')}
    >
      {l}
    </a>
  )

  return (
    <header className="on-dark pointer-events-none fixed inset-x-0 top-3 z-[300] flex justify-center px-3 sm:top-4">
      <div className="pointer-events-auto w-full rounded-[18px] border border-border bg-background p-2 text-foreground md:w-auto">
        <nav aria-label="Main" className="flex items-center gap-1">
          <a href="#top" onClick={go('top')} className="mr-auto rounded-lg px-3 py-2 text-lg font-medium tracking-tight whitespace-nowrap md:mr-2 lg:mr-5">
            Twiggy Genie
          </a>
          <div className="hidden items-center md:flex">{LINKS.map((l, i) => link(l, i))}</div>
          <Button asChild size="sm" className="md:ml-2 lg:ml-4"><a href="/chat">Try it</a></Button>
          <Button ref={toggle} variant="ghost" size="icon" className="md:hidden" aria-expanded={open} aria-controls="phone-menu" aria-label={open ? 'Close menu' : 'Open menu'} onClick={() => setOpen(!open)}>
            {open ? <X /> : <Menu />}
          </Button>
        </nav>
        <AnimatePresence>
          {open && (
            <motion.div
              id="phone-menu"
              initial={{ opacity: 0, y: -6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={{ duration: 0.18 }}
              className="mt-2 grid border-t border-border pt-2 md:hidden"
            >
              {LINKS.map((l, i) => link(l, i, true))}
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </header>
  )
}
