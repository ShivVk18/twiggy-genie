import { drawFace, drawGlyph, domeCanvas, faceCanvas, makeCanvas, type FaceState, type Glyph } from './face'
import { ART, DOME, ERASE, FACE, FOOT, JOINTS } from './rig'

export interface Pose {
  x: number
  y: number
  size: number
  angle: number
  sx: number
  sy: number
  /** Screen y below which he is hidden, used only while he climbs out from behind a page. */
  clip: number
  /** head, hat, scarf, tail, tray, in radians */
  bend: [number, number, number, number, number]
  wave: number
  time: number
}

const VERT = `#version 300 es
precision highp float;
in vec2 a;
uniform vec2 uRes, uPos, uScale, uC[5], uR[5], uP[5];
uniform float uSize, uAngle, uBend[5], uWave, uTime;
out vec2 vUv;
vec2 turn(vec2 p, float r) { float c = cos(r), s = sin(r); return vec2(c*p.x - s*p.y, s*p.x + c*p.y); }
void main() {
  vUv = a;
  vec2 p = a;
  for (int i = 0; i < 5; i++) {
    float w = 1.0 - smoothstep(0.2, 1.0, length((a - uC[i]) / uR[i]));
    p += turn(p - uP[i], uBend[i] * w) - (p - uP[i]);
    if (i == 2) p.y += sin(uTime * 2.6 + a.x * 16.0) * w * uWave;
    if (i == 3) p.x += sin(uTime * 2.1 + a.y * 9.0) * w * uWave * 0.6;
  }
  vec2 foot = vec2(0.5, ${FOOT});
  p = (p - foot) * uScale + foot;
  p = turn(p - 0.5, uAngle) * uSize + uPos;
  gl_Position = vec4(p.x / uRes.x * 2.0 - 1.0, 1.0 - p.y / uRes.y * 2.0, 0.0, 1.0);
}`

const box = (b: typeof FACE) =>
  `vec4(${[b.x, b.y, b.w, b.h].map((n) => (n / ART).toFixed(5)).join(',')}), ${b.tilt.toFixed(4)}`

const FRAG = `#version 300 es
precision highp float;
in vec2 vUv;
uniform sampler2D uBase, uFace, uDome;
uniform float uClip, uH;
out vec4 o;
vec4 layer(sampler2D t, vec4 b, float r) {
  vec2 d = vUv - b.xy;
  float c = cos(r), s = sin(r);
  vec2 q = vec2(c*d.x + s*d.y, -s*d.x + c*d.y) / b.zw + 0.5;
  vec4 v = texture(t, q);
  return (q.x < 0.0 || q.y < 0.0 || q.x > 1.0 || q.y > 1.0) ? vec4(0.0) : v;
}
void main() {
  if (uH - gl_FragCoord.y > uClip) discard;
  o = texture(uBase, vUv);
  vec4 f = layer(uFace, ${box(FACE)});
  o = f + o * (1.0 - f.a);
  vec4 d = layer(uDome, ${box(DOME)});
  o = d + o * (1.0 - d.a);
}`

const RVERT = `#version 300 es
in vec2 a; uniform vec2 uRes;
void main() { gl_Position = vec4(a.x / uRes.x * 2.0 - 1.0, 1.0 - a.y / uRes.y * 2.0, 0.0, 1.0); }`
const RFRAG = `#version 300 es
precision mediump float; uniform vec4 uCol; uniform float uClip, uH; out vec4 o;
void main() { if (uH - gl_FragCoord.y > uClip) discard; o = uCol; }`

/** Fill each printed feature from the pixels around it, so the surface underneath stays the artwork's own. */
function liftFeatures(img: HTMLImageElement) {
  const c = makeCanvas(img.naturalWidth, img.naturalHeight)
  const g = c.getContext('2d', { willReadFrequently: true })!
  g.drawImage(img, 0, 0)
  const k = c.width / ART
  for (const r of ERASE) {
    const [x0, y0, x1, y1] = r.map((v) => Math.round(v * k))
    const w = x1 - x0
    const h = y1 - y0
    const d = g.getImageData(x0, y0, w, h)
    const src = new Uint8ClampedArray(d.data)
    const at = (x: number, y: number, ch: number) => src[(y * w + x) * 4 + ch]
    for (let y = 1; y < h - 1; y++)
      for (let x = 1; x < w - 1; x++) {
        const wx = 1 / x + 1 / (w - 1 - x)
        const wy = 1 / y + 1 / (h - 1 - y)
        for (let ch = 0; ch < 3; ch++) {
          const s =
            at(0, y, ch) / x + at(w - 1, y, ch) / (w - 1 - x) + at(x, 0, ch) / y + at(x, h - 1, ch) / (h - 1 - y)
          d.data[(y * w + x) * 4 + ch] = s / (wx + wy)
        }
      }
    g.putImageData(d, x0, y0)
  }
  return c
}

export class Renderer {
  private gl: WebGL2RenderingContext
  private mesh: WebGLProgram
  private line: WebGLProgram
  private meshVao: WebGLVertexArrayObject
  private lineVao: WebGLVertexArrayObject
  private lineBuf: WebGLBuffer
  private count: number
  private tex: WebGLTexture[]
  private face = faceCanvas()
  private dome = domeCanvas()
  private glyph: Glyph | null = null
  private faceKey = ''
  private locs = new Map<string, WebGLUniformLocation | null>()
  private w = 1
  private h = 1
  private dpr = 1
  private canvas: HTMLCanvasElement

  /** Throws when WebGL2 is not available; the caller then shows the plain PNG. */
  constructor(canvas: HTMLCanvasElement, img: HTMLImageElement) {
    this.canvas = canvas
    const gl = canvas.getContext('webgl2', { alpha: true, premultipliedAlpha: true, antialias: true })
    if (!gl) throw new Error('WebGL2 unavailable')
    this.gl = gl
    this.mesh = this.program(VERT, FRAG)
    this.line = this.program(RVERT, RFRAG)

    const N = 40
    const pts: number[] = []
    for (let y = 0; y < N; y++)
      for (let x = 0; x < N; x++) {
        const [a, b, c, d] = [x / N, y / N, (x + 1) / N, (y + 1) / N]
        pts.push(a, b, c, b, a, d, c, b, c, d, a, d)
      }
    this.count = pts.length / 2
    this.meshVao = gl.createVertexArray()!
    gl.bindVertexArray(this.meshVao)
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer())
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(pts), gl.STATIC_DRAW)
    gl.enableVertexAttribArray(0)
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0)

    this.lineVao = gl.createVertexArray()!
    this.lineBuf = gl.createBuffer()!
    gl.bindVertexArray(this.lineVao)
    gl.bindBuffer(gl.ARRAY_BUFFER, this.lineBuf)
    gl.enableVertexAttribArray(0)
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0)

    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true)
    this.tex = [0, 1, 2].map((i) => {
      const t = gl.createTexture()!
      gl.activeTexture(gl.TEXTURE0 + i)
      gl.bindTexture(gl.TEXTURE_2D, t)
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE)
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR)
      return t
    })
    this.upload(0, liftFeatures(img))

    gl.useProgram(this.mesh)
    const flat = (k: 'c' | 'r' | 'pivot') => Object.values(JOINTS).flatMap((j) => j[k].map((v) => v / ART))
    gl.uniform2fv(this.u(this.mesh, 'uC'), flat('c'))
    gl.uniform2fv(this.u(this.mesh, 'uR'), flat('r'))
    gl.uniform2fv(this.u(this.mesh, 'uP'), flat('pivot'))
    gl.uniform1i(this.u(this.mesh, 'uBase'), 0)
    gl.uniform1i(this.u(this.mesh, 'uFace'), 1)
    gl.uniform1i(this.u(this.mesh, 'uDome'), 2)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA)
  }

  private program(v: string, f: string) {
    const gl = this.gl
    const p = gl.createProgram()!
    for (const [type, src] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]] as const) {
      const s = gl.createShader(type)!
      gl.shaderSource(s, src)
      gl.compileShader(s)
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) ?? 'shader')
      gl.attachShader(p, s)
    }
    gl.bindAttribLocation(p, 0, 'a')
    gl.linkProgram(p)
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p) ?? 'link')
    return p
  }

  private u(p: WebGLProgram, name: string) {
    const key = (p === this.mesh ? 'm' : 'l') + name
    if (!this.locs.has(key)) this.locs.set(key, this.gl.getUniformLocation(p, name))
    return this.locs.get(key)!
  }

  private upload(i: number, src: HTMLCanvasElement) {
    const gl = this.gl
    gl.activeTexture(gl.TEXTURE0 + i)
    gl.bindTexture(gl.TEXTURE_2D, this.tex[i])
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, src)
    gl.generateMipmap(gl.TEXTURE_2D)
  }

  resize(w: number, h: number) {
    this.w = w
    this.h = h
    this.dpr = Math.min(window.devicePixelRatio || 1, 2, 3200 / w)
    this.canvas.width = Math.round(w * this.dpr)
    this.canvas.height = Math.round(h * this.dpr)
    this.gl.viewport(0, 0, this.canvas.width, this.canvas.height)
  }

  setGlyph(g: Glyph) {
    if (g === this.glyph) return
    this.glyph = g
    drawGlyph(this.dome, g)
    this.upload(2, this.dome)
  }

  setFace(f: FaceState) {
    const live = f.mood === 'scan' || f.mood === 'heart'
    const key = [f.mood, f.lookX.toFixed(2), f.lookY.toFixed(2), f.lid.toFixed(2), live ? f.time.toFixed(2) : ''].join()
    if (key === this.faceKey) return
    this.faceKey = key
    drawFace(this.face, f)
    this.upload(1, this.face)
  }

  /** ribbon: triangle strip points in screen pixels */
  draw(p: Pose, ribbon: number[]) {
    const gl = this.gl
    gl.clearColor(0, 0, 0, 0)
    gl.clear(gl.COLOR_BUFFER_BIT)
    const clip = p.clip * this.dpr
    if (ribbon.length >= 8) {
      gl.useProgram(this.line)
      gl.bindVertexArray(this.lineVao)
      gl.bindBuffer(gl.ARRAY_BUFFER, this.lineBuf)
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(ribbon), gl.DYNAMIC_DRAW)
      gl.uniform2f(this.u(this.line, 'uRes'), this.w, this.h)
      gl.uniform4f(this.u(this.line, 'uCol'), 0x80 / 255, 0x61 / 255, 0x4d / 255, 1)
      gl.uniform1f(this.u(this.line, 'uClip'), clip)
      gl.uniform1f(this.u(this.line, 'uH'), this.canvas.height)
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, ribbon.length / 2)
    }
    gl.useProgram(this.mesh)
    gl.bindVertexArray(this.meshVao)
    const m = this.mesh
    gl.uniform2f(this.u(m, 'uRes'), this.w, this.h)
    gl.uniform2f(this.u(m, 'uPos'), p.x, p.y)
    gl.uniform2f(this.u(m, 'uScale'), p.sx, p.sy)
    gl.uniform1f(this.u(m, 'uSize'), p.size)
    gl.uniform1f(this.u(m, 'uAngle'), p.angle)
    gl.uniform1fv(this.u(m, 'uBend'), p.bend)
    gl.uniform1f(this.u(m, 'uWave'), p.wave)
    gl.uniform1f(this.u(m, 'uTime'), p.time)
    gl.uniform1f(this.u(m, 'uClip'), clip)
    gl.uniform1f(this.u(m, 'uH'), this.canvas.height)
    gl.drawArrays(gl.TRIANGLES, 0, this.count)
  }
}
