import { Euler, Quaternion, Vector3 } from 'three';
import { floorOutline, pointInFloor } from '../../core/footprint';
import type { StairDirection } from '../../core/floors';
import { clamp, distToObs } from '../../core/geometry';
import type { Layout, Obstacle } from '../../types';

export type NavigationMode = 'orbit' | 'walk' | 'freecam';

export const WALK_EYE_HEIGHT = 1.65;
export const WALK_SPEED = 1.9;
export const WALK_SPRINT_SPEED = 3.6;
export const FREECAM_SPEED = 2.8;
export const FREECAM_SPRINT_SPEED = 6.2;
export const PLAYER_RADIUS = 0.22;
export const MAX_PITCH = 1.48; // ~84.8°

const UP = new Vector3(0, 1, 0);

/** Check whether a circular 2D footprint at (x, z) fits inside the store room and clears blocking fixtures. */
export function isWalkablePoint(x: number, z: number, layout: Layout, margin = PLAYER_RADIUS): boolean {
  if (!Number.isFinite(x) || !Number.isFinite(z)) return false;
  if (layout.floorPolygon && layout.floorPolygon.length >= 3) {
    const r = margin * 0.85;
    if (
      !pointInFloor([x, z], layout.floorPolygon) ||
      !pointInFloor([x + r, z], layout.floorPolygon) ||
      !pointInFloor([x - r, z], layout.floorPolygon) ||
      !pointInFloor([x, z + r], layout.floorPolygon) ||
      !pointInFloor([x, z - r], layout.floorPolygon)
    ) {
      return false;
    }
  } else {
    if (x < margin || x > layout.widthM - margin || z < margin || z > layout.heightM - margin) {
      return false;
    }
  }

  for (const obs of layout.obstacles) {
    if (obs.elev <= 0.2 || obs.type === 'entrance' || obs.fixture === 'stairs') continue;
    if (distToObs(x, z, obs) < margin) return false;
  }
  return true;
}

function stairGeometryFrame(obs: Obstacle) {
  const cx = obs.x + obs.w / 2;
  const cz = obs.y + obs.h / 2;
  const rad = ((obs.angle || 0) * Math.PI) / 180;
  const cos = Math.cos(rad);
  const sin = Math.sin(rad);
  const alongX = obs.w >= obs.h;
  const runLen = alongX ? obs.w : obs.h;
  const stairWidth = alongX ? obs.h : obs.w;
  // Unit vector pointing toward the top end (u = 1) along the stair flight in world XZ.
  const dirX = alongX ? cos : sin;
  const dirZ = alongX ? sin : -cos;
  // Unit vector across the stair width toward positive lane (v > 0).
  const latX = alongX ? -sin : cos;
  const latZ = alongX ? cos : sin;
  return { cx, cz, runLen, stairWidth, dirX, dirZ, latX, latZ };
}

export function evaluateStairWalk(
  x: number,
  z: number,
  layout: Layout,
  stairDirection: StairDirection = 'up',
  wallHeight = 3.2,
  downDropOverride?: number,
  upRiseOverride?: number,
  currentFeetY?: number
): { onStairs: boolean; groundY: number; stairTransition?: 'up' | 'down' } {
  for (const obs of layout.obstacles) {
    if (obs.fixture !== 'stairs') continue;
    const { cx, cz, runLen, stairWidth, dirX, dirZ, latX, latZ } = stairGeometryFrame(obs);
    const dx = x - cx;
    const dz = z - cz;
    const projRun = dx * dirX + dz * dirZ;
    const projLat = dx * latX + dz * latZ;
    const u = (projRun + runLen / 2) / Math.max(0.2, runLen);
    const v = projLat / Math.max(0.2, stairWidth / 2);
    if (u < -0.04 || u > 1.04 || Math.abs(v) > 1.05) continue;

    const uc = clamp(u, 0, 1);
    const stairH = upRiseOverride && upRiseOverride > 0 ? upRiseOverride : Math.max(1.2, wallHeight);
    const downDrop = downDropOverride && downDropOverride > 0
      ? downDropOverride
      : Math.min(Math.max(1.8, obs.elev + 0.5), wallHeight);

    let climbingUp = stairDirection === 'up';
    if (stairDirection === 'both') {
      if (currentFeetY !== undefined) {
        const upY = uc * stairH;
        const downY = -(1 - uc) * downDrop;
        const distUp = Math.abs(currentFeetY - upY);
        const distDown = Math.abs(currentFeetY - downY);
        climbingUp = Math.abs(distUp - distDown) <= 0.15 ? v >= 0 : distUp < distDown;
      } else {
        climbingUp = v >= 0;
      }
    }

    if (climbingUp) {
      return {
        onStairs: true,
        groundY: uc * stairH,
        ...(uc >= 0.88 ? { stairTransition: 'up' as const } : {}),
      };
    }
    return {
      onStairs: true,
      groundY: -(1 - uc) * downDrop,
      ...(uc <= 0.12 ? { stairTransition: 'down' as const } : {}),
    };
  }
  return { onStairs: false, groundY: 0 };
}

/** Pick an unobstructed walk spawn right at the stair landing after transitioning between floors. */
export function findStairLandingSpawn(
  layout: Layout,
  arrivedFrom: 'below' | 'above',
  eyeHeight = WALK_EYE_HEIGHT
): { x: number; y: number; z: number; yaw: number; pitch: number } {
  const st = layout.obstacles.find((o) => o.fixture === 'stairs');
  if (!st) return findWalkSpawn(layout, eyeHeight);

  const { cx, cz, runLen, stairWidth, dirX, dirZ, latX, latZ } = stairGeometryFrame(st);
  const exitSign = arrivedFrom === 'below' ? 1 : -1;
  const endOffset = runLen / 2;
  const sideOffset = stairWidth / 2 + 0.48;

  const candidates: Array<[number, number]> = [];
  for (const dist of [0.55, 0.85, 1.25]) {
    candidates.push([cx + dirX * exitSign * (endOffset + dist), cz + dirZ * exitSign * (endOffset + dist)]);
  }
  for (const side of [-1, 1]) {
    for (const rOff of [endOffset - 0.15, endOffset * 0.5, 0, -endOffset * 0.5]) {
      candidates.push([
        cx + dirX * exitSign * rOff + latX * side * sideOffset,
        cz + dirZ * exitSign * rOff + latZ * side * sideOffset,
      ]);
    }
  }
  for (const dist of [0.65, 1.05]) {
    candidates.push([cx - dirX * exitSign * (endOffset + dist), cz - dirZ * exitSign * (endOffset + dist)]);
  }

  for (const [px, pz] of candidates) {
    if (isWalkablePoint(px, pz, layout)) {
      // Face away from the stair center into the open floor.
      const awayX = px - cx;
      const awayZ = pz - cz;
      const len = Math.hypot(awayX, awayZ);
      const yaw = len > 0.15 ? Math.atan2(-awayX, -awayZ) : Math.atan2(-dirX * exitSign, -dirZ * exitSign);
      return { x: px, y: eyeHeight, z: pz, yaw, pitch: -0.04 };
    }
  }
  return findWalkSpawn(layout, eyeHeight);
}

/** Slide smoothly along walls and aisles in first-person walk mode. */
export function resolveWalkMove(x: number, z: number, dx: number, dz: number, layout: Layout, margin = PLAYER_RADIUS): [number, number] {
  if (dx === 0 && dz === 0) return [x, z];
  const steps = Math.max(1, Math.ceil(Math.hypot(dx, dz) / 0.12));
  const stepX = dx / steps;
  const stepZ = dz / steps;
  let cx = x;
  let cz = z;

  for (let i = 0; i < steps; i++) {
    const nx = cx + stepX;
    const nz = cz + stepZ;
    if (isWalkablePoint(nx, nz, layout, margin)) {
      cx = nx;
      cz = nz;
      continue;
    }
    if (Math.abs(stepX) > 1e-6 && isWalkablePoint(nx, cz, layout, margin)) {
      cx = nx;
    } else if (Math.abs(stepZ) > 1e-6 && isWalkablePoint(cx, nz, layout, margin)) {
      cz = nz;
    }
  }
  return [cx, cz];
}

export function yawPitchFromDirection(direction: Vector3): { yaw: number; pitch: number } {
  const dir = direction.clone().normalize();
  return {
    yaw: Math.atan2(-dir.x, -dir.z),
    pitch: Math.asin(clamp(dir.y, -Math.sin(MAX_PITCH), Math.sin(MAX_PITCH))),
  };
}

export function applyLookRotation(quaternion: Quaternion, yaw: number, pitch: number): void {
  quaternion.setFromEuler(new Euler(clamp(pitch, -MAX_PITCH, MAX_PITCH), yaw, 0, 'YXZ'));
}

/** Pick an unobstructed human-eye-height spawn position near the entrance or store center. */
export function findWalkSpawn(layout: Layout, eyeHeight = WALK_EYE_HEIGHT): { x: number; y: number; z: number; yaw: number; pitch: number } {
  const outline = floorOutline(layout);
  const cx = outline.reduce((s, p) => s + p[0], 0) / outline.length;
  const cz = outline.reduce((s, p) => s + p[1], 0) / outline.length;

  const candidates: Array<[number, number]> = [];
  const entrance = layout.obstacles.find((o) => o.type === 'entrance');
  if (entrance) {
    const ex = entrance.x + entrance.w / 2;
    const ez = entrance.y + entrance.h / 2;
    const toCenterX = cx - ex;
    const toCenterZ = cz - ez;
    const len = Math.hypot(toCenterX, toCenterZ) || 1;
    const ux = toCenterX / len;
    const uz = toCenterZ / len;
    for (const d of [0.9, 1.4, 1.9, 0.55]) {
      candidates.push([ex + ux * d, ez + uz * d]);
    }
  }

  candidates.push([cx, cz]);
  const maxR = Math.max(layout.widthM, layout.heightM);
  for (let radius = 0.45; radius <= maxR; radius += 0.45) {
    for (let angle = 0; angle < Math.PI * 2; angle += Math.PI / 6) {
      candidates.push([cx + Math.cos(angle) * radius, cz + Math.sin(angle) * radius]);
    }
  }

  let sx = cx;
  let sz = cz;
  for (const [px, pz] of candidates) {
    if (isWalkablePoint(px, pz, layout)) {
      sx = px;
      sz = pz;
      break;
    }
  }

  const lookDx = cx - sx;
  const lookDz = cz - sz;
  const lookLen = Math.hypot(lookDx, lookDz);
  const yaw = lookLen > 0.25 ? Math.atan2(-lookDx, -lookDz) : Math.atan2(-1, -1);

  return { x: sx, y: eyeHeight, z: sz, yaw, pitch: -0.04 };
}

export interface StepInput {
  mode: Exclude<NavigationMode, 'orbit'>;
  x: number;
  y: number;
  z: number;
  yaw: number;
  pitch: number;
  forward: number;
  strafe: number;
  vertical: number;
  sprint: boolean;
  dt: number;
  layout: Layout;
  eyeHeight?: number;
  stairDirection?: StairDirection;
  wallHeight?: number;
  downDrop?: number;
  upRise?: number;
}

export function stepFirstPersonMovement(input: StepInput): { x: number; y: number; z: number; stairTransition?: 'up' | 'down' } {
  const { mode, x, y, z, yaw, pitch, forward, strafe, vertical, sprint, dt, layout } = input;
  const clampedDt = Math.min(Math.max(dt, 0), 0.1);
  if (clampedDt === 0) return { x, y, z };

  if (mode === 'walk') {
    const fwdX = -Math.sin(yaw);
    const fwdZ = -Math.cos(yaw);
    const rightX = Math.cos(yaw);
    const rightZ = -Math.sin(yaw);

    let mx = fwdX * forward + rightX * strafe;
    let mz = fwdZ * forward + rightZ * strafe;
    const len = Math.hypot(mx, mz);
    if (len > 1e-5) {
      const factor = Math.min(1, len) / len;
      const speed = (sprint ? WALK_SPRINT_SPEED : WALK_SPEED) * clampedDt;
      mx = mx * factor * speed;
      mz = mz * factor * speed;
    }
    const eyeH = input.eyeHeight ?? WALK_EYE_HEIGHT;
    const [nx, nz] = resolveWalkMove(x, z, mx, mz, layout);
    const stairInfo = evaluateStairWalk(nx, nz, layout, input.stairDirection ?? 'up', input.wallHeight, input.downDrop, input.upRise, y - eyeH);
    return {
      x: nx,
      y: eyeH + stairInfo.groundY,
      z: nz,
      ...(stairInfo.stairTransition ? { stairTransition: stairInfo.stairTransition } : {}),
    };
  }

  // Freecam: 6-DoF movement along the camera's look vector + vertical world lift.
  const look = new Vector3(0, 0, -1).applyEuler(new Euler(clamp(pitch, -MAX_PITCH, MAX_PITCH), yaw, 0, 'YXZ'));
  const right = new Vector3(1, 0, 0).applyAxisAngle(UP, yaw);
  const move = new Vector3()
    .addScaledVector(look, forward)
    .addScaledVector(right, strafe)
    .addScaledVector(UP, vertical);

  const moveLen = move.length();
  if (moveLen > 1e-5) {
    const factor = Math.min(1, moveLen) / moveLen;
    move.multiplyScalar(factor * (sprint ? FREECAM_SPRINT_SPEED : FREECAM_SPEED) * clampedDt);
  }
  const boundPad = Math.max(layout.widthM, layout.heightM) * 2.5;
  return {
    x: clamp(x + move.x, -boundPad, layout.widthM + boundPad),
    y: clamp(y + move.y, 0.15, Math.max(12, boundPad)),
    z: clamp(z + move.z, -boundPad, layout.heightM + boundPad),
  };
}
