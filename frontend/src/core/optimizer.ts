import { floorOutline, pointInFloor, segmentInFloor } from './footprint';
import { ceilingCameraHeight, ceilingHeightFor, cameraProjection, normalizeCameraPlacement } from './camera';
import { canPlaceCeilingCamera } from './cameraEditing';
import { clamp, snapToWall, distToObs, rad, segmentRectInterval, snapAngle, wallAnchors, type Pt } from './geometry';
import type { Camera, Layout, Obstacle, OptimizationAlgorithm, Weight, Zone } from '../types';
import {
  blockerObstacles, DORI_FACTOR, DORI_MIN, doriOf, DUAL_HEIGHT_SCORING, dualEffectiveFactor,
  evaluate, FACE_Z, HAND_Z, RISK_RED_THRESHOLD, RISK_YELLOW_THRESHOLD, riskBand, type DualHeightConfig
} from './optics';

export const makeCamera = (id: string, x: number, y: number, pan: number): Camera =>
  ({ id, x, y, pan: snapAngle(pan), fov: 85, res: 2560, range: 10, height: 2.4, model: 'Dome IP 4MP (2560px, ống kính 2.8mm)' });

/** Baseline 1: 4 camera ở 4 góc tường theo thói quen thợ lắp đặt. */
export const manualFourCorners = (l: Layout): Camera[] => [
  makeCamera('CAM-01', 0, 0, 45), makeCamera('CAM-02', l.widthM, 0, 135),
  makeCamera('CAM-03', l.widthM, l.heightM, 225), makeCamera('CAM-04', 0, l.heightM, 315)
 ].map((c) => {
  if (!l.floorPolygon) return { ...c, target: 'Góc tường (đặt thủ công)' };
  const [x, y] = snapToWall(c.x, c.y, l.widthM, l.heightM, l.gridM, l.floorPolygon);
  const points = floorOutline(l);
  const cx = points.reduce((sum, point) => sum + point[0], 0) / points.length;
  const cy = points.reduce((sum, point) => sum + point[1], 0) / points.length;
  return { ...c, x, y, pan: snapAngle(Math.atan2(cy - y, cx - x) * 180 / Math.PI), target: 'Tường bao (đặt thủ công)' };
}).map(camera => normalizeCameraPlacement(camera, l));

const TARGET = { red: 'Vùng trọng yếu', yellow: 'Vùng ưu tiên', green: 'Lối đi chung' } as const;
const F = (p: number) => DORI_FACTOR[doriOf(p)];

export type OptTraceStep =
  | { kind: 'scan'; label: string; candidateCount?: number; k?: number }
  | { kind: 'probe_k'; k: number; maxK: number; met: boolean; red: number; yellow: number; hand?: number }
  | { kind: 'place'; index: number; total: number; camera: Camera; cameras: Camera[]; reason: string; red: number; yellow: number; hand?: number }
  | { kind: 'move'; pass: number; index: number; from: Camera; to: Camera; cameras: Camera[]; moved: boolean; rotated: boolean; red: number; yellow: number; hand?: number };

export const placeBatchSize = (totalCameras: number): number =>
  Math.floor(Math.max(0, totalCameras) / 25) + 1;

export interface Candidate { cam: Camera; ppm: Float32Array; handPpm?: Float32Array; activeIdx?: Int32Array; poseId?: string }
type Profile = Pick<Camera, 'fov' | 'res' | 'range' | 'height' | 'model' | 'tilt' | 'vfov' | 'ceilingDrop'>;
export interface CandOpts {
  anchorStep?: number;
  angleStep?: number;
  cameraProfile?: Profile;
  cameraProfiles?: Profile[];
  mounts?: 'wall' | 'mixed' | 'ceiling';
  algorithm?: OptimizationAlgorithm;
  dualHeight?: boolean;
  maxCandidateCells?: number;
  maxCandidates?: number;
  bounds?: { minX: number; maxX: number; minY: number; maxY: number };
  targetCount?: number;
  startK?: number;
  onProgress?: (progress: { pct: number; label: string }) => void;
  onStep?: (step: OptTraceStep) => void;
  recordTrace?: boolean;
  redTarget?: number;
  yellowTarget?: number;
  handTarget?: number;
  aisleAnchors?: boolean;
  lambdaRed?: number;
  lambdaYel?: number;
  stage1Frac?: number;
  hardSepFactor?: number;
  crowdWeight?: number;
  crowdRadiusK?: number;
  distBonusW?: number;
  dualConfig?: Partial<DualHeightConfig>;
}
export interface OptimizationDiagnostics {
  algorithm: OptimizationAlgorithm;
  greedyScore: number;
  finalScore: number;
  iterations: number;
  candidateCount: number;
  ms: number;
}
const poseKey = (c: Camera) => [c.mount ?? 'wall', c.x, c.y, c.pan, c.tilt ?? 20, c.height].join('/');
const profileOnly = (p?: Profile): Profile | undefined => p && ({ fov: p.fov, res: p.res, range: p.range, height: p.height, model: p.model, tilt: p.tilt, vfov: p.vfov, ceilingDrop: p.ceilingDrop });

interface CompiledObs {
  raw: Obstacle;
  hasPoly: boolean;
  cx: number;
  cy: number;
  hw: number;
  hh: number;
  cosA: number;
  sinA: number;
  elev: number;
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
}

function compileObstacles(obstacles: Obstacle[]): CompiledObs[] {
  const out: CompiledObs[] = [];
  for (const o of obstacles) {
    if (o.elev <= 0) continue;
    const cx = o.x + o.w / 2, cy = o.y + o.h / 2;
    const hw = o.w / 2, hh = o.h / 2;
    const r = rad(-o.angle), cosA = Math.cos(r), sinA = Math.sin(r);
    if (o.polygon && o.polygon.length >= 3) {
      const rp = rad(o.angle), cp = Math.cos(rp), sp = Math.sin(rp);
      let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
      for (const [px, py] of o.polygon) {
        const dx = o.x + px - cx, dy = o.y + py - cy;
        const wx = cx + dx * cp - dy * sp, wy = cy + dx * sp + dy * cp;
        if (wx < minX) minX = wx; if (wx > maxX) maxX = wx;
        if (wy < minY) minY = wy; if (wy > maxY) maxY = wy;
      }
      out.push({ raw: o, hasPoly: true, cx, cy, hw, hh, cosA, sinA, elev: o.elev, minX, maxX, minY, maxY });
    } else {
      const rp = rad(o.angle), cp = Math.abs(Math.cos(rp)), sp = Math.abs(Math.sin(rp));
      const ex = hw * cp + hh * sp, ey = hw * sp + hh * cp;
      out.push({ raw: o, hasPoly: false, cx, cy, hw, hh, cosA, sinA, elev: o.elev, minX: cx - ex, maxX: cx + ex, minY: cy - ey, maxY: cy + ey });
    }
  }
  return out;
}

function isConvexFloor(fp: Pt[] | undefined, free: Zone[]): boolean {
  if (!fp || fp.length < 3) return false;
  let sign = 0;
  for (let i = 0; i < fp.length; i++) {
    const [ax, ay] = fp[i], [bx, by] = fp[(i + 1) % fp.length], [cx, cy] = fp[(i + 2) % fp.length];
    const cross = (bx - ax) * (cy - by) - (by - ay) * (cx - bx);
    if (Math.abs(cross) > 1e-9) {
      const s = cross > 0 ? 1 : -1;
      if (sign === 0) sign = s;
      else if (sign !== s) return false;
    }
  }
  return free.every((z) => pointInFloor([z.cx, z.cy], fp));
}

/** Fast concave polygon ray test avoiding allocations unless the segment actually touches/crosses a wall. */
function segmentInConcaveFloor(
  ax: number, ay: number, bx: number, by: number,
  fp: Pt[], edges: Array<{ ax: number; ay: number; ex: number; ey: number; minx: number; maxx: number; miny: number; maxy: number }>
): boolean {
  const sminX = ax < bx ? ax : bx, smaxX = ax > bx ? ax : bx;
  const sminY = ay < by ? ay : by, smaxY = ay > by ? ay : by;
  const dx = bx - ax, dy = by - ay;
  for (let i = 0; i < edges.length; i++) {
    const e = edges[i];
    if (smaxX < e.minx - 1e-7 || sminX > e.maxx + 1e-7 || smaxY < e.miny - 1e-7 || sminY > e.maxy + 1e-7) continue;
    const denom = dx * e.ey - dy * e.ex;
    if (Math.abs(denom) < 1e-10) return segmentInFloor([ax, ay], [bx, by], fp);
    const t = ((e.ax - ax) * e.ey - (e.ay - ay) * e.ex) / denom;
    if (t > 1e-9 && t < 1 - 1e-9) {
      const u = ((e.ax - ax) * dy - (e.ay - ay) * dx) / denom;
      if (u >= -1e-9 && u <= 1 + 1e-9) return segmentInFloor([ax, ay], [bx, by], fp);
    }
  }
  return pointInFloor([(ax + bx) * 0.5, (ay + by) * 0.5], fp);
}

/** Bounded, deterministic wall/ceiling sampling. Both solvers use exactly this pool. */
export function buildCandidates(l: Layout, free: Zone[], opts: CandOpts = {}): Candidate[] {
  let step = opts.anchorStep ?? Math.max(l.gridM, 0.5);
  const angleStep = opts.angleStep ?? 30;
  if (!Number.isFinite(step) || step <= 0 || !Number.isFinite(angleStep) || angleStep <= 0) throw new Error('Bước lấy mẫu phải lớn hơn 0.');
  if (!free.length) return [];
  const mounts = opts.mounts ?? l.optimization?.mounts ?? 'mixed';
  const profile = opts.cameraProfile, obstacles = blockerObstacles(l);
  const ceilingHeight = ceilingHeightFor(l), drop = profile?.ceilingDrop ?? 0.15;
  const wallTilt = profile?.tilt ?? 20;
  const wallTilts = [...new Set([wallTilt, Math.max(0, wallTilt - 15), Math.min(90, wallTilt + 15)])];
  const ceilingTilts = [...new Set([35, 55, 75, 90, ...(profile?.tilt !== undefined ? [profile.tilt] : [])])];
  const aislePoints = (() => {
    if (!(opts.aisleAnchors ?? opts.dualHeight) || obstacles.length < 2) return { wall: [] as Pt[], ceil: [] as Pt[] };
    const boxes = obstacles
      .filter(o => o.elev >= 1.2 && o.type === 'shelf')
      .map(o => {
        const rp = rad(o.angle), c = Math.abs(Math.cos(rp)), s = Math.abs(Math.sin(rp));
        const cx = o.x + o.w / 2, cy = o.y + o.h / 2;
        const ex = (o.w / 2) * c + (o.h / 2) * s, ey = (o.w / 2) * s + (o.h / 2) * c;
        return { x0: cx - ex, x1: cx + ex, y0: cy - ey, y1: cy + ey };
      });
    const xs = new Set<number>(), ys = new Set<number>();
    const wallPts: Pt[] = [], ceilPts: Pt[] = [];
    for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i], b = boxes[j];
      const ovY = Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0);
      const gapX = Math.max(a.x0, b.x0) - Math.min(a.x1, b.x1);
      if (ovY >= 0.8 && gapX >= 0.6 && gapX <= 2.4) {
        const mx = Math.round((Math.min(a.x1, b.x1) + gapX * 0.5) * 4) / 4;
        if (!xs.has(mx)) {
          xs.add(mx);
          const yLo = Math.max(0.5, Math.min(a.y0, b.y0)), yHi = Math.min(l.heightM - 0.5, Math.max(a.y1, b.y1));
          wallPts.push(snapToWall(mx, 0, l.widthM, l.heightM, l.gridM, l.floorPolygon));
          wallPts.push(snapToWall(mx, l.heightM, l.widthM, l.heightM, l.gridM, l.floorPolygon));
          for (const frac of [0.15, 0.5, 0.85]) {
            const cy = Math.round((yLo + (yHi - yLo) * frac) * 4) / 4;
            if (!l.floorPolygon || pointInFloor([mx, cy], l.floorPolygon)) ceilPts.push([mx, cy]);
          }
        }
      }
      const ovX = Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0);
      const gapY = Math.max(a.y0, b.y0) - Math.min(a.y1, b.y1);
      if (ovX >= 0.8 && gapY >= 0.6 && gapY <= 2.4) {
        const my = Math.round((Math.min(a.y1, b.y1) + gapY * 0.5) * 4) / 4;
        if (!ys.has(my)) {
          ys.add(my);
          const xLo = Math.max(0.5, Math.min(a.x0, b.x0)), xHi = Math.min(l.widthM - 0.5, Math.max(a.x1, b.x1));
          wallPts.push(snapToWall(0, my, l.widthM, l.heightM, l.gridM, l.floorPolygon));
          wallPts.push(snapToWall(l.widthM, my, l.widthM, l.heightM, l.gridM, l.floorPolygon));
          for (const frac of [0.15, 0.5, 0.85]) {
            const cx = Math.round((xLo + (xHi - xLo) * frac) * 4) / 4;
            if (!l.floorPolygon || pointInFloor([cx, my], l.floorPolygon)) ceilPts.push([cx, my]);
          }
        }
      }
    }
    return { wall: wallPts, ceil: ceilPts };
  })();
  const configurations = (spacing: number, aStep = angleStep, tiltCap = 99): Camera[] => {
    const result: Camera[] = [];
    const seenAnchor = new Set<string>();
    const wTilts = wallTilts.slice(0, tiltCap);
    const cTilts = ceilingTilts.slice(0, tiltCap);
    const add = (x: number, y: number, mount: 'wall' | 'ceiling', tilts: number[]) => {
      if (opts.bounds && (x < opts.bounds.minX || x > opts.bounds.maxX || y < opts.bounds.minY || y > opts.bounds.maxY)) return;
      const aKey = `${mount}:${x.toFixed(2)},${y.toFixed(2)}`;
      if (seenAnchor.has(aKey)) return;
      seenAnchor.add(aKey);
      const defaults = makeCamera('', x, y, 0);
      const height = mount === 'ceiling' ? ceilingCameraHeight(l, drop) : Math.min(profile?.height ?? defaults.height, ceilingHeight - 0.3);
      if (l.rooms?.some((rm) => !rm.monitor && pointInFloor([x, y], rm.polygon))) return;
      if (mount === 'ceiling' ? !canPlaceCeilingCamera({ ...defaults, x, y, height }, l) : obstacles.some(o => o.elev >= height - 0.08 && distToObs(x, y, o) < 0.12)) return;
      if (mount === 'ceiling' && l.widthM * l.heightM >= 300 && (opts.targetCount ?? 0) <= 45 && obstacles.some(o => o.elev >= 1.5 && distToObs(x, y, o) < 0.25)) return;
      const phase = aStep >= 60 ? ((Math.round(x + y) & 1) * (aStep / 2)) : 0;
      for (const tilt of tilts) for (let pan = 0; pan < 360; pan += aStep) {
        result.push({ ...defaults, ...profileOnly(profile), x, y, pan: (pan + phase) % 360, mount, height, tilt, ...(mount === 'ceiling' ? { ceilingDrop: drop } : {}) });
      }
    };
    if (mounts !== 'ceiling') {
      for (const [x, y] of wallAnchors(l.widthM, l.heightM, spacing, l.floorPolygon)) add(x, y, 'wall', wTilts);
      for (const [x, y] of aislePoints.wall) add(x, y, 'wall', wTilts);
    }
    if (mounts !== 'wall') {
      const nx = Math.max(1, Math.ceil(l.widthM / Math.max(1, spacing))), ny = Math.max(1, Math.ceil(l.heightM / Math.max(1, spacing)));
      for (let ix = 0; ix < nx; ix++) for (let iy = 0; iy < ny; iy++) {
        const x = l.widthM * (ix + 0.5) / nx, y = l.heightM * (iy + 0.5) / ny;
        if (!l.floorPolygon || pointInFloor([x, y], l.floorPolygon)) add(x, y, 'ceiling', cTilts);
      }
      for (const [x, y] of aislePoints.ceil) add(x, y, 'ceiling', cTilts);
    }
    return result;
  };
  const cap = Math.max(1, Math.min(opts.maxCandidates ?? 12_000, Math.floor((opts.maxCandidateCells ?? 1_500_000) / free.length)));
  let poses = configurations(step);
  // Keep spatial anchor density sufficient for target K on large stores by coarsening orientation angles/tilts before spacing widens too far.
  const area = Math.max(1, l.widthM * l.heightM);
  const minAnchors = opts.targetCount && opts.targetCount >= 4 ? Math.ceil(opts.targetCount * 1.35) : 0;
  const anchorMaxStep = minAnchors > 0 ? Math.max(step, Math.sqrt(area / minAnchors)) : step;
  const spatialMaxStep = Math.max(step, Math.min(4, Math.sqrt(area / 16)), anchorMaxStep);
  const gridMaxStep = opts.targetCount && opts.targetCount >= 4
    ? Math.max(spatialMaxStep, Math.sqrt(area / Math.max(8, opts.targetCount * 1.25)))
    : Math.max(l.widthM, l.heightM) * 2;
  if (poses.length > cap) {
    while (poses.length > cap && step < spatialMaxStep) {
      step = Math.min(spatialMaxStep, step * 2);
      poses = configurations(step);
    }
    let curAStep = angleStep, curTiltCap = 99;
    for (const [aStep, tiltCap] of [[Math.max(angleStep, 45), 2], [Math.max(angleStep, 60), 2], [Math.max(angleStep, 90), 1]] as const) {
      if (poses.length <= cap) break;
      curAStep = aStep; curTiltCap = tiltCap;
      poses = configurations(step, aStep, tiltCap);
    }
    while (poses.length > cap && step < gridMaxStep) {
      step = Math.min(gridMaxStep, step * 1.25);
      poses = configurations(step, curAStep, curTiltCap);
    }
  }
  // If still above budget, downsample spatially across anchors instead of dropping whole sides of the store.
  if (poses.length > cap) poses = Array.from({ length: cap }, (_, i) => poses[Math.floor(i * poses.length / cap)]);

  const fp = l.floorPolygon;
  const fpConvex = isConvexFloor(fp, free);
  const fpEdges = fp && !fpConvex ? fp.map((a, i) => {
    const b = fp[(i + 1) % fp.length];
    return {
      ax: a[0], ay: a[1], ex: b[0] - a[0], ey: b[1] - a[1],
      minx: Math.min(a[0], b[0]), maxx: Math.max(a[0], b[0]), miny: Math.min(a[1], b[1]), maxy: Math.max(a[1], b[1]),
    };
  }) : null;
  const compiledObs = compileObstacles(obstacles);
  const freeN = free.length;
  const fx = new Float64Array(freeN), fy = new Float64Array(freeN);
  for (let j = 0; j < freeN; j++) { fx[j] = free[j].cx; fy[j] = free[j].cy; }

  const out: Candidate[] = [];
  const faceH = l.targetHeight ?? FACE_Z, handH = Math.min(faceH, HAND_Z);
  const useDual = Boolean((opts.dualHeight ?? l.optimization?.dualHeight) && faceH > HAND_Z + 1e-6);
  const idxBuf = new Int32Array(freeN);

  for (const cam of poses) {
    const cx = cam.x, cy = cam.y, ch = cam.height;
    if (fp && fpConvex && !pointInFloor([cx, cy], fp)) continue;
    const rng = cam.range, rng2 = rng * rng;
    const dzF = faceH - ch, dzF2 = dzF * dzF;
    const dzH = handH - ch, dzH2 = dzH * dzH;
    const { tilt, vfov } = cameraProjection(cam);
    const panRad = rad(cam.pan), pitchRad = rad(tilt);
    const cosP = Math.cos(panRad), sinP = Math.sin(panRad), cosT = Math.cos(pitchRad), sinT = Math.sin(pitchRad);
    const tanH = Math.tan(rad(cam.fov / 2)), tanV = Math.tan(rad(vfov / 2));
    const ppmScale = cam.res / (2 * tanH);

    // Per-camera spatial obstacle culling
    const camObs: CompiledObs[] = [];
    for (let oi = 0; oi < compiledObs.length; oi++) {
      const o = compiledObs[oi];
      if (o.maxX >= cx - rng && o.minX <= cx + rng && o.maxY >= cy - rng && o.minY <= cy + rng) camObs.push(o);
    }

    const ppm = new Float32Array(freeN);
    const handPpm = useDual ? new Float32Array(freeN) : undefined;
    let activeCount = 0;

    for (let j = 0; j < freeN; j++) {
      const px = fx[j], py = fy[j];
      const dx = px - cx, dy = py - cy;
      const dXY2 = dx * dx + dy * dy;
      const distF2 = dXY2 + dzF2;
      const distH2 = useDual ? dXY2 + dzH2 : distF2;
      let okF = distF2 >= 0.0009 && distF2 <= rng2;
      let okH = useDual && distH2 >= 0.0009 && distH2 <= rng2;
      if (!okF && !okH) continue;

      const along = dx * cosP + dy * sinP;
      const right = -dx * sinP + dy * cosP;
      if (okF) {
        const depth = along * cosT - dzF * sinT;
        const up = along * sinT + dzF * cosT;
        okF = depth > 0 && Math.abs(right) <= depth * tanH + 1e-9 && Math.abs(up) <= depth * tanV + 1e-9;
      }
      if (okH) {
        const depthH = along * cosT - dzH * sinT;
        const upH = along * sinT + dzH * cosT;
        okH = depthH > 0 && Math.abs(right) <= depthH * tanH + 1e-9 && Math.abs(upH) <= depthH * tanV + 1e-9;
      }
      if (!okF && !okH) continue;

      if (fpEdges && !segmentInConcaveFloor(cx, cy, px, py, fp!, fpEdges)) continue;

      if (camObs.length > 0) {
        const sminX = cx < px ? cx : px, smaxX = cx > px ? cx : px;
        const sminY = cy < py ? cy : py, smaxY = cy > py ? cy : py;
        for (let oi = 0; oi < camObs.length; oi++) {
          const o = camObs[oi];
          if (smaxX < o.minX || sminX > o.maxX || smaxY < o.minY || sminY > o.maxY) continue;
          let t0 = 0, t1 = 1;
          if (o.hasPoly) {
            const iv = segmentRectInterval([cx, cy], [px, py], o.raw);
            if (!iv) continue;
            t0 = iv[0]; t1 = iv[1];
          } else {
            const odx0 = cx - o.cx, ody0 = cy - o.cy;
            const odx1 = px - o.cx, ody1 = py - o.cy;
            const x0 = odx0 * o.cosA - ody0 * o.sinA, y0 = odx0 * o.sinA + ody0 * o.cosA;
            const x1 = odx1 * o.cosA - ody1 * o.sinA, y1 = odx1 * o.sinA + ody1 * o.cosA;
            const ddx = x1 - x0, ddy = y1 - y0;
            if (Math.abs(ddx) < 1e-12) {
              if (x0 < -o.hw || x0 > o.hw) continue;
            } else {
              const near = (-o.hw - x0) / ddx, far = (o.hw - x0) / ddx;
              t0 = Math.max(t0, Math.min(near, far));
              t1 = Math.min(t1, Math.max(near, far));
              if (t0 > t1) continue;
            }
            if (Math.abs(ddy) < 1e-12) {
              if (y0 < -o.hh || y0 > o.hh) continue;
            } else {
              const near = (-o.hh - y0) / ddy, far = (o.hh - y0) / ddy;
              t0 = Math.max(t0, Math.min(near, far));
              t1 = Math.min(t1, Math.max(near, far));
              if (t0 > t1) continue;
            }
          }
          if (okF && Math.min(ch + dzF * t0, ch + dzF * t1) <= o.elev + 1e-9) okF = false;
          if (okH && Math.min(ch + dzH * t0, ch + dzH * t1) <= o.elev + 1e-9) okH = false;
          if (!okF && !okH) break;
        }
      }

      if (okF || okH) {
        const fpVal = okF ? ppmScale / Math.max(0.001, Math.sqrt(distF2)) : 0;
        const hpVal = okH ? ppmScale / Math.max(0.001, Math.sqrt(distH2)) : 0;
        ppm[j] = fpVal;
        if (handPpm) handPpm[j] = hpVal;
        if (fpVal > 0 || hpVal > 0) idxBuf[activeCount++] = j;
      }
    }
    if (activeCount > 0) {
      out.push({ cam, ppm, handPpm, activeIdx: idxBuf.slice(0, activeCount), poseId: poseKey(cam) });
    }
  }
  return out;
}

/** Greedy baseline; optimizeCameras adds bounded one-camera replacement search. */
export function greedyPlace(l: Layout, zones: Zone[], K = 3, weighted = true, opts?: CandOpts): Camera[] {
  return optimizeCameras(l, zones, K, weighted, { ...opts, algorithm: 'greedy' }).cameras;
}

/** Build deduplicated per-slot candidate pools once so single-K and Min-K sweeps avoid redundant raycasting. */
export function prepareCandidateGroups(l: Layout, free: Zone[], K: number, opts: CandOpts): { groups: Candidate[][]; candidateCount: number } {
  const rawProfiles = Array.from({ length: K }, (_, i) => profileOnly(opts.cameraProfiles?.[i] ?? opts.cameraProfile));
  const rawUnique = new Set(rawProfiles.map(p => JSON.stringify(p))).size || 1;
  // When K > 4 has many heterogeneous preset cameras (varying mostly in tilt/height), bucket by optical class so candidate pools stay well-populated.
  const bucketKey = (p: Profile | undefined): unknown => {
    if (!p || rawUnique <= 3) return p;
    return {
      fov: Math.round(p.fov / 30) * 30,
      res: p.res,
      range: Math.round(p.range / 5) * 5,
    };
  };
  const unique = new Set(rawProfiles.map(p => JSON.stringify(bucketKey(p)))).size || 1;
  const minPerPool = K >= 4 ? Math.min(2000, Math.max(240, K * 5)) : 1;
  const gridScale = K >= 4 && free.length <= 5000 && l.gridM < 0.5
    ? Math.min(2.2, Math.max(1, (0.5 / Math.max(0.25, l.gridM)) ** 1.15))
    : 1;
  const maxCandCellsBudget = (K >= 4 ? 2_400_000 : 1_500_000) * gridScale;
  const cache = new Map<string, Candidate[]>();
  const groups = rawProfiles.map(profile => {
    const key = JSON.stringify(bucketKey(profile));
    if (!cache.has(key)) {
      cache.set(key, buildCandidates(l, free, {
        ...opts,
        cameraProfile: profile,
        targetCount: K,
        maxCandidateCells: Math.max(free.length * minPerPool, Math.floor(maxCandCellsBudget / unique)),
        maxCandidates: Math.max(minPerPool, Math.floor(12_000 / unique))
      }));
    }
    return cache.get(key)!;
  });
  const candidateCount = [...cache.values()].reduce((n, c) => n + c.length, 0);
  return { groups, candidateCount };
}

export interface SolverParams {
  lambdaRed?: number;
  lambdaYel?: number;
  stage1Frac?: number;
  hardSepFactor?: number;
  crowdWeight?: number;
  crowdRadiusK?: number;
  distBonusW?: number;
}

export interface SolveTraceOptions {
  recordTrace?: boolean;
  onStep?: (step: OptTraceStep) => void;
  cameraOffset?: number;
  totalCameras?: number;
  prefixCameras?: Camera[];
  kpiTransform?: (local: { redOk: number; redN: number; yelOk: number; yelN: number; handOk: number; handN: number }) => { red: number; yellow: number; hand?: number };
  onCompleteCounts?: (counts: { redOk: number; redN: number; yelOk: number; yelN: number; handOk: number; handN: number }) => void;
}

/** Core Greedy + optional 3-pass 1-swap polish shared by fixed-K optimizeCameras and dedicated per-K search. */
export function solvePrepared(
  free: Zone[],
  weights: number[],
  groups: Candidate[][],
  K: number,
  algorithm: OptimizationAlgorithm,
  weighted: boolean,
  candidateCount: number,
  redTarget = 95,
  yellowTarget = 80,
  dualHeight = false,
  dualOverride?: Partial<DualHeightConfig>,
  solverParams?: SolverParams,
  traceOpts?: SolveTraceOptions
): { cameras: Camera[]; diagnostics: OptimizationDiagnostics; trace?: OptTraceStep[] } {
  const started = performance.now();
  const isKpi = algorithm === 'kpi_hybrid' && weighted;
  const useDual = Boolean(dualHeight && weighted && groups.some(g => g.some(c => c.handPpm)));
  const lambdaRed = solverParams?.lambdaRed ?? 2.0;
  const lambdaYel = solverParams?.lambdaYel ?? 1.0;
  const stage1Frac = solverParams?.stage1Frac ?? 0.67;
  const cfg: DualHeightConfig = dualOverride ? { ...DUAL_HEIGHT_SCORING, ...dualOverride } : DUAL_HEIGHT_SCORING;
  const { handMinPpm, handDetectPpm, minWeightForHandCheck, handTargetPct, lambdaHand } = cfg;
  const lambdaHeadOnly = cfg.lambdaHeadOnly ?? DUAL_HEIGHT_SCORING.lambdaHeadOnly ?? 0.35;
  const redMask = free.map(z => weighted && z.w >= RISK_RED_THRESHOLD);
  const yelMask = free.map(z => weighted && z.w >= RISK_YELLOW_THRESHOLD && z.w < RISK_RED_THRESHOLD);
  const handMask = free.map(z => weighted && z.w >= minWeightForHandCheck);
  const redN = redMask.filter(Boolean).length, yelN = yelMask.filter(Boolean).length;
  const handN = handMask.filter(Boolean).length;
  const totalW = weights.reduce((s, w) => s + w, 0);

  const selected: Array<{ candidate: Candidate; slot: number }> = [];
  const objective = (factors: Float32Array) => { let score = 0; for (let j = 0; j < factors.length; j++) score += weights[j] * factors[j]; return score; };
  const merge = (except = -1) => {
    const base = new Float32Array(free.length);
    const baseHand = useDual ? new Float32Array(free.length) : undefined;
    selected.forEach(({ candidate }, i) => {
      if (i === except) return;
      const active = candidate.activeIdx;
      if (active) {
        for (let k = 0; k < active.length; k++) {
          const j = active[k];
          if (candidate.ppm[j] > base[j]) base[j] = candidate.ppm[j];
          if (baseHand && candidate.handPpm && candidate.handPpm[j] > baseHand[j]) baseHand[j] = candidate.handPpm[j];
        }
      } else {
        for (let j = 0; j < base.length; j++) {
          if (candidate.ppm[j] > base[j]) base[j] = candidate.ppm[j];
          if (baseHand && candidate.handPpm && candidate.handPpm[j] > baseHand[j]) baseHand[j] = candidate.handPpm[j];
        }
      }
    });
    const baseFactors = new Float32Array(free.length);
    const baseTie = new Float32Array(free.length);
    for (let j = 0; j < base.length; j++) {
      baseFactors[j] = dualEffectiveFactor(weights[j], base[j], baseHand ? baseHand[j] : 0, useDual, cfg);
      baseTie[j] = base[j] < 250 ? base[j] : 250;
    }
    return { base, baseHand, baseFactors, baseTie };
  };
  const baseKpiStats = (state: ReturnType<typeof merge>) => {
    const { base, baseHand } = state;
    let redOk = 0, yelOk = 0, handOk = 0, headOnlyPri = 0;
    for (let j = 0; j < base.length; j++) {
      if (redMask[j] && base[j] >= DORI_MIN.identification) redOk++;
      if (yelMask[j] && base[j] >= DORI_MIN.recognition) yelOk++;
      if (useDual && handMask[j]) {
        if (baseHand![j] >= handMinPpm) handOk++;
        if (base[j] >= handDetectPpm && baseHand![j] < handDetectPpm) headOnlyPri++;
      }
    }
    const redPct = redN ? (100 * redOk) / redN : 100;
    const yelPct = yelN ? (100 * yelOk) / yelN : 100;
    const handPct = useDual && handN ? (100 * handOk) / handN : 100;
    const headOnlyPct = useDual && handN ? (100 * headOnlyPri) / handN : 0;
    const hinge = totalW * 0.01 * (
      lambdaRed * Math.max(0, redTarget - redPct) +
      lambdaYel * Math.max(0, yellowTarget - yelPct) +
      (useDual ? lambdaHand * Math.max(0, handTargetPct - handPct) + lambdaHeadOnly * headOnlyPct : 0)
    );
    return { redOk, yelOk, handOk, headOnlyPri, redPct, hinge };
  };
  // Lexicographic scoring: graded dual-height DORI (plus Stage-1 Red / soft hinge for kpi_hybrid) first, nominal PPM breaks ties.
  const addition = (state: ReturnType<typeof merge>, candidate: Candidate, stage1Red = false, stats?: ReturnType<typeof baseKpiStats>): [number, number] => {
    const { base, baseHand, baseFactors, baseTie } = state;
    const candHand = candidate.handPpm;
    const active = candidate.activeIdx;
    const nIter = active ? active.length : base.length;
    let deltaW = 0, tie = 0, addRed = 0, addYel = 0, addHand = 0, deltaHeadOnly = 0;
    for (let k = 0; k < nIter; k++) {
      const j = active ? active[k] : k;
      const fp = candidate.ppm[j];
      const hp = useDual && candHand ? candHand[j] : 0;
      if (fp <= base[j] && (!useDual || hp <= baseHand![j])) continue;
      const fNew = fp > base[j] ? fp : base[j];
      const hNew = useDual && hp > baseHand![j] ? hp : (baseHand ? baseHand[j] : 0);
      const factorNew = dualEffectiveFactor(weights[j], fNew, hNew, useDual, cfg);
      if (factorNew > baseFactors[j]) deltaW += weights[j] * (factorNew - baseFactors[j]);
      if (fNew > base[j]) {
        const tNew = fNew < 250 ? fNew : 250;
        tie += weights[j] * (tNew - baseTie[j]);
        if (isKpi) {
          if (redMask[j] && base[j] < DORI_MIN.identification && fNew >= DORI_MIN.identification) addRed++;
          if (yelMask[j] && base[j] < DORI_MIN.recognition && fNew >= DORI_MIN.recognition) addYel++;
        }
      }
      if (useDual && isKpi && handMask[j]) {
        if (baseHand![j] < handMinPpm && hNew >= handMinPpm) addHand++;
        if (lambdaHeadOnly > 0) {
          const wasHo = base[j] >= handDetectPpm && baseHand![j] < handDetectPpm ? 1 : 0;
          const isHo = fNew >= handDetectPpm && hNew < handDetectPpm ? 1 : 0;
          deltaHeadOnly += isHo - wasHo;
        }
      }
    }
    if (!isKpi || !stats) return [deltaW, tie];
    if (stage1Red) return [addRed * (totalW / Math.max(1, redN)) + 0.1 * deltaW, tie];
    const newRedPct = redN ? (100 * (stats.redOk + addRed)) / redN : 100;
    const newYelPct = yelN ? (100 * (stats.yelOk + addYel)) / yelN : 100;
    const newHandPct = useDual && handN ? (100 * (stats.handOk + addHand)) / handN : 100;
    const newHeadOnlyPct = useDual && handN ? (100 * Math.max(0, stats.headOnlyPri + deltaHeadOnly)) / handN : 0;
    const newHinge = totalW * 0.01 * (
      lambdaRed * Math.max(0, redTarget - newRedPct) +
      lambdaYel * Math.max(0, yellowTarget - newYelPct) +
      (useDual ? lambdaHand * Math.max(0, handTargetPct - newHandPct) + lambdaHeadOnly * newHeadOnlyPct : 0)
    );
    return [deltaW + (stats.hinge - newHinge), tie];
  };

  // Spatial dispersion parameters for higher camera counts (K >= 4) to prevent stacking/crowding.
  const useSpread = K >= 4 && free.length > 0;
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (let j = 0; j < free.length; j++) {
    const { cx, cy } = free[j];
    if (cx < minX) minX = cx; if (cx > maxX) maxX = cx;
    if (cy < minY) minY = cy; if (cy > maxY) maxY = cy;
  }
  const spanArea = free.length ? Math.max(1, (maxX - minX + 1) * (maxY - minY + 1)) : 1;
  const avgWeight = free.length ? totalW / free.length : 1;
  const crowdRadius = useSpread ? clamp((solverParams?.crowdRadiusK ?? 0.45) * Math.sqrt(spanArea / K), 1.1, 3.6) : 0;
  const hardSepCap = spanArea >= 300 ? 2.2 : 1.0;
  const hardSep = useSpread ? Math.min(hardSepCap, crowdRadius * (solverParams?.hardSepFactor ?? 0.58)) : 0;
  const crowdWeight = solverParams?.crowdWeight ?? 0.35;
  const distBonusW = solverParams?.distBonusW ?? 0.25;
  const nearestCamDist = (cam: Camera, exceptIndex = -1): number => {
    let bestD2 = Infinity;
    for (let i = 0; i < selected.length; i++) {
      if (i === exceptIndex) continue;
      const other = selected[i].candidate.cam;
      const dx = cam.x - other.x, dy = cam.y - other.y;
      const d2 = dx * dx + dy * dy;
      if (d2 < bestD2) bestD2 = d2;
    }
    return bestD2 === Infinity ? Infinity : Math.sqrt(bestD2);
  };
  const adjustForSpread = (rawScore: number, rawTie: number, cam: Camera, exceptIndex = -1): [number, number, boolean] => {
    if (!useSpread || selected.length <= (exceptIndex >= 0 ? 1 : 0)) return [rawScore, rawTie, false];
    const minD = nearestCamDist(cam, exceptIndex);
    const crowded = minD < hardSep;
    const prox = minD < crowdRadius ? (crowdRadius - minD) / crowdRadius : 0;
    const penalty = prox > 0 ? crowdWeight * avgWeight * prox * prox : 0;
    const adjScore = rawScore - penalty;
    const distBonus = Math.min(minD, crowdRadius * 2.5) * avgWeight * distBonusW;
    return [adjScore, rawTie + distBonus, crowded];
  };

  const recordTrace = Boolean(traceOpts?.recordTrace);
  const trace: OptTraceStep[] | undefined = recordTrace ? [] : undefined;
  const cameraOffset = traceOpts?.cameraOffset ?? 0;
  const totalCameras = traceOpts?.totalCameras ?? K;
  const liveCameras: Camera[] = recordTrace ? [...(traceOpts?.prefixCameras ?? [])] : [];
  const round1 = (a: number, n: number) => (n ? Math.round((a / n) * 1000) / 10 : 100);
  const buildCameraSnapshot = (candidate: Candidate, idx: number): Camera => {
    let top = 1, gain = -1;
    free.forEach((z, j) => {
      const s = weights[j] * dualEffectiveFactor(weights[j], candidate.ppm[j], candidate.handPpm ? candidate.handPpm[j] : 0, useDual, cfg);
      if (s > gain) { gain = s; top = z.w; }
    });
    return { ...candidate.cam, id: `CAM-${String(idx + 1).padStart(2, '0')}`, target: TARGET[riskBand(top)] };
  };
  const computeCounts = (nextState: ReturnType<typeof merge>) => {
    let rOk = 0, yOk = 0, hOk = 0;
    const { base, baseHand } = nextState;
    for (let j = 0; j < base.length; j++) {
      if (redMask[j] && base[j] >= DORI_MIN.identification) rOk++;
      if (yelMask[j] && base[j] >= DORI_MIN.recognition) yOk++;
      if (useDual && handMask[j] && baseHand![j] >= handMinPpm) hOk++;
    }
    return { redOk: rOk, redN, yelOk: yOk, yelN, handOk: hOk, handN };
  };
  const computeStepKpi = (nextState: ReturnType<typeof merge>) => {
    const counts = computeCounts(nextState);
    if (traceOpts?.kpiTransform) return traceOpts.kpiTransform(counts);
    return {
      red: round1(counts.redOk, counts.redN),
      yellow: round1(counts.yelOk, counts.yelN),
      hand: useDual ? round1(counts.handOk, counts.handN) : undefined,
    };
  };

  const maxRedSlots = Math.max(1, Math.ceil(stage1Frac * K));
  for (let slot = 0; slot < K; slot++) {
    const state = merge(), used = new Set(selected.map(s => s.candidate.poseId ?? poseKey(s.candidate.cam)));
    const stats = isKpi ? baseKpiStats(state) : undefined;
    const stage1Red = Boolean(isKpi && redN > 0 && slot < maxRedSlots && stats!.redPct < redTarget);
    let bestSpread: Candidate | undefined, bestScore = -Infinity, bestTie = -Infinity;
    let bestFallback: Candidate | undefined, fbScore = -Infinity, fbTie = -Infinity;
    for (const candidate of groups[slot]) {
      if (used.has(candidate.poseId ?? poseKey(candidate.cam))) continue;
      const [rawScore, rawTie] = addition(state, candidate, stage1Red, stats);
      const [score, tie, crowded] = adjustForSpread(rawScore, rawTie, candidate.cam);
      if (!crowded) {
        if (score > bestScore + 1e-9 || (Math.abs(score - bestScore) <= 1e-9 && tie > bestTie + 1e-9)) {
          bestSpread = candidate; bestScore = score; bestTie = tie;
        }
      } else if (score > fbScore + 1e-9 || (Math.abs(score - fbScore) <= 1e-9 && tie > fbTie + 1e-9)) {
        bestFallback = candidate; fbScore = score; fbTie = tie;
      }
    }
    const chosen = bestSpread ?? bestFallback;
    if (chosen) {
      selected.push({ candidate: chosen, slot });
      if (trace) {
        const globalIdx = cameraOffset + selected.length - 1;
        const camSnap = buildCameraSnapshot(chosen, globalIdx);
        liveCameras.push(camSnap);
        const kpi = computeStepKpi(merge());
        const reason = stage1Red ? 'Ưu tiên vùng trọng yếu' : (camSnap.target ?? 'Tối ưu độ phủ');
        const step: OptTraceStep = {
          kind: 'place',
          index: globalIdx + 1,
          total: totalCameras,
          camera: camSnap,
          cameras: liveCameras.slice(),
          reason,
          ...kpi,
        };
        trace.push(step);
        traceOpts?.onStep?.(step);
      }
    }
  }
  const greedyScore = objective(merge().baseFactors);
  let iterations = 0;
  const swapPasses = K > 48 ? 0 : K > 28 ? 1 : K > 20 ? 2 : 3;
  if (algorithm === 'hybrid' || algorithm === 'kpi_hybrid') for (let pass = 0; pass < swapPasses; pass++) {
    let improved = false;
    for (let index = 0; index < selected.length; index++) {
      const state = merge(index), used = new Set(selected.filter((_, i) => i !== index).map(s => s.candidate.poseId ?? poseKey(s.candidate.cam)));
      const stats = isKpi ? baseKpiStats(state) : undefined;
      const old = selected[index];
      const [oldRawGain, oldRawTie] = addition(state, old.candidate, false, stats);
      const [oldGain, oldTie, oldCrowded] = adjustForSpread(oldRawGain, oldRawTie, old.candidate.cam, index);
      let best = old.candidate, bestGain = oldGain, bestTie = oldTie, bestCrowded = oldCrowded;
      for (const candidate of groups[old.slot]) {
        if (used.has(candidate.poseId ?? poseKey(candidate.cam))) continue;
        const [rawGain, rawTie] = addition(state, candidate, false, stats);
        const [gain, tie, crowded] = adjustForSpread(rawGain, rawTie, candidate.cam, index);
        if (bestCrowded && !crowded && rawGain >= oldRawGain - 0.15 * avgWeight) {
          best = candidate; bestGain = gain; bestTie = tie; bestCrowded = false;
          continue;
        }
        if (!crowded || bestCrowded) {
          if (gain > bestGain + 1e-9 || (Math.abs(gain - bestGain) <= 1e-9 && tie > bestTie + 1e-9)) {
            best = candidate; bestGain = gain; bestTie = tie; bestCrowded = crowded;
          }
        }
      }
      if (best !== old.candidate && (bestGain > oldGain + 1e-9 || (oldCrowded && !bestCrowded))) {
        selected[index] = { ...old, candidate: best }; improved = true; iterations++;
        if (trace) {
          const globalIdx = cameraOffset + index;
          const fromCam = liveCameras[globalIdx];
          const toCam = buildCameraSnapshot(best, globalIdx);
          liveCameras[globalIdx] = toCam;
          const kpi = computeStepKpi(merge());
          const moved = Math.hypot(toCam.x - fromCam.x, toCam.y - fromCam.y) > 0.05 || (toCam.mount ?? 'wall') !== (fromCam.mount ?? 'wall');
          const panDiff = Math.abs(((toCam.pan - fromCam.pan + 540) % 360) - 180);
          const rotated = panDiff > 1 || Math.abs((toCam.tilt ?? 20) - (fromCam.tilt ?? 20)) > 1;
          const step: OptTraceStep = {
            kind: 'move',
            pass: pass + 1,
            index: globalIdx,
            from: fromCam,
            to: toCam,
            cameras: liveCameras.slice(),
            moved,
            rotated,
            ...kpi,
          };
          trace.push(step);
          traceOpts?.onStep?.(step);
        }
      }
    }
    if (!improved) break;
  }
  if (traceOpts?.onCompleteCounts) traceOpts.onCompleteCounts(computeCounts(merge()));
  const cameras = selected.map(({ candidate }, i) => buildCameraSnapshot(candidate, i));
  return { cameras, diagnostics: { algorithm, greedyScore, finalScore: objective(merge().baseFactors), iterations, candidateCount, ms: performance.now() - started }, ...(trace ? { trace } : {}) };
}

/** Aggregate dense fine-grid cells (e.g. 0.25 m) into coarser proxy blocks so candidate pools stay rich and fast. */
export function coarsenFreeZones(free: Zone[], gridM: number, targetMaxCells = 1200): Zone[] {
  if (gridM >= 0.5 || free.length <= targetMaxCells) return free;
  const stride = Math.max(2, Math.ceil(Math.sqrt(free.length / 900)));
  const buckets = new Map<string, { sumX: number; sumY: number; count: number; maxW: number; r: number; c: number }>();
  for (const z of free) {
    const br = Math.floor(z.r / stride);
    const bc = Math.floor(z.c / stride);
    const key = `${br}_${bc}`;
    const cur = buckets.get(key);
    if (cur) {
      cur.sumX += z.cx;
      cur.sumY += z.cy;
      cur.count += 1;
      if (z.w > cur.maxW) cur.maxW = z.w;
    } else {
      buckets.set(key, { sumX: z.cx, sumY: z.cy, count: 1, maxW: z.w, r: br, c: bc });
    }
  }
  return Array.from(buckets.values(), (b) => ({
    r: b.r,
    c: b.c,
    cx: b.sumX / b.count,
    cy: b.sumY / b.count,
    w: b.maxW,
    solid: false,
  }));
}

function splitAndSolve(
  l: Layout,
  free: Zone[],
  K: number,
  weighted: boolean,
  algorithm: OptimizationAlgorithm,
  opts: CandOpts,
  dualHeight: boolean,
  dualConfig: Partial<DualHeightConfig>,
  solverParams: SolverParams,
): { cameras: Camera[]; diagnostics: OptimizationDiagnostics; trace?: OptTraceStep[] } {
  const started = performance.now();
  const recordTrace = Boolean(opts.recordTrace);
  const trace: OptTraceStep[] | undefined = recordTrace ? [] : undefined;
  const emitScan = (label: string, candidateCount?: number) => {
    if (!recordTrace) return;
    const step: OptTraceStep = { kind: 'scan', label, candidateCount, k: K };
    trace!.push(step);
    opts.onStep?.(step);
  };
  emitScan('Đang phân khu mặt bằng lớn & quét vị trí khả dụng…');

  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const z of free) {
    if (z.cx < minX) minX = z.cx;
    if (z.cx > maxX) maxX = z.cx;
    if (z.cy < minY) minY = z.cy;
    if (z.cy > maxY) maxY = z.cy;
  }
  const sx = l.widthM >= l.heightM && K >= 48 ? 3 : 2;
  const sy = 2;
  const dx = Math.max(1e-6, maxX - minX);
  const dy = Math.max(1e-6, maxY - minY);
  const sectors: { cells: Zone[]; weightSum: number; minX: number; maxX: number; minY: number; maxY: number }[] = [];
  for (let iy = 0; iy < sy; iy++) for (let ix = 0; ix < sx; ix++) {
    sectors.push({
      cells: [],
      weightSum: 0,
      minX: minX + (ix / sx) * dx + (ix > 0 ? 0.55 : 0),
      maxX: minX + ((ix + 1) / sx) * dx - (ix < sx - 1 ? 0.55 : 0),
      minY: minY + (iy / sy) * dy + (iy > 0 ? 0.55 : 0),
      maxY: minY + ((iy + 1) / sy) * dy - (iy < sy - 1 ? 0.55 : 0),
    });
  }
  for (const z of free) {
    const ix = Math.min(sx - 1, Math.max(0, Math.floor(((z.cx - minX) / dx) * sx)));
    const iy = Math.min(sy - 1, Math.max(0, Math.floor(((z.cy - minY) / dy) * sy)));
    const s = sectors[iy * sx + ix];
    s.cells.push(z);
    s.weightSum += weighted ? z.w : 1;
  }
  const active = sectors.filter((s) => s.cells.length > 0);
  const totalW = active.reduce((acc, s) => acc + s.weightSum, 0) || 1;
  const kReserve = K >= 16 && active.length > 1 ? Math.min(Math.max(2, Math.round(K * 0.15)), K - active.length) : 0;
  const kMain = K - kReserve;
  const counts = active.map(() => 0);
  if (kMain >= active.length) {
    for (let i = 0; i < active.length; i++) counts[i] = 1;
  }
  const remBudget = Math.max(0, kMain - counts.reduce((a, b) => a + b, 0));
  const quotas = active.map((s) => (s.weightSum / totalW) * remBudget);
  const floors = quotas.map((q) => Math.floor(q));
  for (let i = 0; i < active.length; i++) counts[i] += floors[i];
  let left = remBudget - floors.reduce((a, b) => a + b, 0);
  const order = quotas.map((q, i) => ({ i, rem: q - floors[i] })).sort((a, b) => b.rem - a.rem);
  for (let t = 0; t < left; t++) counts[order[t % order.length].i] += 1;

  const minHandW = dualConfig.minWeightForHandCheck ?? DUAL_HEIGHT_SCORING.minWeightForHandCheck;
  const globalRedN = recordTrace && weighted ? free.filter(z => z.w >= RISK_RED_THRESHOLD).length : 0;
  const globalYelN = recordTrace && weighted ? free.filter(z => z.w >= RISK_YELLOW_THRESHOLD && z.w < RISK_RED_THRESHOLD).length : 0;
  const globalHandN = recordTrace && dualHeight && weighted ? free.filter(z => z.w >= minHandW).length : 0;
  const round1 = (a: number, n: number) => (n ? Math.round((a / n) * 1000) / 10 : 100);
  let doneRedOk = 0, doneYelOk = 0, doneHandOk = 0;

  const allCams: Camera[] = [];
  let totalCand = 0, totalGreedy = 0, totalFinal = 0, totalIters = 0, profileOffset = 0;
  const halo = 0;
  for (let i = 0; i < active.length; i++) {
    const ks = counts[i];
    if (ks <= 0) continue;
    const sec = active[i];
    const secFree = coarsenFreeZones(sec.cells, l.gridM, 1200);
    const secWeights = secFree.map((z) => (weighted ? z.w : 1));
    const secProfiles = opts.cameraProfiles
      ? Array.from({ length: ks }, (_, j) => opts.cameraProfiles![(profileOffset + j) % opts.cameraProfiles!.length])
      : undefined;
    profileOffset += ks;
    const { groups, candidateCount } = prepareCandidateGroups(l, secFree, ks, {
      ...opts,
      cameraProfiles: secProfiles,
      dualHeight,
      dualConfig,
      bounds: { minX: sec.minX - halo, maxX: sec.maxX + halo, minY: sec.minY - halo, maxY: sec.maxY + halo },
    });
    const secRedN = recordTrace && weighted ? sec.cells.filter(z => z.w >= RISK_RED_THRESHOLD).length : 0;
    const secYelN = recordTrace && weighted ? sec.cells.filter(z => z.w >= RISK_YELLOW_THRESHOLD && z.w < RISK_RED_THRESHOLD).length : 0;
    const secHandN = recordTrace && dualHeight && weighted ? sec.cells.filter(z => z.w >= minHandW).length : 0;
    let sectorFinalCounts = { redOk: 0, redN: 0, yelOk: 0, yelN: 0, handOk: 0, handN: 0 };
    const res = solvePrepared(
      secFree,
      secWeights,
      groups,
      ks,
      algorithm,
      weighted,
      candidateCount,
      opts.redTarget ?? 95,
      opts.yellowTarget ?? 80,
      dualHeight,
      dualConfig,
      solverParams,
      recordTrace ? {
        recordTrace: true,
        onStep: opts.onStep,
        cameraOffset: allCams.length,
        totalCameras: K,
        prefixCameras: allCams.slice(),
        kpiTransform: (local) => ({
          red: round1(doneRedOk + (local.redN ? (local.redOk / local.redN) * secRedN : 0), globalRedN),
          yellow: round1(doneYelOk + (local.yelN ? (local.yelOk / local.yelN) * secYelN : 0), globalYelN),
          hand: dualHeight ? round1(doneHandOk + (local.handN ? (local.handOk / local.handN) * secHandN : 0), globalHandN) : undefined,
        }),
        onCompleteCounts: (countsOut) => { sectorFinalCounts = countsOut; },
      } : undefined,
    );
    if (recordTrace) {
      doneRedOk += sectorFinalCounts.redN ? (sectorFinalCounts.redOk / sectorFinalCounts.redN) * secRedN : 0;
      doneYelOk += sectorFinalCounts.yelN ? (sectorFinalCounts.yelOk / sectorFinalCounts.yelN) * secYelN : 0;
      doneHandOk += sectorFinalCounts.handN ? (sectorFinalCounts.handOk / sectorFinalCounts.handN) * secHandN : 0;
      if (res.trace) trace!.push(...res.trace);
    }
    totalCand += candidateCount;
    totalGreedy += res.diagnostics.greedyScore;
    totalFinal += res.diagnostics.finalScore;
    totalIters += res.diagnostics.iterations;
    const baseOffset = allCams.length;
    allCams.push(...res.cameras.map((cam, idx) => ({ ...cam, id: `CAM-${String(baseOffset + idx + 1).padStart(2, '0')}` })));
  }
  if (kReserve > 0) {
    // Global residual pass: reserve the last ~15% of cameras to mop up the biggest uncovered Red/Yellow/Hand spots.
    const evalLayout = { ...l, cameras: allCams };
    const { cells: mainCells, score: preResScore } = evaluate(evalLayout, free, dualConfig);
    const deficitZones: Zone[] = [];
    for (const c of mainCells) {
      if (c.solid) continue;
      const redMiss = c.w >= 4 && c.ppm < 250;
      const yelMiss = c.w >= 2 && c.ppm < 125;
      const handMiss = dualHeight && c.w >= 2 && (c.handPpm ?? 0) < 62.5;
      if (redMiss || yelMiss || handMiss) {
        const boost = redMiss ? 2.5 : handMiss ? 1.8 : 1.3;
        deficitZones.push({ r: c.r, c: c.c, cx: c.cx, cy: c.cy, w: (weighted ? c.w : 1) * boost, solid: false });
      }
    }
    const resFree = coarsenFreeZones(deficitZones.length >= 8 ? deficitZones : free, l.gridM, 900);
    const resWeights = resFree.map((z) => (weighted ? z.w : 1));
    const resProfiles = opts.cameraProfiles
      ? Array.from({ length: kReserve }, (_, j) => opts.cameraProfiles![(profileOffset + j) % opts.cameraProfiles!.length])
      : undefined;
    const { groups: rawResGroups, candidateCount: resCandCount } = prepareCandidateGroups(l, resFree, kReserve, {
      ...opts,
      cameraProfiles: resProfiles,
      dualHeight,
      dualConfig,
    });
    const resGroups = rawResGroups.map((pool) => {
      const spaced = pool.filter((cand) => allCams.every((c) => Math.hypot(cand.cam.x - c.x, cand.cam.y - c.y) >= 1.25));
      return spaced.length >= kReserve ? spaced : pool;
    });
    const preRedOk = (preResScore.red / 100) * globalRedN;
    const preYelOk = (preResScore.yellow / 100) * globalYelN;
    const preHandOk = ((preResScore.handCoverage ?? 100) / 100) * globalHandN;
    const missRedN = Math.max(0, globalRedN - preRedOk);
    const missYelN = Math.max(0, globalYelN - preYelOk);
    const missHandN = Math.max(0, globalHandN - preHandOk);
    const resOut = solvePrepared(
      resFree,
      resWeights,
      resGroups,
      kReserve,
      algorithm,
      weighted,
      resCandCount,
      opts.redTarget ?? 95,
      opts.yellowTarget ?? 80,
      dualHeight,
      dualConfig,
      solverParams,
      recordTrace ? {
        recordTrace: true,
        onStep: opts.onStep,
        cameraOffset: allCams.length,
        totalCameras: K,
        prefixCameras: allCams.slice(),
        kpiTransform: (local) => ({
          red: Math.min(100, round1(preRedOk + (local.redN ? (local.redOk / local.redN) * missRedN : 0), globalRedN)),
          yellow: Math.min(100, round1(preYelOk + (local.yelN ? (local.yelOk / local.yelN) * missYelN : 0), globalYelN)),
          hand: dualHeight ? Math.min(100, round1(preHandOk + (local.handN ? (local.handOk / local.handN) * missHandN : 0), globalHandN)) : undefined,
        }),
      } : undefined,
    );
    if (recordTrace && resOut.trace) trace!.push(...resOut.trace);
    totalCand += resCandCount;
    totalGreedy += resOut.diagnostics.greedyScore;
    totalFinal += resOut.diagnostics.finalScore;
    totalIters += resOut.diagnostics.iterations;
    const baseOffset = allCams.length;
    allCams.push(...resOut.cameras.map((cam, idx) => ({ ...cam, id: `CAM-${String(baseOffset + idx + 1).padStart(2, '0')}` })));
  }
  const cameras = allCams.map((cam, idx) => ({ ...cam, id: `CAM-${String(idx + 1).padStart(2, '0')}` }));
  if (trace && trace.length > 0) {
    const finalScore = evaluate({ ...l, cameras }, free, dualConfig).score;
    const last = trace[trace.length - 1];
    if (last.kind === 'place' || last.kind === 'move') {
      last.red = finalScore.red;
      last.yellow = finalScore.yellow;
      last.hand = finalScore.handCoverage;
    }
  }
  return {
    cameras,
    diagnostics: {
      algorithm,
      greedyScore: totalGreedy,
      finalScore: totalFinal,
      iterations: totalIters,
      candidateCount: totalCand,
      ms: performance.now() - started,
    },
    ...(trace ? { trace } : {}),
  };
}

export function optimizeCameras(l: Layout, zones: Zone[], K = 3, weighted = true, opts: CandOpts = {}): { cameras: Camera[]; diagnostics: OptimizationDiagnostics; trace?: OptTraceStep[] } {
  if (!Number.isInteger(K) || K < 0) throw new Error('Ngân sách camera phải là số nguyên không âm.');
  const started = performance.now(), algorithm = opts.algorithm ?? l.optimization?.algorithm ?? 'kpi_hybrid';
  const dualHeight = opts.dualHeight ?? l.optimization?.dualHeight ?? false;
  const handTargetPct = opts.handTarget ?? opts.dualConfig?.handTargetPct ?? l.optimization?.handTarget ?? DUAL_HEIGHT_SCORING.handTargetPct;
  const dualConfig = { ...(opts.dualConfig ?? {}), handTargetPct };
  const solverParams: SolverParams = {
    lambdaRed: opts.lambdaRed,
    lambdaYel: opts.lambdaYel,
    stage1Frac: opts.stage1Frac,
    hardSepFactor: opts.hardSepFactor,
    crowdWeight: opts.crowdWeight,
    crowdRadiusK: opts.crowdRadiusK,
    distBonusW: opts.distBonusW,
  };
  const rawFree = zones.filter(z => !z.solid);
  if (K >= 16 && (rawFree.length > 2500 || l.widthM * l.heightM >= 600)) {
    return splitAndSolve(l, rawFree, K, weighted, algorithm, opts, dualHeight, dualConfig, solverParams);
  }
  const free = coarsenFreeZones(rawFree, l.gridM, 1200);
  const weights = free.map(z => weighted ? z.w : 1);
  const recordTrace = Boolean(opts.recordTrace);
  const scanSteps: OptTraceStep[] = [];
  if (recordTrace) {
    const s1: OptTraceStep = { kind: 'scan', label: 'Đang phân tích mặt bằng & góc nhìn khả dụng…', k: K };
    scanSteps.push(s1);
    opts.onStep?.(s1);
  }
  const { groups, candidateCount } = prepareCandidateGroups(l, free, K, { ...opts, dualHeight, dualConfig });
  if (recordTrace) {
    const s2: OptTraceStep = { kind: 'scan', label: `Đã quét ${candidateCount} góc nhìn khả dụng`, candidateCount, k: K };
    scanSteps.push(s2);
    opts.onStep?.(s2);
  }
  const result = solvePrepared(
    free, weights, groups, K, algorithm, weighted, candidateCount,
    opts.redTarget ?? 95, opts.yellowTarget ?? 80, dualHeight, dualConfig, solverParams,
    recordTrace ? { recordTrace: true, onStep: opts.onStep } : undefined,
  );
  if (recordTrace && result.trace?.length) {
    const last = result.trace[result.trace.length - 1];
    if (last.kind === 'place' || last.kind === 'move') {
      const exactScore = evaluate({ ...l, cameras: result.cameras }, zones, dualConfig).score;
      last.red = exactScore.red;
      last.yellow = exactScore.yellow;
      last.hand = exactScore.handCoverage;
    }
  }
  return {
    ...result,
    diagnostics: { ...result.diagnostics, ms: performance.now() - started },
    ...(recordTrace ? { trace: [...scanSteps, ...(result.trace ?? [])] } : {}),
  };
}

export interface MinimumCameraSolution {
  cameras: Camera[];
  metTargets: boolean;
  red: number;
  yellow: number;
  hand?: number;
  diagnostics?: OptimizationDiagnostics;
  trace?: OptTraceStep[];
}

/** Dedicated per-K KPI search reusing one shared candidate raycast pass across count = 1..M. */
export function minimumCamerasForTargets(l: Layout, zones: Zone[], cameraProfiles: Camera[], redTarget = 95, yellowTarget = 80, opts: CandOpts = {}): MinimumCameraSolution {
  const started = performance.now();
  const free = coarsenFreeZones(zones.filter(z => !z.solid), l.gridM, 1200), weights = free.map(z => z.w);
  const maxK = cameraProfiles.length;
  const minAlg: OptimizationAlgorithm = opts.algorithm ?? (l.optimization?.algorithm === 'greedy' ? 'greedy' : 'kpi_hybrid');
  const dualHeight = opts.dualHeight ?? l.optimization?.dualHeight ?? false;
  const handTarget = opts.handTarget ?? opts.dualConfig?.handTargetPct ?? l.optimization?.handTarget ?? DUAL_HEIGHT_SCORING.handTargetPct;
  const dualConfig = { ...(opts.dualConfig ?? {}), handTargetPct: handTarget };
  const solverParams: SolverParams = {
    lambdaRed: opts.lambdaRed,
    lambdaYel: opts.lambdaYel,
    stage1Frac: opts.stage1Frac,
    hardSepFactor: opts.hardSepFactor,
    crowdWeight: opts.crowdWeight,
    crowdRadiusK: opts.crowdRadiusK,
    distBonusW: opts.distBonusW,
  };
  const recordTrace = Boolean(opts.recordTrace);
  const prefixTrace: OptTraceStep[] = [];
  opts.onProgress?.({ pct: 12, label: 'Đang phân tích lưới & góc nhìn ứng viên…' });
  if (recordTrace) {
    const s1: OptTraceStep = { kind: 'scan', label: 'Đang phân tích lưới & góc nhìn ứng viên…' };
    prefixTrace.push(s1);
    opts.onStep?.(s1);
  }
  const { groups, candidateCount } = prepareCandidateGroups(l, free, maxK, { ...opts, cameraProfiles, dualHeight, dualConfig });
  if (recordTrace) {
    const s2: OptTraceStep = { kind: 'scan', label: `Đã quét ${candidateCount} góc nhìn · Bắt đầu dò số camera tối thiểu`, candidateCount };
    prefixTrace.push(s2);
    opts.onStep?.(s2);
  }

  let fallbackResult = solvePrepared(free, weights, groups, 0, minAlg, true, candidateCount, redTarget, yellowTarget, dualHeight, dualConfig, solverParams);
  let fallbackScore = evaluate({ ...l, cameras: fallbackResult.cameras }, zones, dualConfig).score;

  const startK = Math.max(1, Math.min(maxK, opts.startK ?? 1));
  let probeIdx = 0;
  const estProbes = maxK - startK <= 10 ? Math.max(1, maxK - startK + 1) : 16;
  const evalZones = free.length < zones.length ? free : zones;
  const testK = (count: number, fullEval = false) => {
    probeIdx++;
    const pct = Math.min(94, 22 + Math.round((probeIdx / estProbes) * 70));
    opts.onProgress?.({ pct, label: `Đang thử tối ưu ${count} camera…` });
    const stepResult = solvePrepared(free, weights, groups.slice(0, count), count, minAlg, true, candidateCount, redTarget, yellowTarget, dualHeight, dualConfig, solverParams);
    const score = evaluate({ ...l, cameras: stepResult.cameras }, fullEval ? zones : evalZones, dualConfig).score;
    const handOk = !dualHeight || score.handCoverage === undefined || (score.handPriorityCells ?? 1) === 0 || score.handCoverage >= handTarget;
    const met = score.red >= redTarget && score.yellow >= yellowTarget && handOk;
    if (recordTrace) {
      const probeStep: OptTraceStep = {
        kind: 'probe_k',
        k: count,
        maxK,
        met,
        red: score.red,
        yellow: score.yellow,
        hand: score.handCoverage,
      };
      prefixTrace.push(probeStep);
      opts.onStep?.(probeStep);
    }
    return { stepResult, score, met };
  };

  const buildWinningTrace = (winCameras: Camera[], finalScore: { red: number; yellow: number; handCoverage?: number }): OptTraceStep[] | undefined => {
    if (!recordTrace) return undefined;
    const winK = winCameras.length;
    if (winK <= 0) return prefixTrace;
    const traced = solvePrepared(
      free, weights, groups.slice(0, winK), winK, minAlg, true, candidateCount,
      redTarget, yellowTarget, dualHeight, dualConfig, solverParams,
      { recordTrace: true },
    );
    const steps = traced.trace ?? [];
    if (steps.length > 0) {
      const last = steps[steps.length - 1];
      if (last.kind === 'place' || last.kind === 'move') {
        last.red = finalScore.red;
        last.yellow = finalScore.yellow;
        last.hand = finalScore.handCoverage;
      }
    }
    return [...prefixTrace, ...steps];
  };

  if (maxK - startK <= 10) {
    for (let count = startK; count <= maxK; count++) {
      const { stepResult, score, met } = testK(count, true);
      fallbackResult = stepResult;
      fallbackScore = score;
      if (met) {
        return {
          cameras: stepResult.cameras,
          metTargets: true,
          red: score.red,
          yellow: score.yellow,
          hand: score.handCoverage,
          diagnostics: { ...stepResult.diagnostics, ms: performance.now() - started },
          ...(recordTrace ? { trace: buildWinningTrace(stepResult.cameras, score) } : {}),
        };
      }
    }
  } else {
    // Bottom-up coarse-to-fine search: probes coarsened free cells (5-8x faster), then verifies winner on full zones.
    const step = Math.max(2, Math.ceil((maxK - startK) / 10));
    let prevFailed = startK - 1;
    let firstHit: ReturnType<typeof testK> | null = null;
    let hitK = maxK;
    for (let count = startK; ; count = Math.min(maxK, count + step)) {
      const probe = testK(count, false);
      if (probe.score.weighted > fallbackScore.weighted) {
        fallbackResult = probe.stepResult;
        fallbackScore = probe.score;
      }
      if (probe.met) {
        firstHit = probe;
        hitK = count;
        break;
      }
      prevFailed = count;
      if (count === maxK) break;
    }
    if (firstHit) {
      let best = firstHit;
      let bestK = hitK;
      for (let count = prevFailed + 1; count < hitK; count++) {
        const probe = testK(count, false);
        if (probe.met) {
          best = probe;
          bestK = count;
          break;
        }
      }
      let finalScore = evaluate({ ...l, cameras: best.stepResult.cameras }, zones, dualConfig).score;
      let finalHandOk = !dualHeight || finalScore.handCoverage === undefined || (finalScore.handPriorityCells ?? 1) === 0 || finalScore.handCoverage >= handTarget;
      let finalMet = finalScore.red >= redTarget && finalScore.yellow >= yellowTarget && finalHandOk;
      if (!finalMet && bestK < maxK) {
        const minRedFloor = Math.min(redTarget, 94);
        const topUpLimit = Math.min(maxK, bestK + 8);
        for (let count = bestK + 1; count <= topUpLimit; count += count < bestK + 5 ? 1 : 2) {
          const v = testK(count, true);
          const better = v.met || (!finalMet && (v.score.red > finalScore.red + 0.05 || (v.score.red >= minRedFloor && finalScore.red < minRedFloor)));
          if (better) {
            best = v;
            finalScore = v.score;
            finalMet = v.met;
          }
          if (finalMet) break;
        }
        if (!finalMet && finalScore.red < minRedFloor && topUpLimit < maxK) {
          const v = testK(maxK, true);
          if (v.met || v.score.red > finalScore.red + 0.05) {
            best = v;
            finalScore = v.score;
            finalMet = v.met;
          }
        }
      }
      return {
        cameras: best.stepResult.cameras,
        metTargets: finalMet,
        red: finalScore.red,
        yellow: finalScore.yellow,
        hand: finalScore.handCoverage,
        diagnostics: { ...best.stepResult.diagnostics, ms: performance.now() - started },
        ...(recordTrace ? { trace: buildWinningTrace(best.stepResult.cameras, finalScore) } : {}),
      };
    }
    fallbackScore = evaluate({ ...l, cameras: fallbackResult.cameras }, zones, dualConfig).score;
  }
  return {
    cameras: fallbackResult.cameras,
    metTargets: false,
    red: fallbackScore.red,
    yellow: fallbackScore.yellow,
    hand: fallbackScore.handCoverage,
    diagnostics: { ...fallbackResult.diagnostics, ms: performance.now() - started },
    ...(recordTrace ? { trace: buildWinningTrace(fallbackResult.cameras, fallbackScore) } : {}),
  };
}

/**
 * Vét cạn (nghiệm tối ưu chính xác TRONG tập ứng viên cho trước) cho K ≤ 3.
 * Hàm mục tiêu: Σ W·F(max PPM) trên ô sàn trống — đúng như evaluate().weighted.
 */
export function bruteForce(l: Layout, zones: Zone[], K: 1 | 2 | 3, opts?: CandOpts): { cameras: Camera[]; objective: number; evaluated: number } {
  const free = zones.filter((z) => !z.solid), w = Float32Array.from(free.map((z) => z.w));
  const cands = buildCandidates(l, free, opts), n = cands.length, m = free.length;
  const fa = cands.map((c) => Float32Array.from(c.ppm, (p) => F(p)));
  const sum = (a: Float32Array) => { let s = 0; for (let j = 0; j < m; j++) s += w[j] * a[j]; return s; };
  const baseScores = Float64Array.from(fa, sum);
  const nzList = fa.map((a, idx) => {
    const active = cands[idx].activeIdx;
    if (active) {
      const nz: number[] = [];
      for (let k = 0; k < active.length; k++) if (a[active[k]] > 0) nz.push(active[k]);
      return Int32Array.from(nz);
    }
    const nz: number[] = [];
    for (let t = 0; t < m; t++) if (a[t] > 0) nz.push(t);
    return Int32Array.from(nz);
  });
  let best = -1, bi: number[] = [], evaluated = 0;
  const tmp2 = new Float32Array(m);
  for (let i = 0; i < n; i++) {
    if (K === 1) { evaluated++; const s = baseScores[i]; if (s > best) { best = s; bi = [i]; } continue; }
    const fi = fa[i], si = baseScores[i];
    for (let j = i + 1; j < n; j++) {
      if (K === 2) {
        evaluated++;
        if (si + baseScores[j] <= best) continue;
        const fj = fa[j], nzj = nzList[j];
        let s = si;
        for (let q = 0; q < nzj.length; q++) {
          const t = nzj[q];
          if (fj[t] > fi[t]) s += w[t] * (fj[t] - fi[t]);
        }
        if (s > best) { best = s; bi = [i, j]; }
        continue;
      }
      for (let t = 0; t < m; t++) tmp2[t] = fi[t] > fa[j][t] ? fi[t] : fa[j][t];
      for (let k = j + 1; k < n; k++) {
        evaluated++; const f = fa[k]; let s = 0;
        for (let t = 0; t < m; t++) s += w[t] * (tmp2[t] > f[t] ? tmp2[t] : f[t]);
        if (s > best) { best = s; bi = [i, j, k]; }
      }
    }
  }
  return { cameras: bi.map((c, q) => ({ ...cands[c].cam, id: `CAM-0${q + 1}` })), objective: best, evaluated };
}
