import { Section, Split } from '@/components/section'

const DOES = [
  ['Finds the food', 'Say it in one sentence, in English or Hinglish. He searches the open restaurants in your city.'],
  ['Keeps you safe', 'Dishes that break your diet or allergies are blocked by the server, not only by the AI.'],
  ['Asks before he orders', 'You see the bill first. Nothing is ordered until you say yes, and a large order needs two.'],
  ['Orders now or later', 'Dinner tonight, or lunch on Sunday at 1 pm. You can move it or cancel it.'],
  ['Orders for a group', 'Share a link. Friends add their own dishes, and the bill is split for each person.'],
  ['Listens and speaks', 'Talk to him in English or Hindi, and he answers aloud.'],
]

export function About() {
  return (
    <Section id="about" tone="ivory" glyph="cutlery" mood="open">
      <Split id="about" title="What Twiggy Genie does" text="He is an AI agent that orders food for you, from the first idea to the door. Use him in our chat, or inside your own assistant.">
        <ul className="grid gap-x-8 sm:grid-cols-2">
          {DOES.map(([name, text]) => (
            <li key={name} className="border-t border-border py-5">
              <h3 className="text-xl font-medium">{name}</h3>
              <p className="mt-1.5 text-muted-foreground">{text}</p>
            </li>
          ))}
        </ul>
      </Split>
    </Section>
  )
}
