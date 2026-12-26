import { type Allergen, type Diet, type Dish, MENU, blockReason } from './menu'

export interface Request {
  food?: string
  budget?: number
  minutes?: number
  spice?: 'mild' | 'spicy'
  diet?: Diet
  allergies: Allergen[]
}

const TERMS: [string, Allergen[]][] = [
  ['tree ?nuts?|kaju|cashews?|badam|almonds?|walnuts?|akhrot|pista', ['tree nut']],
  ['peanuts?|groundnuts?|mungfali|moongfali|moongphali', ['peanut']],
  ['nuts?', ['peanut', 'tree nut']],
  ['dairy|milk|doodh|lactose|cheese|paneer|curd|dahi|butter|ghee', ['dairy']],
  ['gluten|wheat|maida|gehu', ['gluten']],
  ['eggs?|anda|ande', ['egg']],
  ['soya?|tofu', ['soy']],
  ['shell ?fish|prawns?|shrimps?|jhinga|crabs?', ['shellfish']],
]
const ANY_TERM = TERMS.map(([t]) => t).join('|')
const JOIN = '(?:\\s*(?:,|&|and|or|aur|ya|any)\\s*)'
// "no peanuts or dairy", "allergic to nuts and egg", "bina doodh"
const BEFORE = new RegExp(
  `(?:(?:\\b(?:no|without|bina|avoid)|\\ballerg\\w*(?:\\s+(?:to|hai))?)\\s+(?:any\\s+)?)(?:(?:${ANY_TERM})(?:\\s*(?:&|and|or|aur|ya)\\s*|\\s*,\\s*(?:and\\s+|or\\s+)?))*$`,
)
// "peanut se allergy hai", "gluten free", "doodh aur anda nahi"
const AFTER = new RegExp(
  `^(?:${JOIN}(?:${ANY_TERM})\\b)*[\\s-]*(?:(?:se|ki|ka|ke|wala|wali)\\s+)?(?:mujhe\\s+)?(?:allerg|intoleran|nahi|nahin|nhi|mat\\b|free\\b|na\\b|bina\\b)`,
)

const FOODS = [...new Set(MENU.flatMap((d) => d.tags))].sort((a, b) => b.length - a.length)

export function parse(input: string): Request {
  let text = ` ${input.toLowerCase().replace(/(\d),(?=\d{3}\b)/g, '$1').replace(/[’']/g, '')} `
  const allergies = new Set<Allergen>()

  // Allergies first, blanking each one so "no egg" is not then read as wanting egg.
  const spans: [number, number][] = []
  const taken = (i: number) => spans.some(([a, b]) => i >= a && i < b)
  const seen: [number, number][] = []
  for (const [term, list] of TERMS) {
    for (const m of text.matchAll(new RegExp(`\\b(?:${term})\\b`, 'g'))) {
      if (seen.some(([a, b]) => m.index >= a && m.index < b)) continue
      const end = m.index + m[0].length
      seen.push([m.index, end])
      if (BEFORE.test(text.slice(0, m.index)) || AFTER.test(text.slice(end))) {
        list.forEach((a) => allergies.add(a))
        spans.push([m.index, end])
      }
    }
  }
  if (/\begg ?less\b/.test(text)) allergies.add('egg')
  if (/\bc(?:o)?eliac\b/.test(text)) allergies.add('gluten')
  text = [...text].map((c, i) => (taken(i) ? ' ' : c)).join('')

  const out: Request = { allergies: [...allergies] }

  const mins = text.match(/\b(\d{1,3})\s*-?\s*(?:min|mins|minute|minutes|mint)\b/)
  if (mins) out.minutes = +mins[1]
  else if (/half an? hour|aadh[ea] ghant/.test(text)) out.minutes = 30
  else if (/\b(?:an|one|1|ek)\s*(?:hour|ghant\w*)/.test(text)) out.minutes = 60
  else if (/\b(?:jaldi|quick|quickly|asap|fast)\b/.test(text)) out.minutes = 25
  if (mins) text = text.replace(mins[0], ' ')

  const budget =
    text.match(/(?:₹|\brs\.?|\binr)\s*(\d{2,5})\b/) ??
    text.match(/\b(?:under|below|within|less than|up ?to|max|budget(?: of| is| hai)?|around)\s*(\d{2,5})\b/) ??
    text.match(/\b(\d{2,5})\s*(?:₹|(?:rs|rupees?|rupaye|rupay|bucks|ke andar|ke under|tak|se kam|mein|me|max|budget)\b)/) ??
    text.match(/^\s*(\d{3,5})\s*$/)
  if (budget) out.budget = +budget[1]

  if (/not (?:too |very |so )?(?:spicy|hot)|less spicy|no (?:spice|chilli|mirch)|\bmild\b|kam (?:teekha|tikha|mirch|spicy|masala)|(?:teekha|tikha|spicy) (?:nahi|nahin|mat|na)\b|\bhalka\b|bina mirch|non-?spicy/.test(text)) out.spice = 'mild'
  else if (/\b(?:spicy|teekha|tikha|teekhi|masaledar|chatpata|very hot)\b/.test(text)) out.spice = 'spicy'

  if (/\bjain\b|no onion/.test(text)) out.diet = 'jain'
  else if (/\bvegan\b/.test(text)) out.diet = 'vegan'
  else if (/\bnon[- ]?veg/.test(text)) out.diet = 'nonveg'
  else if (/\b(?:veg|veggie|vegetarian|shakahari)\b/.test(text)) out.diet = 'veg'

  out.food = FOODS.find((f) => new RegExp(`\\b${f}s?\\b`).test(text))
  if (!out.food && /\bjhinga\b/.test(text)) out.food = 'prawn'
  return out
}

export const isUnclear = (r: Request) => !r.food && !r.budget && !r.spice && (!r.diet || r.diet === 'any')

export const merge = (a: Request, b: Request): Request => ({
  food: b.food ?? a.food,
  budget: b.budget ?? a.budget,
  minutes: b.minutes ?? a.minutes,
  spice: b.spice ?? a.spice,
  diet: b.diet ?? a.diet,
  allergies: [...new Set([...a.allergies, ...b.allergies])],
})

export function search(r: Request): Dish[] {
  return MENU.filter(
    (d) =>
      !blockReason(d, r.diet ?? 'any', r.allergies) &&
      (!r.budget || d.price <= r.budget) &&
      (!r.minutes || d.mins <= r.minutes) &&
      (!r.spice || (r.spice === 'mild' ? d.spice <= 1 : d.spice >= 2)) &&
      (!r.food || d.tags.includes(r.food)),
  ).sort((a, b) => a.mins - b.mins)
}
