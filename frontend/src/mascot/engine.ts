import Lenis from 'lenis'
import { Renderer, type Pose } from './renderer'
import type { Glyph, Mood } from './face'
import { ART, FOOT, TAIL_TIP } from './rig'
import { makeRoute } from './route'
import { publish } from './store'

const clamp = (v: number, a = 0, b = 1) => Math.max(a, Math.min(b, v))
const mix = (a: number, b: number, t: number) => a + (b - a) * t
const smooth = (t: number) => { t = clamp(t); return t * t * (3 - 2 * t) }
const inOut = (t: number) => { t = clamp(t); return t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2 }
const ease = (k: number, dt: number) => 1 - Math.exp(-k * dt)

/** Share of the screen the next page must cover before he leaps out, and back when scrolling up. */
const COVER_DOWN = 0.62
const COVER_UP = 0.3
const DRIFT = 0.16
const TRACK_SCREENS = 2.4
/** Height kept clear for the menu bar during a flip. */
const NAV = 78
const CROUCH = 0.17
const AIR = 0.95
/** Slower than the browser, so each page and each leap is seen. One flick passes about one page. */
const WHEEL_SPEED = 0.55
/** The most that one wheel event may move the page, in pixels. A trackpad flick sends many large ones. */
const WHEEL_MOST = 70
/** Seconds for a jump from the menu. */
const JUMP = 2

interface Section {
  id: string
  el: HTMLElement
  inner: HTMLElement
  start: number
  /** Scroll position where the section's end is reached and it holds. */
  hold: number
  slot: { x: number; y: number; size: number } | null
  glyph: Glyph
  mood: Mood
}

interface Leap {
  kind: 'leap' | 'hop'
  t: number
  dur: number
  from: { x: number; y: number; size: number }
  to: number
  u0: number
  u1: number
  dir: 1 | -1
  /** Correction that fades out when the destination changes mid-air. */
  off: { x: number; y: number; size: number }
  emerge: boolean
  launched: boolean
}

const TRACK_GLYPHS: Glyph[] = ['chat', 'shield', 'flame', 'pin', 'heart']

export class Engine {
  private sections: Section[] = []
  private track = -1
  private route = makeRoute(1280, 800)
  private vw = 0
  private vh = 0
  private scroll = 0
  private lenis: Lenis | null = null
  private raf = 0
  private last = 0
  private time = 0
  private renderer: Renderer | null = null
  private ro: ResizeObserver
  private abort = new AbortController()

  private at = 0
  private u = 0
  private leap: Leap | null = null
  private z = -1

  private nav: number | null = null
  private navTimer = 0
  private upTravel = 0
  private sadUntil = 0
  private sad = 0
  private override: { mood: Mood; until: number } | null = null
  private shown: Mood = 'happy'
  private swap = 1
  private nextBlink = 2
  private blink = 1

  private pointer: { x: number; y: number } | null = null
  private look = { x: 0, y: 0 }
  private prev = { x: 0, y: 0 }
  private vel = { x: 0, y: 0 }
  private squash = 0
  private squashV = 0
  private trail: { x: number; y: number; t: number }[] = []

  private layer: HTMLElement
  private canvas: HTMLCanvasElement
  private img: HTMLImageElement
  private reduced: boolean
  private line: SVGPathElement | null = null

  constructor(layer: HTMLElement, canvas: HTMLCanvasElement, img: HTMLImageElement, reduced: boolean) {
    this.layer = layer
    this.canvas = canvas
    this.img = img
    this.reduced = reduced
    const signal = this.abort.signal

    history.scrollRestoration = 'manual'
    if (matchMedia('(pointer: fine)').matches && !reduced) {
      this.lenis = new Lenis({
        lerp: 0.08, smoothWheel: true, syncTouch: false, wheelMultiplier: WHEEL_SPEED,
        virtualScroll: (data) => {
          if (data.event.type === 'wheel') data.deltaY = clamp(data.deltaY, -WHEEL_MOST, WHEEL_MOST)
          return true
        },
      })
    }
    this.measure()
    this.ro = new ResizeObserver(() => this.measure())
    this.sections.forEach((s) => this.ro.observe(s.el))
    window.addEventListener('resize', () => this.measure(), { signal })
    window.addEventListener('pointermove', (e) => {
      if (e.pointerType === 'mouse') this.pointer = { x: e.clientX, y: e.clientY }
    }, { signal, passive: true })
    document.addEventListener('pointerleave', () => (this.pointer = null), { signal })
    // A person taking over cancels a menu jump, so their own upward scroll counts again.
    for (const ev of ['wheel', 'touchstart'] as const) {
      window.addEventListener(ev, () => (this.nav = null), { signal, passive: true })
    }
    document.addEventListener('focusin', (e) => this.revealFocus(e), { signal })
    canvas.addEventListener('webglcontextlost', () => this.usePng(), { signal })

    img.decode().then(() => {
      if (signal.aborted) return
      try {
        this.renderer = new Renderer(canvas, img)
        this.renderer.resize(this.vw, this.vh)
        layer.dataset.mode = 'webgl'
      } catch {
        this.usePng()
      }
    }, () => this.usePng())

    const id = location.hash.slice(1)
    const i = this.sections.findIndex((s) => s.id === id)
    if (i > 0) {
      window.scrollTo(0, this.sections[i].start)
      this.at = i
    }
    this.raf = requestAnimationFrame(this.frame)
  }

  destroy() {
    this.abort.abort()
    this.ro.disconnect()
    this.lenis?.destroy()
    cancelAnimationFrame(this.raf)
    clearTimeout(this.navTimer)
  }

  private usePng() {
    this.renderer = null
    this.layer.dataset.mode = 'png'
  }

  /** The only place that reads layout. Offsets ignore transforms, so drift never skews them. */
  private measure() {
    this.vw = document.documentElement.clientWidth
    const oldVh = this.vh
    this.vh = this.canvas.offsetHeight || window.innerHeight
    const els = [...document.querySelectorAll<HTMLElement>('[data-section]')]
    let start = 0
    this.sections = els.map((el, i) => {
      const inner = el.querySelector<HTMLElement>('[data-drift]')!
      const id = el.id
      if (id === 'track') {
        this.track = i
        el.style.height = `${Math.round(this.vh * (1 + TRACK_SCREENS))}px`
      }
      const h = el.getBoundingClientRect().height
      const slotEl = el.querySelector<HTMLElement>('[data-mascot-slot]')
      let slot: Section['slot'] = null
      if (slotEl) {
        let x = slotEl.offsetWidth / 2
        let y = slotEl.offsetHeight / 2
        let n: HTMLElement | null = slotEl
        while (n && n !== el) {
          x += n.offsetLeft
          y += n.offsetTop
          n = n.offsetParent as HTMLElement | null
        }
        slot = { x, y, size: slotEl.offsetWidth * 1.06 }
      }
      const s: Section = {
        id, el, inner, start, slot,
        hold: start + Math.max(0, h - this.vh),
        glyph: el.dataset.glyph as Glyph,
        mood: el.dataset.mood as Mood,
      }
      el.style.top = `${-Math.max(0, h - this.vh)}px`
      el.style.zIndex = String(i * 10)
      start += h
      return s
    })
    const stage = document.querySelector<HTMLElement>('[data-stage]')
    this.route = makeRoute(this.vw, stage?.offsetHeight || this.vh)
    this.line = document.querySelector('[data-route-line]')
    if (oldVh !== this.vh || this.renderer) this.renderer?.resize(this.vw, this.vh)
  }

  goTo(id: string) {
    const i = this.sections.findIndex((s) => s.id === id)
    if (i < 0) return
    const y = Math.ceil(this.sections[i].start)
    this.nav = i
    const done = () => {
      this.nav = null
      this.upTravel = 0
    }
    clearTimeout(this.navTimer)
    if (this.lenis) {
      this.lenis.scrollTo(y, { duration: JUMP, easing: inOut, onComplete: done })
      this.navTimer = window.setTimeout(done, JUMP * 1000 + 700)
    } else {
      window.scrollTo({ top: y, behavior: this.reduced ? 'instant' : 'smooth' })
      this.navTimer = window.setTimeout(done, 1600)
    }
    this.sections[i].el.querySelector<HTMLElement>('h1, h2')?.focus({ preventScroll: true })
  }

  setMood(mood: Mood, ms: number) {
    this.override = { mood, until: this.time + ms / 1000 }
  }

  /** Pinned pages stay in the DOM under later ones, so tabbing into one must bring it back. */
  private revealFocus(e: FocusEvent) {
    const el = e.target as HTMLElement
    if (!el.matches?.(':focus-visible') || el.tabIndex < 0) return
    const s = this.sections.find((x) => x.el.contains(el))
    if (!s) return
    const r = el.getBoundingClientRect()
    const cover = clamp((window.scrollY - s.hold) / this.vh) * this.vh
    if (r.top > 90 && r.bottom < this.vh - cover - 12) return
    const pinned = Math.min(window.scrollY, s.hold) - s.start
    const y = clamp(s.start + pinned + r.top - this.vh * 0.4, s.start, s.hold)
    if (this.lenis) this.lenis.scrollTo(y, { immediate: true, force: true })
    else window.scrollTo(0, y)
  }

  private cover(i: number) {
    const s = this.sections[i]
    return s ? clamp((this.scroll - s.start + this.vh) / this.vh) : 0
  }
  private drift(i: number) {
    return this.reduced || i === this.sections.length - 1 ? 0 : this.cover(i + 1) * DRIFT * this.vh
  }
  private top(i: number) {
    const s = this.sections[i]
    return s.start - Math.min(this.scroll, s.hold) - this.drift(i)
  }

  private home(i: number, u = this.u) {
    if (i === this.track) {
      const s = this.sections[i]
      const p = this.route.point(u)
      const size = this.route.size
      return { x: p.x, y: Math.max(0, s.start - this.scroll) - this.drift(i) + p.y - size * (FOOT - 0.5) - 6, size }
    }
    const slot = this.sections[i].slot!
    return { x: slot.x, y: this.top(i) + slot.y, size: slot.size }
  }

  private wantedStop() {
    const s = this.sections[this.track]
    const q = (this.scroll - s.start) / (s.hold - s.start)
    return clamp(Math.floor(q * 5 + 1e-3), 0, 4)
  }

  private wantedSection() {
    let d = this.at
    const n = this.sections.length
    while (d + 1 < n && this.cover(d + 1) > COVER_DOWN) d++
    while (d > 0 && this.cover(d) < COVER_UP) d--
    // During a menu jump he makes one leap to the destination, not one per page passed.
    if (this.nav !== null && d !== this.nav) return this.at
    return d
  }

  private step(dt: number) {
    const want = this.wantedSection()
    const L = this.leap
    if (!L) {
      if (want !== this.at) this.launch(want)
      else if (this.at === this.track) {
        const stop = this.wantedStop()
        const cur = Math.round(this.u)
        if (stop !== cur) {
          const behind = Math.abs(stop - cur)
          this.leap = {
            kind: 'hop', t: 0, dur: 0.8 / Math.min(2.2, 1 + (behind - 1) * 0.5), from: this.home(this.at), to: this.at,
            u0: this.u, u1: cur + Math.sign(stop - cur), dir: this.route.stops[cur + Math.sign(stop - cur)].x >= this.route.stops[cur].x ? 1 : -1,
            off: { x: 0, y: 0, size: 0 }, emerge: false, launched: true,
          }
        }
      }
    } else if (L.kind === 'leap' && L.to !== want && L.t < 0.35) {
      const a = this.home(L.to)
      if (want === this.track) this.enterTrack(L.to)
      const b = this.home(want)
      L.off = { x: L.off.x + a.x - b.x, y: L.off.y + a.y - b.y, size: L.off.size + a.size - b.size }
      L.to = want
    }
    if (this.leap) {
      const l = this.leap
      l.t += dt / l.dur
      if (l.kind === 'hop') this.u = mix(l.u0, l.u1, inOut(l.t))
      if (l.t >= 1) {
        this.at = l.to
        if (l.kind === 'hop') this.u = l.u1
        this.leap = null
        this.squashV += l.kind === 'hop' ? 5 : 7.5
      }
    }
  }

  private enterTrack(from: number) {
    this.u = from > this.track ? 4 : this.wantedStop()
  }

  private launch(to: number) {
    if (to === this.track) this.enterTrack(this.at)
    const from = this.home(this.at)
    const end = this.home(to)
    this.leap = {
      kind: 'leap', t: -CROUCH / AIR, dur: AIR, from, to, u0: 0, u1: 0,
      dir: end.x >= from.x ? 1 : -1, off: { x: 0, y: 0, size: 0 }, emerge: to > this.at, launched: false,
    }
  }

  private frame = (now: number) => {
    this.raf = requestAnimationFrame(this.frame)
    const dt = clamp((now - (this.last || now)) / 1000, 0, 0.05)
    this.last = now
    this.time += dt
    this.lenis?.raf(now)
    const before = this.scroll
    this.scroll = Math.max(0, window.scrollY)
    this.feel(this.scroll - before)

    this.sections.forEach((s, i) => {
      const y = this.drift(i)
      const v = y ? `translate3d(0,${(-y).toFixed(2)}px,0)` : ''
      if (s.inner.style.transform !== v) s.inner.style.transform = v
    })

    if (this.reduced) {
      this.at = this.wantedSection()
      if (this.at === this.track) this.u = this.wantedStop()
    } else this.step(dt)
    if (this.at < this.track) this.u = 0
    else if (this.at > this.track && !this.leap) this.u = 4

    this.line?.style.setProperty('stroke-dashoffset', String(1 - this.route.dist(this.u) / this.route.length))
    publish({ stop: Math.floor(this.u + 0.04), section: this.at })
    this.paint(dt)
  }

  /** Sad while someone scrolls back up; menu jumps never count. */
  private feel(dy: number) {
    if (this.nav !== null) {
      this.upTravel = 0
      this.sadUntil = 0
    } else if (dy < -0.5) {
      this.upTravel -= dy
      if (this.upTravel > 60) this.sadUntil = this.time + 2
    } else if (dy > 0.5) {
      this.upTravel = 0
      this.sadUntil = 0
    } else if (this.time > this.sadUntil) this.upTravel = 0
  }

  private paint(dt: number) {
    const L = this.leap
    const still = this.reduced
    let { x, y, size } = this.home(this.at)
    let angle = 0
    let clip = 1e5
    let layerZ = this.at * 10 + 5
    let crouch = 0
    let airborne = 0

    if (L) {
      const t = L.t
      if (L.kind === 'hop') {
        y -= Math.sin(Math.PI * clamp(t)) * size * (this.route.phone ? 0.35 : 0.3)
        angle = L.dir * Math.PI * 2 * inOut((t - 0.08) / 0.84)
        airborne = 1
      } else if (t < 0) {
        crouch = 1
      } else {
        if (!L.launched) {
          L.launched = true
          L.from = this.home(this.at)
          this.squashV -= 6
        }
        const h = this.home(L.to)
        const k = 1 - smooth(t)
        const end = { x: h.x + L.off.x * k, y: h.y + L.off.y * k, size: h.size + L.off.size * k }
        const m = 0.5 - 0.5 * Math.cos(Math.PI * t)
        const px = mix(L.from.x, end.x, m)
        const py = mix(L.from.y, end.y, m) - this.vh * 0.2 * 4 * t * (1 - t)
        size = mix(L.from.size, end.size, smooth(t))
        const room = Math.min(this.vw, this.vh - NAV) * 0.96
        const fit = Math.min(1, room / size)
        const hold = smooth(t / 0.14) * (1 - smooth((t - 0.86) / 0.14))
        size *= mix(1, fit, hold)
        // Through the flip the whole body stays inside the screen, whatever the page is doing.
        const r = size * 0.5
        x = mix(px, clamp(px, r, Math.max(r, this.vw - r)), hold)
        y = mix(py, clamp(py, NAV + r, Math.max(NAV + r, this.vh - r)), hold)
        angle = L.dir * Math.PI * 2 * inOut((t - 0.12) / 0.74)
        layerZ = 95
        airborne = 1
        // Climb out from behind the page edge, or tuck back behind it on the way up.
        const edgeNow = (i: number) => (this.sections[i] ? this.sections[i].start - this.scroll : this.vh)
        if (L.emerge && t < 0.24) {
          const edge = clamp(edgeNow(this.at + 1), 0, this.vh)
          clip = mix(edge, this.vh * 1.1, smooth(t / 0.24))
        } else if (t > 0.76 && edgeNow(L.to + 1) < this.vh) {
          clip = mix(this.vh * 1.1, clamp(edgeNow(L.to + 1), 0, this.vh), smooth((t - 0.76) / 0.24))
        }
      }
    }

    // Soft body: spring for squash, lag for scarf, tail and hat.
    const target = crouch
    this.squashV += ((target - this.squash) * 190 - this.squashV * 15) * dt
    this.squash += this.squashV * dt
    if (this.squash < -0.6) this.squash = -0.6
    const kv = ease(9, dt)
    if (dt > 0) {
      this.vel.x = mix(this.vel.x, clamp((x - this.prev.x) / dt / 1400, -1, 1), kv)
      this.vel.y = mix(this.vel.y, clamp((y - this.prev.y) / dt / 1400, -1, 1), kv)
    }
    this.prev = { x, y }

    const sadNow = this.time < this.sadUntil
    this.sad = mix(this.sad, sadNow ? 1 : 0, ease(6, dt))
    const T = this.time
    const calm = still ? 0 : 1
    if (!airborne) y += Math.sin(T * 1.5) * size * 0.014 * calm
    y += this.sad * size * 0.025 * calm
    const flying = airborne ? 0.12 : 0
    const pose: Pose = {
      x, y, size, clip, time: T,
      angle: angle + (airborne ? 0 : Math.sin(T * 0.9) * 0.018 * calm + this.sad * 0.04 * calm),
      sx: 1 + (this.squash * 0.085 + this.sad * 0.015) * calm,
      sy: 1 - (this.squash * 0.14 + this.sad * 0.035) * calm,
      wave: 0.008 * calm,
      bend: [
        (Math.sin(T * 1.1) * 0.022 + this.look.x * 0.03 + this.sad * 0.1 - this.vel.x * 0.05) * calm,
        (Math.sin(T * 1.3 + 0.8) * 0.03 - this.sad * 0.12 - this.vel.x * 0.12 - this.squash * 0.05) * calm,
        (Math.sin(T * 1.7) * 0.07 - this.sad * 0.22 + this.vel.y * 0.3 + flying) * calm,
        (Math.sin(T * 1.4 + 1.5) * 0.09 + this.vel.x * 0.3 + this.vel.y * 0.2 + flying) * calm,
        (Math.sin(T * 1.2 + 2.2) * 0.022 + this.sad * 0.06 + this.squash * 0.04) * calm,
      ],
    }

    if (this.z !== layerZ) {
      this.z = layerZ
      this.layer.style.zIndex = String(layerZ)
    }
    // Development checks read this instead of guessing from pixels.
    if (import.meta.env.DEV) {
      Object.assign(window, { __genie: { x, y, size, angle, at: this.at, t: L?.t ?? null, kind: L?.kind ?? null, u: this.u, vw: this.vw, vh: this.vh, mood: this.shown, starts: this.sections.map((s) => s.start) } })
    }

    if (!this.renderer) {
      const s = this.img.style
      s.width = `${size}px`
      s.transform = `translate3d(${(x - size / 2).toFixed(1)}px,${(y - size / 2).toFixed(1)}px,0) rotate(${pose.angle.toFixed(3)}rad)`
      return
    }
    this.expression(dt, x, y, size, sadNow)
    this.renderer.draw(pose, still ? [] : this.ribbon(pose, !!airborne))
  }

  private expression(dt: number, x: number, y: number, size: number, sadNow: boolean) {
    const dest = this.leap?.kind === 'leap' && this.leap.t > 0.5 ? this.leap.to : this.at
    const s = this.sections[dest]
    const stop = Math.round(this.u)
    let mood: Mood = s.mood
    let glyph = s.glyph
    if (dest === this.track) {
      glyph = TRACK_GLYPHS[stop]
      mood = stop === 4 ? 'heart' : stop === 2 ? 'happy' : 'open'
    }
    if (this.override) {
      if (this.time < this.override.until) mood = this.override.mood
      else this.override = null
    }
    if (sadNow) mood = 'sad'
    this.renderer!.setGlyph(glyph)

    // Swap faces behind a blink.
    if (mood !== this.shown) {
      this.swap = this.reduced ? 0 : Math.max(0, this.swap - dt * 14)
      if (this.swap === 0) this.shown = mood
    } else this.swap = Math.min(1, this.swap + dt * 11)
    this.nextBlink -= dt
    if (this.nextBlink < 0) {
      this.blink = 0
      this.nextBlink = 2.4 + Math.random() * 3
    }
    this.blink = Math.min(1, this.blink + dt * 5)
    const shut = this.reduced ? 1 : Math.min(this.swap, Math.abs(this.blink * 2 - 1))

    let tx = 0
    let ty = 0
    if (this.pointer && !this.leap && !this.reduced) {
      const dx = this.pointer.x - (x + size * 0.13)
      const dy = this.pointer.y - y
      const d = Math.hypot(dx, dy) + size * 0.4
      tx = dx / d
      ty = dy / d
    }
    this.look.x = mix(this.look.x, tx, ease(8, dt))
    this.look.y = mix(this.look.y, ty, ease(8, dt))
    this.renderer!.setFace({
      mood: this.shown, lookX: this.look.x, lookY: this.look.y, lid: smooth(shut), time: this.reduced ? 0 : this.time,
    })
  }

  /** A thin strip through the last third of a second of tail positions, tapering to nothing. */
  private ribbon(p: Pose, air: boolean) {
    const lx = (TAIL_TIP[0] / ART - 0.5) * p.size
    const ly = (TAIL_TIP[1] / ART - 0.5) * p.size
    const c = Math.cos(p.angle)
    const s = Math.sin(p.angle)
    if (air) this.trail.push({ x: p.x + c * lx - s * ly, y: p.y + s * lx + c * ly, t: this.time })
    while (this.trail.length && this.time - this.trail[0].t > 0.38) this.trail.shift()
    const out: number[] = []
    const raw = this.trail
    if (raw.length < 4) return out
    // Curve through the samples, so it stays smooth when frames are far apart.
    const pts: { x: number; y: number }[] = []
    for (let i = 0; i < raw.length - 1; i++) {
      const [a, b, c2, d] = [raw[Math.max(0, i - 1)], raw[i], raw[i + 1], raw[Math.min(raw.length - 1, i + 2)]]
      for (let j = 0; j < 6; j++) {
        const t = j / 6
        const f = (p0: number, p1: number, p2: number, p3: number) =>
          0.5 * (2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (3 * p1 - p0 - 3 * p2 + p3) * t * t * t)
        pts.push({ x: f(a.x, b.x, c2.x, d.x), y: f(a.y, b.y, c2.y, d.y) })
      }
    }
    pts.push(raw[raw.length - 1])
    const n = pts.length
    const w = clamp(p.size * 0.011, 1.8, 4.5)
    for (let i = 0; i < n; i++) {
      const a = pts[Math.max(0, i - 1)]
      const b = pts[Math.min(n - 1, i + 1)]
      const d = Math.hypot(b.x - a.x, b.y - a.y) || 1
      const k = (w * (i / (n - 1))) / d
      const q = pts[i]
      out.push(q.x - (b.y - a.y) * k, q.y + (b.x - a.x) * k, q.x + (b.y - a.y) * k, q.y - (b.x - a.x) * k)
    }
    return out
  }
}

let engine: Engine | null = null
export const setEngine = (e: Engine | null) => (engine = e)
export const goTo = (id: string) => engine?.goTo(id)
export const setMood = (m: Mood, ms: number) => engine?.setMood(m, ms)
