import { pointInFloor } from './footprint';
import type { RoomDoriTarget, RoomKind, RoomZone } from '../types';

export interface RoomKindSpec {
  label: string;
  defaultNames: string[];
  defaultMonitor: boolean;
  defaultRisk: number;
  doriTarget: RoomDoriTarget;
}

export const ROOM_KIND_LIST: RoomKind[] = [
  'retail',
  'cashier',
  'lobby',
  'corridor',
  'storage',
  'backroom',
  'office',
  'restroom',
  'changing_room',
  'other',
];

export const ROOM_KIND_SPECS: Record<RoomKind, RoomKindSpec> = {
  retail: {
    label: 'Khu bán hàng',
    defaultNames: ['Sales Floor', 'Khu bán hàng'],
    defaultMonitor: true,
    defaultRisk: 1.5,
    doriTarget: 'recognize',
  },
  cashier: {
    label: 'Thu ngân / POS',
    defaultNames: ['Cashier', 'Thu ngân / POS'],
    defaultMonitor: true,
    defaultRisk: 3.5,
    doriTarget: 'identify',
  },
  lobby: {
    label: 'Sảnh / Lối vào',
    defaultNames: ['Lobby', 'Sảnh / Lối vào'],
    defaultMonitor: true,
    defaultRisk: 2.5,
    doriTarget: 'identify',
  },
  corridor: {
    label: 'Hành lang',
    defaultNames: ['Corridor', 'Hành lang'],
    defaultMonitor: true,
    defaultRisk: 2.0,
    doriTarget: 'recognize',
  },
  storage: {
    label: 'Kho hàng',
    defaultNames: ['Storage', 'Kho hàng'],
    defaultMonitor: true,
    defaultRisk: 2.5,
    doriTarget: 'recognize',
  },
  backroom: {
    label: 'Hậu cần / Bếp',
    defaultNames: ['Backroom', 'Hậu cần / Bếp'],
    defaultMonitor: true,
    defaultRisk: 2.0,
    doriTarget: 'observe',
  },
  office: {
    label: 'Văn phòng',
    defaultNames: ['Office', 'Văn phòng'],
    defaultMonitor: true,
    defaultRisk: 1.5,
    doriTarget: 'observe',
  },
  restroom: {
    label: 'Nhà vệ sinh',
    defaultNames: ['Restroom', 'Nhà vệ sinh'],
    defaultMonitor: false,
    defaultRisk: 0,
    doriTarget: 'none',
  },
  changing_room: {
    label: 'Phòng thử đồ',
    defaultNames: ['Changing Room', 'Phòng thử đồ'],
    defaultMonitor: false,
    defaultRisk: 0,
    doriTarget: 'none',
  },
  other: {
    label: 'Khu vực khác',
    defaultNames: ['Zone', 'Room', 'Khu vực khác'],
    defaultMonitor: true,
    defaultRisk: 1.0,
    doriTarget: 'observe',
  },
};

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

export function roomPolygonArea(poly: [number, number][]): number {
  if (poly.length < 3) return 0;
  let sum = 0;
  for (let i = 0; i < poly.length; i++) {
    const [x1, y1] = poly[i];
    const [x2, y2] = poly[(i + 1) % poly.length];
    sum += x1 * y2 - x2 * y1;
  }
  return round2(Math.abs(sum) / 2);
}

export function effectiveRoomRisk(room: RoomZone): number {
  if (!room.monitor) return 0;
  if (room.riskWeight != null && Number.isFinite(room.riskWeight)) {
    return Math.max(1, Math.min(5, room.riskWeight));
  }
  const spec = ROOM_KIND_SPECS[room.kind ?? 'retail'] ?? ROOM_KIND_SPECS.other;
  return Math.max(1, spec.defaultRisk);
}

export function applyRoomKind(room: RoomZone, kind: RoomKind): RoomZone {
  const prevSpec = ROOM_KIND_SPECS[room.kind ?? 'retail'] ?? ROOM_KIND_SPECS.other;
  const nextSpec = ROOM_KIND_SPECS[kind] ?? ROOM_KIND_SPECS.other;
  const trimmedName = (room.name || '').trim();
  const baseCheck = trimmedName.replace(/\s+\d+$/, '');
  const isDefaultName = !trimmedName || prevSpec.defaultNames.some((dn) => dn.toLowerCase() === baseCheck.toLowerCase());
  const suffixMatch = trimmedName.match(/\s+(\d+)$/);
  const nextName = isDefaultName
    ? `${nextSpec.defaultNames[0]}${suffixMatch ? ` ${suffixMatch[1]}` : ''}`
    : room.name;

  return {
    ...room,
    kind,
    name: nextName,
    monitor: nextSpec.defaultMonitor,
    riskWeight: nextSpec.defaultRisk,
    doriTarget: nextSpec.doriTarget,
  };
}

function clipPolygonHalfPlane(
  poly: [number, number][],
  insideFn: (p: [number, number]) => boolean,
  intersectFn: (a: [number, number], b: [number, number]) => [number, number]
): [number, number][] {
  if (poly.length < 3) return [];
  const out: [number, number][] = [];
  for (let i = 0; i < poly.length; i++) {
    const curr = poly[i];
    const prev = poly[(i + poly.length - 1) % poly.length];
    const currIn = insideFn(curr);
    const prevIn = insideFn(prev);
    if (currIn) {
      if (!prevIn) out.push(intersectFn(prev, curr));
      out.push(curr);
    } else if (prevIn) {
      out.push(intersectFn(prev, curr));
    }
  }
  const dedup: [number, number][] = [];
  for (const pt of out) {
    const rx = round2(pt[0]);
    const ry = round2(pt[1]);
    const prev = dedup[dedup.length - 1];
    if (!prev || Math.hypot(rx - prev[0], ry - prev[1]) > 0.02) {
      dedup.push([rx, ry]);
    }
  }
  if (dedup.length >= 2 && Math.hypot(dedup[0][0] - dedup[dedup.length - 1][0], dedup[0][1] - dedup[dedup.length - 1][1]) <= 0.02) {
    dedup.pop();
  }
  return dedup;
}

export function splitRoomPolygon(room: RoomZone, axis: 'vertical' | 'horizontal'): [RoomZone, RoomZone] | null {
  if (room.polygon.length < 3) return null;
  const xs = room.polygon.map((p) => p[0]);
  const ys = room.polygon.map((p) => p[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minY = Math.min(...ys), maxY = Math.max(...ys);

  let polyA: [number, number][] = [];
  let polyB: [number, number][] = [];

  if (axis === 'vertical') {
    if (maxX - minX < 0.8) return null;
    const xm = round2((minX + maxX) / 2);
    const hitX = (a: [number, number], b: [number, number]): [number, number] => {
      const dx = b[0] - a[0];
      const t = Math.abs(dx) < 1e-6 ? 0.5 : (xm - a[0]) / dx;
      return [xm, a[1] + t * (b[1] - a[1])];
    };
    polyA = clipPolygonHalfPlane(room.polygon, (p) => p[0] <= xm + 1e-5, hitX);
    polyB = clipPolygonHalfPlane(room.polygon, (p) => p[0] >= xm - 1e-5, hitX);
  } else {
    if (maxY - minY < 0.8) return null;
    const ym = round2((minY + maxY) / 2);
    const hitY = (a: [number, number], b: [number, number]): [number, number] => {
      const dy = b[1] - a[1];
      const t = Math.abs(dy) < 1e-6 ? 0.5 : (ym - a[1]) / dy;
      return [a[0] + t * (b[0] - a[0]), ym];
    };
    polyA = clipPolygonHalfPlane(room.polygon, (p) => p[1] <= ym + 1e-5, hitY);
    polyB = clipPolygonHalfPlane(room.polygon, (p) => p[1] >= ym - 1e-5, hitY);
  }

  const areaA = roomPolygonArea(polyA);
  const areaB = roomPolygonArea(polyB);
  if (polyA.length < 3 || polyB.length < 3 || areaA < 0.4 || areaB < 0.4) return null;

  return [
    { ...room, id: `${room.id}-A`, name: `${room.name} A`, polygon: polyA, areaM2: areaA },
    { ...room, id: `${room.id}-B`, name: `${room.name} B`, polygon: polyB, areaM2: areaB },
  ];
}

function convexHull(points: [number, number][]): [number, number][] {
  if (points.length <= 3) return points;
  const pts = [...points].sort((a, b) => (a[0] === b[0] ? a[1] - b[1] : a[0] - b[0]));
  const cross = (o: [number, number], a: [number, number], b: [number, number]) =>
    (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower: [number, number][] = [];
  for (const p of pts) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop();
    lower.push(p);
  }
  const upper: [number, number][] = [];
  for (let i = pts.length - 1; i >= 0; i--) {
    const p = pts[i];
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop();
    upper.push(p);
  }
  lower.pop();
  upper.pop();
  return [...lower, ...upper].map(([x, y]) => [round2(x), round2(y)]);
}

function simplifyCollinearAndShort(poly: [number, number][]): [number, number][] {
  if (poly.length <= 3) return poly;
  const res: [number, number][] = [];
  const n = poly.length;
  for (let i = 0; i < n; i++) {
    const prev = poly[(i + n - 1) % n];
    const curr = poly[i];
    const next = poly[(i + 1) % n];
    const dx1 = curr[0] - prev[0], dy1 = curr[1] - prev[1];
    const dx2 = next[0] - curr[0], dy2 = next[1] - curr[1];
    const l1 = Math.hypot(dx1, dy1), l2 = Math.hypot(dx2, dy2);
    if (l1 < 1e-4 || l2 < 1e-4) continue;
    const crossNorm = Math.abs(dx1 * dy2 - dy1 * dx2) / (l1 * l2);
    if (crossNorm > 0.03) res.push(curr);
  }
  return res.length >= 3 ? res : poly;
}

function simplifyDouglasPeuckerClosed(poly: [number, number][], eps: number): [number, number][] {
  if (poly.length <= 4) return poly;
  const dp = (pts: [number, number][]): [number, number][] => {
    if (pts.length <= 2) return pts;
    const [ax, ay] = pts[0], [bx, by] = pts[pts.length - 1];
    const dx = bx - ax, dy = by - ay, len = Math.hypot(dx, dy);
    let maxD = -1, idx = -1;
    for (let i = 1; i < pts.length - 1; i++) {
      const [px, py] = pts[i];
      const d = len > 1e-9 ? Math.abs(dy * (px - ax) - dx * (py - ay)) / len : Math.hypot(px - ax, py - ay);
      if (d > maxD) { maxD = d; idx = i; }
    }
    if (maxD > eps && idx > 0) {
      const left = dp(pts.slice(0, idx + 1));
      const right = dp(pts.slice(idx));
      return [...left.slice(0, -1), ...right];
    }
    return [pts[0], pts[pts.length - 1]];
  };
  const mid = Math.floor(poly.length / 2);
  const firstHalf = dp([...poly.slice(0, mid + 1)]);
  const secondHalf = dp([...poly.slice(mid), poly[0]]);
  const combined = [...firstHalf.slice(0, -1), ...secondHalf.slice(0, -1)];
  return combined.length >= 3 ? combined : poly;
}

export function mergeRooms(primary: RoomZone, secondary: RoomZone): RoomZone {
  const allPts = [...primary.polygon, ...secondary.polygon];
  const xs = allPts.map((p) => p[0]);
  const ys = allPts.map((p) => p[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minY = Math.min(...ys), maxY = Math.max(...ys);
  const spanX = Math.max(0.2, maxX - minX);
  const spanY = Math.max(0.2, maxY - minY);
  const cols = Math.min(96, Math.max(16, Math.ceil(spanX / 0.08)));
  const rows = Math.min(96, Math.max(16, Math.ceil(spanY / 0.08)));
  const dx = spanX / cols;
  const dy = spanY / rows;

  const occ: boolean[][] = Array.from({ length: rows }, (_, r) =>
    Array.from({ length: cols }, (_, c) => {
      const cx = minX + (c + 0.5) * dx;
      const cy = minY + (r + 0.5) * dy;
      return pointInFloor([cx, cy], primary.polygon) || pointInFloor([cx, cy], secondary.polygon);
    })
  );

  // Build oriented boundary edges (clockwise in y-down screen coordinates)
  const edges = new Map<string, Array<[number, number]>>();
  const addEdge = (c0: number, r0: number, c1: number, r1: number) => {
    const k = `${c0},${r0}`;
    const list = edges.get(k);
    if (list) list.push([c1, r1]);
    else edges.set(k, [[c1, r1]]);
  };

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      if (!occ[r][c]) continue;
      if (r === 0 || !occ[r - 1][c]) addEdge(c, r, c + 1, r);
      if (c === cols - 1 || !occ[r][c + 1]) addEdge(c + 1, r, c + 1, r + 1);
      if (r === rows - 1 || !occ[r + 1][c]) addEdge(c + 1, r + 1, c, r + 1);
      if (c === 0 || !occ[r][c - 1]) addEdge(c, r + 1, c, r);
    }
  }

  let bestLoop: [number, number][] = [];
  let bestArea = 0;
  while (edges.size > 0) {
    const startKey = edges.keys().next().value as string | undefined;
    if (!startKey) break;
    const [sc, sr] = startKey.split(',').map(Number);
    const loop: [number, number][] = [[round2(minX + sc * dx), round2(minY + sr * dy)]];
    let cc = sc, cr = sr;
    for (let guard = 0; guard < cols * rows * 4 + 16; guard++) {
      const k = `${cc},${cr}`;
      const nexts = edges.get(k);
      if (!nexts || nexts.length === 0) break;
      const [nc, nr] = nexts.pop()!;
      if (nexts.length === 0) edges.delete(k);
      if (nc === sc && nr === sr) break;
      loop.push([round2(minX + nc * dx), round2(minY + nr * dy)]);
      cc = nc;
      cr = nr;
    }
    const simplified = simplifyCollinearAndShort(loop);
    const a = roomPolygonArea(simplified);
    if (simplified.length >= 3 && a > bestArea) {
      bestArea = a;
      bestLoop = simplified;
    }
  }

  let finalPoly = bestLoop.length >= 3 ? bestLoop : convexHull(allPts);
  if (finalPoly.length > 32) {
    for (const eps of [0.02, 0.05, 0.1, 0.2, 0.4, 0.8]) {
      const cand = simplifyDouglasPeuckerClosed(finalPoly, eps);
      if (cand.length >= 3 && cand.length <= 32) { finalPoly = cand; break; }
    }
    if (finalPoly.length > 32) {
      const step = finalPoly.length / 32;
      finalPoly = Array.from({ length: 32 }, (_, i) => finalPoly[Math.floor(i * step)]);
    }
  }
  const keepMon = primary.monitor || secondary.monitor;
  return {
    ...primary,
    polygon: finalPoly,
    areaM2: roomPolygonArea(finalPoly),
    monitor: keepMon,
    riskWeight: Math.max(effectiveRoomRisk(primary), effectiveRoomRisk(secondary)),
  };
}
