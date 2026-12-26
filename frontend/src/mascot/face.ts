import { FACE, DOME } from './rig'

export type Mood = 'happy' | 'open' | 'scan' | 'heart' | 'sad'
export type Glyph = 'cutlery' | 'chat' | 'shield' | 'plug' | 'flame' | 'pin' | 'heart'

const LIT = '#fff6ea'
const WARM = '#f7c79b'
const MARK = '#86664f'
const S = 2

export function makeCanvas(w: number, h: number) {
  const c = document.createElement('canvas')
  c.width = w
  c.height = h
  return c
}
export const faceCanvas = () => makeCanvas(FACE.w * S, FACE.h * S)
export const domeCanvas = () => makeCanvas(DOME.w * 3, DOME.h * 3)

function heart(g: CanvasRenderingContext2D, x: number, y: number, r: number) {
  g.beginPath()
  g.moveTo(x, y + r * 0.95)
  g.bezierCurveTo(x - r * 1.7, y - r * 0.15, x - r * 0.85, y - r * 1.25, x, y - r * 0.4)
  g.bezierCurveTo(x + r * 0.85, y - r * 1.25, x + r * 1.7, y - r * 0.15, x, y + r * 0.95)
  g.fill()
}

export interface FaceState {
  mood: Mood
  lookX: number
  lookY: number
  /** 1 open, 0 shut */
  lid: number
  time: number
}

/** Eyes sit where the printed ones were: 88px either side of a point 12px right of centre. */
export function drawFace(c: HTMLCanvasElement, f: FaceState) {
  const g = c.getContext('2d')!
  g.setTransform(S, 0, 0, S, 0, 0)
  g.clearRect(0, 0, FACE.w, FACE.h)
  g.translate(FACE.w / 2 + 12.5, FACE.h / 2 + 7)
  g.lineCap = 'round'
  g.lineJoin = 'round'
  const lx = f.lookX * 13
  const ly = f.lookY * 9

  for (const side of [-1, 1]) {
    const k = side < 0 ? 1 : 0.9 // the far eye is slightly smaller in the artwork
    g.save()
    g.translate(side * 88, 0)
    g.scale(k, k)
    g.fillStyle = g.strokeStyle = LIT
    if (f.mood === 'happy') {
      g.translate(lx * 0.4, ly * 0.4)
      g.scale(1, 0.35 + 0.65 * f.lid)
      g.lineWidth = 15
      g.beginPath()
      g.moveTo(-34, 15)
      g.bezierCurveTo(-24, -20, 24, -20, 34, 15)
      g.stroke()
    } else if (f.mood === 'heart') {
      g.scale(1 + Math.sin(f.time * 5) * 0.05, 1 + Math.sin(f.time * 5) * 0.05)
      g.fillStyle = WARM
      heart(g, 0, 0, 29)
    } else if (f.mood === 'scan') {
      g.translate(Math.sin(f.time * 3.4) * 20, ly * 0.3)
      g.beginPath()
      g.roundRect(-24, -11 * f.lid - 2, 48, 22 * f.lid + 4, 11 * f.lid + 2)
      g.fill()
    } else {
      const sad = f.mood === 'sad'
      const h = Math.max(5, (sad ? 42 : 54) * f.lid)
      g.translate(lx, ly + (sad ? 8 : 0))
      g.beginPath()
      g.roundRect(-18, -h / 2, 36, h, Math.min(18, h / 2))
      if (sad) {
        // Upper lid slopes down to the outside.
        g.clip()
        g.beginPath()
        g.moveTo(-22, side < 0 ? -4 : -26)
        g.lineTo(22, side < 0 ? -26 : -4)
        g.lineTo(22, 30)
        g.lineTo(-22, 30)
      }
      g.fill()
    }
    g.restore()
  }

  g.translate(lx * 0.35, 42 + ly * 0.35)
  g.fillStyle = g.strokeStyle = WARM
  g.lineWidth = 8
  g.beginPath()
  if (f.mood === 'sad') {
    g.moveTo(-19, 13)
    g.quadraticCurveTo(0, -7, 19, 13)
    g.stroke()
  } else if (f.mood === 'scan') {
    g.moveTo(-13, 3)
    g.lineTo(13, 3)
    g.stroke()
  } else if (f.mood === 'open') {
    g.moveTo(-19, -3)
    g.quadraticCurveTo(0, 19, 19, -3)
    g.stroke()
  } else {
    g.moveTo(-25, -14)
    g.quadraticCurveTo(0, -11, 25, -14)
    g.quadraticCurveTo(31, -14, 30, -6)
    g.bezierCurveTo(27, 32, -27, 32, -30, -6)
    g.quadraticCurveTo(-31, -14, -25, -14)
    g.fill()
  }
}

export function drawGlyph(c: HTMLCanvasElement, glyph: Glyph) {
  const g = c.getContext('2d')!
  g.setTransform(c.width / 100, 0, 0, c.height / 100, 0, 0)
  g.clearRect(0, 0, 100, 100)
  g.fillStyle = g.strokeStyle = MARK
  g.lineCap = g.lineJoin = 'round'
  g.beginPath()
  const cut = (fn: () => void) => {
    g.globalCompositeOperation = 'destination-out'
    g.beginPath()
    fn()
    g.globalCompositeOperation = 'source-over'
  }
  switch (glyph) {
    case 'cutlery':
      g.lineWidth = 7
      for (const x of [15, 28, 41]) {
        g.moveTo(x, 16)
        g.lineTo(x + 1, 36)
      }
      g.stroke()
      g.beginPath()
      g.roundRect(11.5, 32, 34, 19, [3, 3, 15, 15])
      g.fill()
      g.lineWidth = 12
      g.beginPath()
      g.moveTo(31, 52)
      g.lineTo(37, 80)
      g.moveTo(71, 52)
      g.lineTo(67, 80)
      g.stroke()
      g.beginPath()
      g.ellipse(72, 34, 17, 20.5, 0, 0, 7)
      g.fill()
      break
    case 'chat':
      g.roundRect(12, 18, 76, 52, 20)
      g.moveTo(28, 62)
      g.lineTo(27, 87)
      g.lineTo(53, 66)
      g.fill()
      for (const x of [32, 50, 68]) cut(() => { g.arc(x, 44, 5.5, 0, 7); g.fill() })
      break
    case 'shield':
      g.moveTo(50, 9)
      g.quadraticCurveTo(68, 22, 84, 22)
      g.bezierCurveTo(86, 56, 74, 78, 50, 91)
      g.bezierCurveTo(26, 78, 14, 56, 16, 22)
      g.quadraticCurveTo(32, 22, 50, 9)
      g.fill()
      cut(() => { g.lineWidth = 9; g.moveTo(34, 50); g.lineTo(46, 62); g.lineTo(67, 38); g.stroke() })
      break
    case 'plug':
      g.lineWidth = 11
      g.moveTo(35, 14)
      g.lineTo(35, 32)
      g.moveTo(65, 14)
      g.lineTo(65, 32)
      g.moveTo(50, 70)
      g.lineTo(50, 90)
      g.stroke()
      g.beginPath()
      g.roundRect(18, 34, 64, 38, [7, 7, 30, 30])
      g.fill()
      break
    case 'flame':
      g.moveTo(54, 7)
      g.bezierCurveTo(58, 30, 84, 38, 81, 64)
      g.bezierCurveTo(79, 82, 66, 92, 50, 92)
      g.bezierCurveTo(32, 92, 19, 80, 19, 62)
      g.bezierCurveTo(19, 48, 27, 41, 32, 32)
      g.bezierCurveTo(35, 40, 38, 43, 42, 43)
      g.bezierCurveTo(48, 32, 46, 18, 54, 7)
      g.fill()
      cut(() => { g.ellipse(50, 74, 11, 13, 0, 0, 7); g.fill() })
      break
    case 'pin':
      g.moveTo(50, 92)
      g.bezierCurveTo(28, 66, 20, 54, 20, 39)
      g.arc(50, 39, 30, Math.PI, 0)
      g.bezierCurveTo(80, 54, 72, 66, 50, 92)
      g.fill()
      cut(() => { g.arc(50, 39, 11, 0, 7); g.fill() })
      break
    case 'heart':
      heart(g, 50, 52, 36)
      break
  }
}
