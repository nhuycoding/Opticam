import { boundaryAnchors, snapToBoundary } from './footprint';
import type { Obstacle } from '../types';

export type Pt = [number, number];
export const rad = (d: number) => (d * Math.PI) / 180;
export const deg = (r: number) => (r * 180) / Math.PI;
export const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));
export const snap = (v: number, s: number) => Math.round(v / s) * s;
export const norm360 = (a: number) => ((a % 360) + 360) % 360;
/** Khoá góc xoay ngang theo bước rời rạc Δθ = 15° */
export const snapAngle = (a: number, step = 15) => norm360(Math.round(a / step) * step);
export const round2 = (v: number) => Math.round(v * 100) / 100;

export const center = (o: Obstacle): Pt => [o.x + o.w / 2, o.y + o.h / 2];

export function rectPoly(cx: number, cy: number, w: number, h: number, angDeg: number): Pt[] {
  const c = Math.cos(rad(angDeg)), s = Math.sin(rad(angDeg));
  return ([[-w / 2, -h / 2], [w / 2, -h / 2], [w / 2, h / 2], [-w / 2, h / 2]] as Pt[]).map(
    ([dx, dy]) => [cx + dx * c - dy * s, cy + dx * s + dy * c] as Pt
  );
}
export const obsPoly = (o: Obstacle): Pt[] =>
  o.polygon && o.polygon.length >= 3 ? worldObsPoly(o) : rectPoly(...center(o), o.w, o.h, o.angle);
export const obstacleFitsRoom = (o: Obstacle, width: number, height: number): boolean =>
  obsPoly(o).every(([x, y]) => x >= -0.011 && y >= -0.011 && x <= width + 0.011 && y <= height + 0.011);

function distPointToPolyEdges(px: number, py: number, poly: Pt[]): number {
  let best = Infinity;
  for (let i = 0; i < poly.length; i++) {
    const [ax, ay] = poly[i], [bx, by] = poly[(i + 1) % poly.length];
    const vx = bx - ax, vy = by - ay, len2 = vx * vx + vy * vy;
    const t = len2 > 1e-12 ? clamp(((px - ax) * vx + (py - ay) * vy) / len2, 0, 1) : 0;
    best = Math.min(best, Math.hypot(px - (ax + t * vx), py - (ay + t * vy)));
  }
  return best;
}

function isConvexPoly(poly: Pt[]): boolean {
  if (poly.length < 3) return false;
  let sign = 0;
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i], b = poly[(i + 1) % poly.length], c = poly[(i + 2) % poly.length];
    const cr = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]);
    if (Math.abs(cr) > 1e-9) {
      const s = cr > 0 ? 1 : -1;
      if (sign === 0) sign = s;
      else if (sign !== s) return false;
    }
  }
  return sign !== 0;
}

/** Polygon collision detection (fast SAT for convex quads + exact crossing & strict interior overlap for arbitrary/concave polygons; touching edges remain valid). */
export function satCollide(a: Pt[], b: Pt[]): boolean {
  if (a.length < 3 || b.length < 3) return false;
  let minAx = Infinity, maxAx = -Infinity, minAy = Infinity, maxAy = -Infinity;
  for (const [x, y] of a) {
    if (x < minAx) minAx = x; if (x > maxAx) maxAx = x;
    if (y < minAy) minAy = y; if (y > maxAy) maxAy = y;
  }
  let minBx = Infinity, maxBx = -Infinity, minBy = Infinity, maxBy = -Infinity;
  for (const [x, y] of b) {
    if (x < minBx) minBx = x; if (x > maxBx) maxBx = x;
    if (y < minBy) minBy = y; if (y > maxBy) maxBy = y;
  }
  if (maxAx <= minBx + 1e-9 || maxBx <= minAx + 1e-9 || maxAy <= minBy + 1e-9 || maxBy <= minAy + 1e-9) return false;

  if (a.length <= 4 && b.length <= 4 && isConvexPoly(a) && isConvexPoly(b)) {
    for (const poly of [a, b]) {
      for (let i = 0; i < poly.length; i++) {
        const p = poly[i], q = poly[(i + 1) % poly.length];
        const len = Math.hypot(q[1] - p[1], q[0] - p[0]);
        if (len === 0) continue;
        const ax = -(q[1] - p[1]) / len, ay = (q[0] - p[0]) / len;
        const pa = a.map((v) => v[0] * ax + v[1] * ay), pb = b.map((v) => v[0] * ax + v[1] * ay);
        if (Math.max(...pa) <= Math.min(...pb) + 1e-9 || Math.max(...pb) <= Math.min(...pa) + 1e-9) return false;
      }
    }
    return true;
  }

  // Concave / general polygon intersection: strict edge crossings or strict interior probe containment
  for (let i = 0; i < a.length; i++) {
    const a0 = a[i], a1 = a[(i + 1) % a.length];
    for (let j = 0; j < b.length; j++) {
      const b0 = b[j], b1 = b[(j + 1) % b.length];
      if (cross(b0, b1, a0) * cross(b0, b1, a1) < -1e-9 && cross(a0, a1, b0) * cross(a0, a1, b1) < -1e-9) return true;
    }
  }
  const strictlyInside = (pt: Pt, poly: Pt[]) => pointInPolyLocal(pt[0], pt[1], poly) && distPointToPolyEdges(pt[0], pt[1], poly) > 1e-5;
  for (const pt of a) if (strictlyInside(pt, b)) return true;
  for (const pt of b) if (strictlyInside(pt, a)) return true;
  const edgeProbes = (src: Pt[], dst: Pt[]) => {
    for (let i = 0; i < src.length; i++) {
      const p0 = src[i], p1 = src[(i + 1) % src.length];
      const len = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]);
      if (len < 1e-6) continue;
      const mx = (p0[0] + p1[0]) / 2, my = (p0[1] + p1[1]) / 2;
      const nx = -(p1[1] - p0[1]) / len, ny = (p1[0] - p0[0]) / len;
      const s1: Pt = [mx + nx * 1e-4, my + ny * 1e-4];
      const s2: Pt = [mx - nx * 1e-4, my - ny * 1e-4];
      const probe = pointInPolyLocal(s1[0], s1[1], src) ? s1 : pointInPolyLocal(s2[0], s2[1], src) ? s2 : null;
      if (probe && strictlyInside(probe, dst)) return true;
    }
    return false;
  };
  return edgeProbes(a, b) || edgeProbes(b, a);
}

/** Khoảng cách từ điểm tới hình chữ nhật xoay (0 nếu nằm trong). */
function pointInPolyLocal(px: number, py: number, poly: Pt[]): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if (((yi > py) !== (yj > py)) && px < ((xj - xi) * (py - yi)) / ((yj - yi) || 1e-12) + xi) inside = !inside;
  }
  return inside;
}

function worldObsPoly(o: Obstacle): Pt[] {
  const [cx, cy] = center(o), r = rad(o.angle), cosR = Math.cos(r), sinR = Math.sin(r);
  return (o.polygon ?? []).map(([px, py]) => {
    const dx = o.x + px - cx, dy = o.y + py - cy;
    return [cx + dx * cosR - dy * sinR, cy + dx * sinR + dy * cosR];
  });
}

export function distToObs(px: number, py: number, o: Obstacle): number {
  if (o.polygon && o.polygon.length >= 3) {
    const poly = worldObsPoly(o);
    if (pointInPolyLocal(px, py, poly)) return 0;
    let best = Infinity;
    for (let i = 0; i < poly.length; i++) {
      const [ax, ay] = poly[i], [bx, by] = poly[(i + 1) % poly.length];
      const vx = bx - ax, vy = by - ay, len2 = vx * vx + vy * vy;
      const t = len2 > 1e-12 ? clamp(((px - ax) * vx + (py - ay) * vy) / len2, 0, 1) : 0;
      best = Math.min(best, Math.hypot(px - (ax + t * vx), py - (ay + t * vy)));
    }
    return best;
  }
  const [cx, cy] = center(o);
  const r = rad(-o.angle), dx = px - cx, dy = py - cy;
  const lx = dx * Math.cos(r) - dy * Math.sin(r), ly = dx * Math.sin(r) + dy * Math.cos(r);
  return Math.hypot(Math.max(0, Math.abs(lx) - o.w / 2), Math.max(0, Math.abs(ly) - o.h / 2));
}

/** Returns the segment interval that crosses a rotated obstacle rectangle or custom polygon. */
export function segmentRectInterval(a: Pt, b: Pt, o: Obstacle): [number, number] | null {
  if (o.polygon && o.polygon.length >= 3) {
    const poly = worldObsPoly(o);
    const ts: number[] = [];
    if (pointInPolyLocal(a[0], a[1], poly)) ts.push(0);
    if (pointInPolyLocal(b[0], b[1], poly)) ts.push(1);
    const rx = b[0] - a[0], ry = b[1] - a[1];
    for (let i = 0; i < poly.length; i++) {
      const [cx, cy] = poly[i], [dx, dy] = poly[(i + 1) % poly.length];
      const sx = dx - cx, sy = dy - cy;
      const denom = rx * sy - ry * sx;
      if (Math.abs(denom) < 1e-12) continue;
      const t = ((cx - a[0]) * sy - (cy - a[1]) * sx) / denom;
      const u = ((cx - a[0]) * ry - (cy - a[1]) * rx) / denom;
      if (t >= -1e-9 && t <= 1 + 1e-9 && u >= -1e-9 && u <= 1 + 1e-9) ts.push(clamp(t, 0, 1));
    }
    return ts.length ? [Math.min(...ts), Math.max(...ts)] : null;
  }
  const [cx, cy] = center(o), r = rad(-o.angle);
  const local = ([x, y]: Pt): Pt => {
    const dx = x - cx, dy = y - cy;
    return [dx * Math.cos(r) - dy * Math.sin(r), dx * Math.sin(r) + dy * Math.cos(r)];
  };
  const [x0, y0] = local(a), [x1, y1] = local(b);
  let enter = 0, exit = 1;
  for (const [origin, delta, halfSize] of [
    [x0, x1 - x0, o.w / 2],
    [y0, y1 - y0, o.h / 2]
  ]) {
    if (Math.abs(delta) < 1e-12) {
      if (origin < -halfSize || origin > halfSize) return null;
      continue;
    }
    const near = (-halfSize - origin) / delta, far = (halfSize - origin) / delta;
    enter = Math.max(enter, Math.min(near, far));
    exit = Math.min(exit, Math.max(near, far));
    if (enter > exit) return null;
  }
  return [enter, exit];
}

const cross = (a: Pt, b: Pt, c: Pt) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
export function segHit(a: Pt, b: Pt, c: Pt, d: Pt): boolean {
  return cross(c, d, a) * cross(c, d, b) < 0 && cross(a, b, c) * cross(a, b, d) < 0;
}
/** 2D Ray-Casting: đoạn nhìn a→b có cắt cạnh của vật cản nào không. */
export const rayBlocked = (a: Pt, b: Pt, polys: Pt[][]) =>
  polys.some((p) => p.some((v, i) => segHit(a, b, v, p[(i + 1) % p.length])));

/** Điểm neo ứng viên dọc tường bao, bước = gridM. */
export function wallAnchors(W: number, H: number, step: number, polygon?: Pt[]): Pt[] {
  if (![W, H, step].every((value) => Number.isFinite(value) && value > 0)) throw new Error('Kích thước và bước neo phải lớn hơn 0.');
  if (polygon) return boundaryAnchors(polygon, step);
  const set = new Map<string, Pt>();
  const add = (x: number, y: number) => set.set(`${x.toFixed(2)}_${y.toFixed(2)}`, [round2(x), round2(y)]);
  for (let i = 0; i <= Math.floor(W / step); i++) { add(i * step, 0); add(i * step, H); }
  for (let j = 0; j <= Math.floor(H / step); j++) { add(0, j * step); add(W, j * step); }
  add(W, 0); add(W, H); add(0, H);
  return [...set.values()];
}

/** Snap-to-Wall: ép vị trí về điểm neo gần nhất trên 4 cạnh tường. */
export function snapToWall(x: number, y: number, W: number, H: number, step: number, polygon?: Pt[]): Pt {
  if (polygon) return snapToBoundary([x, y], polygon, step);
  const cx = clamp(x, 0, W), cy = clamp(y, 0, H);
  const d = [cx, W - cx, cy, H - cy], m = Math.min(...d);
  if (m === d[0]) return [0, clamp(snap(cy, step), 0, H)];
  if (m === d[1]) return [W, clamp(snap(cy, step), 0, H)];
  if (m === d[2]) return [clamp(snap(cx, step), 0, W), 0];
  return [clamp(snap(cx, step), 0, W), H];
}

/** Đặt vật cản quanh tâm (cx, cy): snap lưới 0.5m, kẹp trong phòng; Cửa tự khoá vào mép tường (xoay 0°/90°). */
export function placeObstacle(o: Obstacle, cx: number, cy: number, W: number, H: number, g: number): Obstacle {
  if (o.type === 'entrance') {
    const len = Math.max(o.w, o.h), th = Math.min(o.w, o.h);
    const dT = cy, dB = H - cy, dL = cx, dR = W - cx, m = Math.min(dT, dB, dL, dR);
    if (m <= Math.max(0.45, th)) {
      const horiz = m === dT || m === dB;
      const along = (v: number, size: number, max: number) => clamp(snap(clamp(v, size / 2, max - size / 2), g), size / 2, max - size / 2);
      const ncx = horiz ? along(cx, len, W) : m === dL ? th / 2 : W - th / 2;
      const ncy = horiz ? (m === dT ? th / 2 : H - th / 2) : along(cy, len, H);
      return { ...o, w: len, h: th, angle: horiz ? 0 : 90, x: round2(ncx - len / 2), y: round2(ncy - th / 2) };
    }
  }
  const r = rad(o.angle);
  const ex = (o.w / 2) * Math.abs(Math.cos(r)) + (o.h / 2) * Math.abs(Math.sin(r));
  const ey = (o.w / 2) * Math.abs(Math.sin(r)) + (o.h / 2) * Math.abs(Math.cos(r));
  const ncx = clamp(snap(clamp(cx, ex, W - ex), g), ex, W - ex);
  const ncy = clamp(snap(clamp(cy, ey, H - ey), g), ey, H - ey);
  return { ...o, x: round2(ncx - o.w / 2), y: round2(ncy - o.h / 2) };
}
