import type { Layout } from '../../types';
import { obsPoly } from '../../core/geometry';
import { wallSegments } from './sceneGeometry';

export type LodLevel = 0 | 1 | 2 | 3;
export type QualityTier = 'low' | 'medium' | 'high';

export interface QualityProfile {
  label: string;
  maxDpr: number;
  movingDpr: number;
  shadows: boolean;
  postEffects: boolean;
  showProducts: boolean;
  maxAisleLights: number;
  lodScale: number;
  defaultOrbitDist: number;
  defaultWalkDist: number;
}

export const QUALITY_PROFILES: Record<QualityTier, QualityProfile> = {
  low: {
    label: 'Thấp',
    maxDpr: 0.85,
    movingDpr: 0.7,
    shadows: false,
    postEffects: false,
    showProducts: false,
    maxAisleLights: 0,
    lodScale: 0.5,
    defaultOrbitDist: 46,
    defaultWalkDist: 16,
  },
  medium: {
    label: 'Vừa',
    maxDpr: 1.25,
    movingDpr: 0.85,
    shadows: false,
    postEffects: false,
    showProducts: true,
    maxAisleLights: 1,
    lodScale: 0.78,
    defaultOrbitDist: 90,
    defaultWalkDist: 26,
  },
  high: {
    label: 'Cao',
    maxDpr: 1.75,
    movingDpr: 1.0,
    shadows: true,
    postEffects: true,
    showProducts: true,
    maxAisleLights: 2,
    lodScale: 1.0,
    defaultOrbitDist: 140,
    defaultWalkDist: 36,
  },
};

export interface OccluderSegment {
  ax: number;
  az: number;
  bx: number;
  bz: number;
  maxY: number;
  id?: string;
}

export interface RenderPerfStats {
  fps: number;
  drawCalls: number;
  triangles: number;
  lod0: number;
  lod1: number;
  lod2: number;
  culled: number;
  occluded: number;
  dpr: number;
}

function centerLineSegment(
  x: number,
  y: number,
  w: number,
  h: number,
  angleDeg: number,
  maxY: number,
  id: string
): OccluderSegment {
  const cx = x + w / 2;
  const cz = y + h / 2;
  const rad = (angleDeg * Math.PI) / 180;
  const cos = Math.cos(rad);
  const sin = Math.sin(rad);
  const hx = w >= h ? w * 0.48 : 0;
  const hz = w >= h ? 0 : h * 0.48;
  return {
    ax: cx - hx * cos + hz * sin,
    az: cz - hx * sin - hz * cos,
    bx: cx + hx * cos - hz * sin,
    bz: cz + hx * sin + hz * cos,
    maxY,
    id,
  };
}

export function buildOccluderSegments(layout: Layout, wallHeight: number): OccluderSegment[] {
  const segments: OccluderSegment[] = [];
  for (const wall of wallSegments(layout)) {
    if (wall.opening) continue;
    segments.push({
      ax: wall.start[0],
      az: wall.start[1],
      bx: wall.end[0],
      bz: wall.end[1],
      maxY: wallHeight,
    });
  }
  for (const o of layout.obstacles) {
    if (o.fixture === 'partition') {
      if (o.polygon && o.polygon.length >= 3) {
        const poly = obsPoly(o);
        for (let i = 0; i < poly.length; i++) {
          const a = poly[i], b = poly[(i + 1) % poly.length];
          segments.push({ ax: a[0], az: a[1], bx: b[0], bz: b[1], maxY: o.elev, id: o.id });
        }
      } else {
        segments.push(centerLineSegment(o.x, o.y, o.w, o.h, o.angle, o.elev, o.id));
      }
    } else if (o.fixture === 'column') {
      const cx = o.x + o.w / 2;
      const cz = o.y + o.h / 2;
      const rad = (o.angle * Math.PI) / 180;
      const cos = Math.cos(rad);
      const sin = Math.sin(rad);
      const hw = o.w * 0.45;
      const hh = o.h * 0.45;
      const rot = (dx: number, dz: number): [number, number] => [cx + dx * cos - dz * sin, cz + dx * sin + dz * cos];
      const [ax1, az1] = rot(-hw, -hh);
      const [bx1, bz1] = rot(hw, hh);
      const [ax2, az2] = rot(hw, -hh);
      const [bx2, bz2] = rot(-hw, hh);
      segments.push({ ax: ax1, az: az1, bx: bx1, bz: bz1, maxY: o.elev, id: o.id });
      segments.push({ ax: ax2, az: az2, bx: bx2, bz: bz2, maxY: o.elev, id: o.id });
    } else if (
      (o.fixture === 'fridge' || o.fixture === 'locked-cabinet' || o.fixture === 'locker') &&
      o.elev >= 2.0
    ) {
      if (o.polygon && o.polygon.length >= 3) {
        const poly = obsPoly(o);
        for (let i = 0; i < poly.length; i++) {
          const a = poly[i], b = poly[(i + 1) % poly.length];
          segments.push({ ax: a[0], az: a[1], bx: b[0], bz: b[1], maxY: o.elev, id: o.id });
        }
      } else {
        segments.push(centerLineSegment(o.x, o.y, o.w, o.h, o.angle, o.elev, o.id));
      }
    }
  }
  return segments;
}

export function computeLodLevel(dist: number, renderDist: number, prevLod: LodLevel | null = null): LodLevel {
  if (!Number.isFinite(renderDist)) return 0;
  const d = Math.max(6, renderDist);
  const t01 = d * 0.45;
  const t12 = d * 0.75;
  const t23 = d * 1.2;
  const h = prevLod !== null ? d * 0.04 : 0;

  if (prevLod === 0) {
    if (dist <= t01 + h) return 0;
    if (dist < t12) return 1;
    if (dist < t23) return 2;
    return 3;
  }
  if (prevLod === 1) {
    if (dist < t01 - h) return 0;
    if (dist <= t12 + h) return 1;
    if (dist < t23) return 2;
    return 3;
  }
  if (prevLod === 2) {
    if (dist < t01 - h) return 0;
    if (dist < t12 - h) return 1;
    if (dist <= t23 + h) return 2;
    return 3;
  }
  if (prevLod === 3) {
    if (dist < t01 - h) return 0;
    if (dist < t12 - h) return 1;
    if (dist < t23 - h) return 2;
    return 3;
  }
  if (dist < t01) return 0;
  if (dist < t12) return 1;
  if (dist < t23) return 2;
  return 3;
}

function segmentsIntersect2D(
  ax: number,
  az: number,
  bx: number,
  bz: number,
  cx: number,
  cz: number,
  dx: number,
  dz: number
): boolean {
  const rx = bx - ax;
  const rz = bz - az;
  const sx = dx - cx;
  const sz = dz - cz;
  const denom = rx * sz - rz * sx;
  if (Math.abs(denom) < 1e-8) return false;
  const qpx = cx - ax;
  const qpz = cz - az;
  const t = (qpx * sz - qpz * sx) / denom;
  const u = (qpx * rz - qpz * rx) / denom;
  return t > 0.02 && t < 0.98 && u >= -0.01 && u <= 1.01;
}

export function isOccluded2D(
  camX: number,
  camY: number,
  camZ: number,
  targetX: number,
  targetY: number,
  targetZ: number,
  radius: number,
  occluders: ReadonlyArray<OccluderSegment>,
  selfId?: string
): boolean {
  if (!occluders.length) return false;
  const dx = targetX - camX;
  const dz = targetZ - camZ;
  const distSq = dx * dx + dz * dz;
  if (distSq < 0.25) return false;

  const topRequired = Math.max(camY, targetY) - 0.08;
  const dist = Math.sqrt(distSq);
  const px = -dz / dist;
  const pz = dx / dist;
  const offset = Math.min(Math.max(0.15, radius * 0.75), 1.1);

  const rayBlocked = (tx: number, tz: number) => {
    for (let i = 0; i < occluders.length; i++) {
      const occ = occluders[i];
      if (occ.id && occ.id === selfId) continue;
      if (occ.maxY < topRequired) continue;
      if (segmentsIntersect2D(camX, camZ, tx, tz, occ.ax, occ.az, occ.bx, occ.bz)) return true;
    }
    return false;
  };

  if (!rayBlocked(targetX, targetZ)) return false;
  if (!rayBlocked(targetX + px * offset, targetZ + pz * offset)) return false;
  return rayBlocked(targetX - px * offset, targetZ - pz * offset);
}
