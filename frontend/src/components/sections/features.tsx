import { CalendarClock, Mic, ShieldAlert, UserRound, Users, type LucideIcon } from 'lucide-react'
import { Section, Split } from '@/components/section'

const FEATURES: [LucideIcon, string, string][] = [
  [Mic, 'Order by voice', 'Tap the microphone and speak for up to 30 seconds. You see what he heard before it is sent, and he reads his answer aloud.'],
  [Users, 'One cart for up to 10 people', 'Friends join from a link, without an account. Each dish is checked for the person who will eat it, and the bill is split by person.'],
  [CalendarClock, '“Dosa kal raat 8 baje”', 'Schedule a meal up to 7 days ahead. Your diet and allergies are checked again before it goes to the restaurant.'],
  [ShieldAlert, 'Allergies count mid-chat', 'Mention one of the seven allergens he knows, and he avoids it for the rest of that chat, even if it is not in your profile.'],
  [UserRound, 'Start as a guest', 'Choose your diet, allergies and city, then order. No sign-up.'],
]

export function Features() {
  return (
    <Section id="features" tone="sand" glyph="heart" mood="happy">
      <Split id="features" title="More ways to order" text="Speak instead of typing, bring your friends, or plan dinner for later. The same safety checks apply every time.">
        <ul>
          {FEATURES.map(([Icon, name, text]) => (
            <li key={name} className="flex gap-4 border-t border-border py-4 sm:gap-5">
              <Icon className="mt-1 size-6 shrink-0 text-primary" aria-hidden="true" />
              <div className="min-w-0">
                <h3 className="text-xl font-medium">{name}</h3>
                <p className="mt-1 max-w-[56ch] text-muted-foreground">{text}</p>
              </div>
            </li>
          ))}
        </ul>
      </Split>
    </Section>
  )
}
