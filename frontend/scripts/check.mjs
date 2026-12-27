// Visual and layout check. Usage: npm run dev, then: node scripts/check.mjs [outDir] [url]
import { chromium } from 'playwright-core'
import { mkdirSync } from 'node:fs'
const out = process.argv[2] ?? 'check-output'
const url = process.argv[3] ?? 'http://localhost:5173'
mkdirSync(out, { recursive: true })
const browser = await chromium.launch({ channel: 'chrome', args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] })
const IDS = ['top', 'about', 'ask', 'safety', 'confirm', 'track', 'features', 'connect', 'closing']
let bad = 0
const fail = (m) => { bad++; console.log('FAIL', m) }
const SIZES = [['phone', 360, 740], ['laptop', 1280, 720], ['full', 1920, 1080], ['wide', 2560, 1300]]
// Two sizes at a time: more than that starves software WebGL and slows the animation itself.
const run = async ([name, width, height]) => {
  const phone = name === 'phone'
  const page = await browser.newPage({ viewport: { width, height }, hasTouch: phone, isMobile: phone })
  page.on('pageerror', (e) => fail(`${name} ${e.message}`))
  page.on('console', (m) => m.type() === 'error' && fail(`${name} console: ${m.text()}`))
  await page.goto(url)
  await page.waitForSelector('[data-mode=webgl]')
  await page.waitForTimeout(900)
  for (const id of IDS) {
    if (id !== 'top') {
      const link = page.locator(`header a[href="#${id}"]`).first()
      if (!phone && (await link.count())) await link.click()
      else await page.evaluate((i) => window.scrollTo(0, window.__genie.starts[i]), IDS.indexOf(id))
      await page.waitForTimeout(1500)
      await page.waitForFunction((i) => window.__genie.at === i && window.__genie.t === null, IDS.indexOf(id), { timeout: 6000 }).catch(() => {})
      await page.waitForTimeout(500)
    }
    const r = await page.evaluate((id) => {
      const el = document.getElementById(id)
      const g = window.__genie
      return { top: el.getBoundingClientRect().top, h: el.offsetHeight, sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, at: g.at, mood: g.mood, x: g.x, y: g.y, size: g.size }
    }, id)
    if (Math.abs(r.top) > 1) fail(`${name} #${id} lands ${r.top}px off`)
    if (r.sw > r.cw) fail(`${name} #${id} sideways scroll ${r.sw}>${r.cw}`)
    if (r.at !== IDS.indexOf(id)) fail(`${name} mascot is in section ${r.at} at #${id}`)
    if (r.mood === 'sad') fail(`${name} sad after a menu jump`)
    console.log(name, id, `height ${r.h}`, `mascot ${r.x | 0},${r.y | 0} size ${r.size | 0}`)
    await page.screenshot({ path: `${out}/${name}-${id}.png` })
  }
  await page.close()
}
await Promise.all([[0, 3], [2, 1]].map(async (lane) => { for (const i of lane) await run(SIZES[i]) }))
await browser.close()
console.log(bad ? `${bad} failed` : 'all passed')
process.exit(bad ? 1 : 0)
