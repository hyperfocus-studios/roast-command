// Shapes for animals whose body does not run level from nose to tail: upright, crouched, or with limbs that point any way.

const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = a => { const l = Math.hypot(...a) || 1; return a.map(v => v / l); };
const STEPS = 2;

// A smooth tube through rows of [x, y, z, half height, half width], as rings for cuts3d.js.
// Ring angles, for a wedge `a`: 90 is the outer side. 0 is up on a path that runs toward the tail, and the rear on one that runs down.
export function along(rows) {
  const row = i => rows[Math.max(0, Math.min(rows.length - 1, i))], pts = [];
  for (let i = 0; i < rows.length - 1; i++) for (let s = 0; s < STEPS; s++) {
    const t = s / STEPS, [a, b, c, d] = [row(i - 1), row(i), row(i + 1), row(i + 2)];
    pts.push(b.map((v, k) => k < 3 ? v + t * (c[k] - a[k] + t * (2 * a[k] - 5 * v + 4 * c[k] - d[k] + t * (3 * v - a[k] - 3 * c[k] + d[k]))) / 2 : v + t * (c[k] - v)));
  }
  pts.push(rows[rows.length - 1]);
  return pts.map((r, i) => {
    const a = pts[Math.max(0, i - 1)], b = pts[Math.min(pts.length - 1, i + 1)], d = unit([0, 1, 2].map(k => b[k] - a[k]));
    const q = unit([0, 1, 0].map((v, k) => v - d[1] * d[k])), p = cross(d, q);
    return { c: r.slice(0, 3), p: p.map(v => v * r[3]), q: q.map(v => v * r[4]) };
  });
}
// the rings between two rows (whole or half numbers)
export const part = (path, from, to) => path.slice(from * STEPS, to * STEPS + 1);
// a round bump, such as an eye
export const ball = (x, y, z, r) => [[-1, 0.05], [-0.8, 0.6], [-0.35, 0.94], [0.2, 0.98], [0.7, 0.71], [1, 0.05]].map(([h, w]) => ({ c: [x, y, z + h * r], p: [w * r, 0, 0], q: [0, w * r, 0] }));
// a spike from `a` to `b`: a tooth, claw or scale. r: half length and half width of its foot
export const spike = (a, b, r, w = r) => [{ c: a, p: [r, 0, 0], q: [0, w, 0] }, { c: b, p: [r * 0.08, 0, 0], q: [0, w * 0.08, 0] }];
