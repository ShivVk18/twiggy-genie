/** Everything measured from public/mascot.png, in its own 960px pixel space. The site loads src/assets/mascot.webp, the same picture compressed: cwebp -q 94 -alpha_q 100 -m 6 -sharp_yuv. */
export const ART = 960

/** Printed features that are lifted off the surface so moods and symbols can be redrawn there. */
export const ERASE: [x0: number, y0: number, x1: number, y1: number][] = [
  [472, 444, 588, 522],
  [580, 478, 662, 547],
  [655, 426, 754, 494],
  [662, 621, 759, 713],
]

export const FACE = { x: 603, y: 465, w: 330, h: 210, tilt: -0.122 }
export const DOME = { x: 711, y: 667, w: 100, h: 100, tilt: 0 }

export interface Joint {
  c: [number, number]
  r: [number, number]
  pivot: [number, number]
}
export const JOINTS = {
  head: { c: [540, 320], r: [460, 420], pivot: [560, 620] },
  hat: { c: [430, 170], r: [330, 230], pivot: [500, 340] },
  scarf: { c: [190, 680], r: [280, 190], pivot: [430, 665] },
  tail: { c: [335, 880], r: [220, 150], pivot: [450, 800] },
  tray: { c: [740, 690], r: [230, 170], pivot: [560, 750] },
} satisfies Record<string, Joint>

export const TAIL_TIP: [number, number] = [318, 884]
/** Lowest painted point, as a fraction of the image height. */
export const FOOT = 0.935
