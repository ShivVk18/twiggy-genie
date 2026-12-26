export interface Route {
  stops: { x: number; y: number }[]
  /** SVG path data */
  d: string
  length: number
  /** Distance along the line at each stop */
  at: number[]
  size: number
  phone: boolean
}

const STEPS = 40

/** The Track route for a stage of w by h, and a sampler shared by the line and the mascot. */
export function makeRoute(w: number, h: number): Route & { point(u: number): { x: number; y: number }; dist(u: number): number } {
  const phone = w < 768
  const inner = Math.min(w, 1500)
  const left = (w - inner) / 2
  const stops = phone
    ? [0.27, 0.73, 0.27, 0.73, 0.4].map((x, i) => ({ x: x * w, y: h * (0.4 + i * 0.128) }))
    : [
        [0.11, 0.84], [0.3, 0.68], [0.5, 0.84], [0.7, 0.62], [0.89, 0.76],
      ].map(([x, y]) => ({ x: left + x * inner, y: y * h }))
  const n = stops.length
  const point = (u: number) => {
    const i = Math.max(0, Math.min(n - 2, Math.floor(u)))
    const t = Math.max(0, Math.min(1, u - i))
    const p0 = stops[Math.max(0, i - 1)]
    const p1 = stops[i]
    const p2 = stops[i + 1]
    const p3 = stops[Math.min(n - 1, i + 2)]
    const f = (a: number, b: number, c: number, d: number) =>
      0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t * t * t)
    return { x: f(p0.x, p1.x, p2.x, p3.x), y: f(p0.y, p1.y, p2.y, p3.y) }
  }
  const cum = [0]
  let d = `M${stops[0].x.toFixed(1)} ${stops[0].y.toFixed(1)}`
  let prev = stops[0]
  for (let i = 1; i <= (n - 1) * STEPS; i++) {
    const p = point(i / STEPS)
    cum.push(cum[i - 1] + Math.hypot(p.x - prev.x, p.y - prev.y))
    d += `L${p.x.toFixed(1)} ${p.y.toFixed(1)}`
    prev = p
  }
  const dist = (u: number) => {
    const f = Math.max(0, Math.min(cum.length - 1, u * STEPS))
    const i = Math.floor(f)
    return cum[i] + ((cum[i + 1] ?? cum[i]) - cum[i]) * (f - i)
  }
  return {
    stops, d, phone, point, dist,
    length: cum[cum.length - 1],
    at: stops.map((_, i) => dist(i)),
    size: phone ? Math.min(124, h * 0.17) : Math.min(290, h * 0.32, w * 0.21),
  }
}
