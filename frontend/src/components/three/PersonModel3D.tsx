import { memo, useEffect, useMemo, useRef, type RefObject } from 'react';
import { useFrame } from '@react-three/fiber';
import type { Group, Texture } from 'three';
import type { Layout, Obstacle, Person } from '../../types';
import type { Selection } from '../canvas/shared';
import { directionalFixtureRotation, floorOutline } from '../../core/footprint';
import { distToObs } from '../../core/geometry';
import { isCashierPerson, isSeatableFixture } from '../../core/person';
import { isWalkablePoint } from './firstPersonNav';
import { GLB_PERSON_URLS, PersonGlbModel3D, usePersonGlb } from './PersonGlbModel3D';
import {
  getSharedBasicMaterial,
  getSharedCapsuleGeometry,
  getSharedStandardMaterial,
  UNIT_BOX,
  UNIT_PLANE,
  UNIT_SPHERE,
} from './renderPool';

export const SHIRT_COLORS = ['#567a6b', '#6d7792', '#a87f58', '#587e8d', '#8c6662', '#7d738d'];
export const PANT_COLORS = ['#3b4541', '#48525e', '#5b5349', '#31373d'];
export const SKIN_TONES = ['#d8b899', '#cfa884', '#e0c0a3', '#c69b75'];
export const HAIR_COLORS = ['#38322b', '#4d4035', '#272522', '#5b4a3b'];
export const SHOE_COLORS = ['#39423e', '#4f4842', '#2c3338', '#68594c'];

const MERCHANDISE_FIXTURES = new Set([
  'gondola',
  'wall-shelf',
  'fridge',
  'freezer',
  'endcap',
  'promo-island',
  'bakery-case',
  'snack-bar',
  'locked-cabinet',
]);

export interface SeatPose {
  x: number;
  y: number;
  seatY: number;
  yaw: number;
}

/** Detect an adjacent chair or waiting bench so a shopper naturally sits facing outward (or toward a nearby table). */
export function findNearbySeat(person: Person, obstacles?: Obstacle[], layout?: Layout): SeatPose | null {
  if (person.posture === 'standing' || !obstacles?.length) return null;
  if (isCashierPerson(person, obstacles)) return null;

  let best: Obstacle | null = null;
  let bestDist = Infinity;
  for (const o of obstacles) {
    if (!isSeatableFixture(o)) continue;
    const cx = o.x + o.w / 2;
    const cy = o.y + o.h / 2;
    const maxRange = person.posture === 'sitting' ? 0.85 : Math.max(0.45, Math.max(o.w, o.h) * 0.65);
    const d = Math.hypot(person.x - cx, person.y - cy);
    if (d <= maxRange && d < bestDist) {
      bestDist = d;
      best = o;
    }
  }
  if (!best) return null;

  const cx = best.x + best.w / 2;
  const cy = best.y + best.h / 2;
  const isBench = best.fixture === 'seating';
  const isBarStool = !isBench && Math.max(best.w, best.h) <= 0.44;
  const seatY = isBench
    ? Math.min(0.42, best.elev * 0.78)
    : isBarStool
      ? Math.min(0.44, best.elev * 0.78)
      : Math.max(0.45, Math.min(0.47, best.elev * 0.84));

  let yaw = -((best.angle || 0) * Math.PI) / 180;
  if (isBarStool) {
    let bestTable: Obstacle | null = null;
    let tableDist = 1.2;
    for (const o of obstacles) {
      if (o.fixture !== 'seating' || isSeatableFixture(o)) continue;
      const tx = o.x + o.w / 2;
      const ty = o.y + o.h / 2;
      const td = Math.hypot(tx - cx, ty - cy);
      if (td > 0.1 && td <= tableDist) {
        tableDist = td;
        bestTable = o;
      }
    }
    if (bestTable) {
      yaw = Math.atan2(bestTable.x + bestTable.w / 2 - cx, bestTable.y + bestTable.h / 2 - cy);
    }
  } else if (isBench && layout) {
    yaw += directionalFixtureRotation(best, floorOutline(layout), obstacles);
  } else {
    const aligned = best.h > best.w ? -Math.PI / 2 : 0;
    yaw += aligned;
  }

  return { x: cx, y: cy, seatY, yaw };
}

export function findNearestPosYaw(person: Person, obstacles?: Obstacle[]): number | null {
  if (!obstacles?.length) return null;
  let best: Obstacle | null = null;
  let bestDist = 2.0;
  for (const o of obstacles) {
    if (o.type !== 'pos') continue;
    const d = distToObs(person.x, person.y, o);
    if (d <= bestDist) {
      bestDist = d;
      best = o;
    }
  }
  if (!best) return null;
  return Math.atan2(best.x + best.w / 2 - person.x, best.y + best.h / 2 - person.y);
}

export interface ShelfSpot {
  x: number;
  z: number;
  faceYaw: number;
}

export function buildNearbyShelfSpots(baseX: number, baseZ: number, layout?: Layout): ShelfSpot[] {
  if (!layout) return [];
  const spots: ShelfSpot[] = [];
  for (const o of layout.obstacles) {
    if (o.type !== 'shelf') continue;
    if (o.fixture && !MERCHANDISE_FIXTURES.has(o.fixture)) continue;
    const cx = o.x + o.w / 2;
    const cz = o.y + o.h / 2;
    if (Math.hypot(cx - baseX, cz - baseZ) > 5.5) continue;

    const rad = ((o.angle || 0) * Math.PI) / 180;
    const cos = Math.cos(rad);
    const sin = Math.sin(rad);
    const halfW = o.w / 2;
    const halfD = o.h / 2;
    const candidates: Array<[number, number]> = [
      [0, halfD + 0.48],
      [0, -(halfD + 0.48)],
      [halfW + 0.48, 0],
      [-(halfW + 0.48), 0],
    ];
    for (const [lx, lz] of candidates) {
      const px = cx + lx * cos - lz * sin;
      const pz = cz + lx * sin + lz * cos;
      if (Math.hypot(px - baseX, pz - baseZ) <= 5.2 && isWalkablePoint(px, pz, layout, 0.28)) {
        spots.push({
          x: px,
          z: pz,
          faceYaw: Math.atan2(cx - px, cz - pz),
        });
      }
    }
  }
  return spots;
}

export function shortestAngleDiff(from: number, to: number): number {
  let diff = ((to - from + Math.PI) % (Math.PI * 2)) - Math.PI;
  if (diff < -Math.PI) diff += Math.PI * 2;
  return diff;
}

export function lerpVal(cur: number, target: number, alpha: number): number {
  return cur + (target - cur) * Math.min(1, alpha);
}

export type CashierMode = 'scan' | 'register' | 'greet';
export type ShopperState = 'walk' | 'browse' | 'grab' | 'steal';

function PersonAnimator({
  personId,
  baseX,
  baseZ,
  baseYaw,
  baseBodyY,
  seated,
  isStaff,
  selected,
  pose,
  leftHandFree,
  rightHandFree,
  bothHandsFree,
  hasBasket,
  hasToteBag,
  layout,
  rootRef,
  bodyRef,
  headRef,
  leftArmRef,
  rightArmRef,
  leftForearmRef,
  rightForearmRef,
  heldItemRef,
  basketAddedItemRef,
  leftLegRef,
  rightLegRef,
  leftKneeRef,
  rightKneeRef,
}: {
  personId: string;
  baseX: number;
  baseZ: number;
  baseYaw: number;
  baseBodyY: number;
  seated: boolean;
  isStaff: boolean;
  selected: boolean;
  pose: number;
  leftHandFree: boolean;
  rightHandFree: boolean;
  bothHandsFree: boolean;
  hasBasket: boolean;
  hasToteBag: boolean;
  layout?: Layout;
  rootRef: RefObject<Group | null>;
  bodyRef: RefObject<Group | null>;
  headRef: RefObject<Group | null>;
  leftArmRef: RefObject<Group | null>;
  rightArmRef: RefObject<Group | null>;
  leftForearmRef: RefObject<Group | null>;
  rightForearmRef: RefObject<Group | null>;
  heldItemRef: RefObject<Group | null>;
  basketAddedItemRef: RefObject<Group | null>;
  leftLegRef: RefObject<Group | null>;
  rightLegRef: RefObject<Group | null>;
  leftKneeRef: RefObject<Group | null>;
  rightKneeRef: RefObject<Group | null>;
}) {
  const variation = useMemo(
    () => Array.from(personId).reduce((sum, ch, i) => sum + ch.charCodeAt(0) * (i + 1), 0),
    [personId]
  );
  const shelfSpots = useMemo(
    () => (seated || isStaff ? [] : buildNearbyShelfSpots(baseX, baseZ, layout)),
    [seated, isStaff, baseX, baseZ, layout]
  );

  const simRef = useRef({
    x: baseX,
    z: baseZ,
    yaw: baseYaw,
    heading: ((variation % 12) / 12) * Math.PI * 2,
    speed: 0.58 + (variation % 5) * 0.05,
    phase: (variation % 628) / 100,
    idleTime: 0,
    seed: (variation % 997) + 1,
    // Cashier cycling
    cashierMode: (['scan', 'register', 'greet'] as const)[variation % 3] as CashierMode,
    cashierTimer: 2.2 + (variation % 4) * 0.7,
    // Shopper state machine
    shopperState: (!seated && !isStaff && !selected && Boolean(layout) && (variation % 5 !== 0) ? 'walk' : 'browse') as ShopperState,
    stateTimer: 1.5 + (variation % 4) * 0.8,
    stateElapsed: 0,
    targetSpot: null as ShelfSpot | null,
    lastProgressX: baseX,
    lastProgressZ: baseZ,
    stuckTimer: 0,
    briskEscapeTimer: 0,
    shelfVisits: variation % 3,
  });

  useEffect(() => {
    const s = simRef.current;
    s.x = baseX;
    s.z = baseZ;
    s.yaw = baseYaw;
    s.lastProgressX = baseX;
    s.lastProgressZ = baseZ;
    s.stuckTimer = 0;
    s.briskEscapeTimer = 0;
    s.targetSpot = shelfSpots.length ? shelfSpots[variation % shelfSpots.length] : null;
    s.shopperState = !seated && !isStaff && !selected && Boolean(layout) && (variation % 5 !== 0) ? 'walk' : 'browse';
    s.stateElapsed = 0;
    s.stateTimer = s.shopperState === 'walk' ? 4.5 : 1.6 + (variation % 3) * 0.8;
    if (heldItemRef.current) {
      heldItemRef.current.visible = false;
      heldItemRef.current.scale.set(1, 1, 1);
    }
    if (basketAddedItemRef.current) basketAddedItemRef.current.visible = false;
  }, [baseX, baseZ, baseYaw, seated, isStaff, selected, layout, variation, shelfSpots, heldItemRef, basketAddedItemRef]);

  const hasFreeHand = leftHandFree || rightHandFree;
  const useLeftHand = !rightHandFree && leftHandFree;

  const baseLeftArmX = seated ? -0.35 : pose === 1 ? -0.18 : pose === 3 ? -0.12 : 0.06;
  const baseRightArmX = seated ? -0.42 : pose === 0 ? -0.52 : pose === 2 ? -0.28 : pose === 3 ? -0.36 : 0.06;
  const baseLeftForearmX = seated ? -0.68 : pose === 1 ? -0.35 : pose === 3 ? -0.25 : -0.15;
  const baseRightForearmX = seated ? -0.72 : pose === 0 ? -0.55 : pose === 2 ? -0.78 : pose === 3 ? -0.68 : -0.12;
  const baseHeadX = seated ? 0.04 : pose === 0 ? -0.04 : pose === 2 ? 0.14 : 0.02;
  const baseHeadY = seated ? 0 : pose === 0 ? 0.15 : -0.08;

  const nextRand = (s: { seed: number }) => {
    s.seed = (s.seed * 1664525 + 1013904223) >>> 0;
    return (s.seed % 1000) / 1000;
  };

  useFrame((_, rawDelta) => {
    const delta = Math.min(rawDelta, 0.05);
    const s = simRef.current;
    s.idleTime += delta;
    s.stateElapsed += delta;

    const root = rootRef.current;
    const body = bodyRef.current;
    const head = headRef.current;
    const lArm = leftArmRef.current;
    const rArm = rightArmRef.current;
    const lForearm = leftForearmRef.current;
    const rForearm = rightForearmRef.current;
    const heldItem = heldItemRef.current;
    const basketAddedItem = basketAddedItemRef.current;
    const lLeg = leftLegRef.current;
    const rLeg = rightLegRef.current;
    const lKnee = leftKneeRef.current;
    const rKnee = rightKneeRef.current;
    if (!root || !body) return;

    const ease = Math.min(1, delta * 9);
    if (heldItem && (!hasFreeHand || isStaff || seated || selected || s.shopperState === 'walk' || s.shopperState === 'browse')) {
      heldItem.visible = false;
      heldItem.scale.set(1, 1, 1);
    }

    // 1. Cashier POS workstation animations
    if (isStaff && !selected) {
      s.cashierTimer -= delta;
      if (s.cashierTimer <= 0) {
        const r = nextRand(s);
        const modes: CashierMode[] = ['scan', 'register', 'greet'];
        s.cashierMode = modes[Math.floor(r * modes.length) % modes.length];
        s.cashierTimer = 3.0 + nextRand(s) * 2.2;
      }

      root.position.set(baseX, 0, baseZ);
      root.rotation.y = lerpVal(root.rotation.y, baseYaw, delta * 6);
      const t = s.idleTime;

      if (s.cashierMode === 'scan') {
        body.position.y = lerpVal(body.position.y, baseBodyY + Math.sin(t * 2.2) * 0.008, ease);
        body.rotation.x = lerpVal(body.rotation.x, 0.06, ease);
        if (head) {
          head.rotation.x = lerpVal(head.rotation.x, 0.16, ease);
          head.rotation.y = lerpVal(head.rotation.y, Math.sin(t * 1.8) * 0.18, ease);
        }
        if (rArm) {
          rArm.rotation.x = lerpVal(rArm.rotation.x, -0.68, ease);
          rArm.rotation.z = lerpVal(rArm.rotation.z, 0.08 + Math.sin(t * 3.6) * 0.28, ease);
        }
        if (rForearm) {
          rForearm.rotation.x = lerpVal(rForearm.rotation.x, -0.78 - Math.cos(t * 3.6) * 0.14, ease);
        }
        if (lArm) {
          lArm.rotation.x = lerpVal(lArm.rotation.x, -0.52 + Math.sin(t * 2.2) * 0.14, ease);
          lArm.rotation.z = lerpVal(lArm.rotation.z, -0.06, ease);
        }
        if (lForearm) {
          lForearm.rotation.x = lerpVal(lForearm.rotation.x, -0.62, ease);
        }
      } else if (s.cashierMode === 'register') {
        body.position.y = lerpVal(body.position.y, baseBodyY + Math.sin(t * 1.8) * 0.006, ease);
        body.rotation.x = lerpVal(body.rotation.x, 0.04, ease);
        if (head) {
          head.rotation.x = lerpVal(head.rotation.x, -0.02, ease);
          head.rotation.y = lerpVal(head.rotation.y, Math.sin(t * 1.1) * 0.08, ease);
        }
        if (lArm) {
          lArm.rotation.x = lerpVal(lArm.rotation.x, -0.55, ease);
          lArm.rotation.z = lerpVal(lArm.rotation.z, -0.04, ease);
        }
        if (rArm) {
          rArm.rotation.x = lerpVal(rArm.rotation.x, -0.58, ease);
          rArm.rotation.z = lerpVal(rArm.rotation.z, 0.04, ease);
        }
        if (lForearm) lForearm.rotation.x = lerpVal(lForearm.rotation.x, -0.82 + Math.cos(t * 6.5) * 0.08, ease);
        if (rForearm) rForearm.rotation.x = lerpVal(rForearm.rotation.x, -0.86 + Math.sin(t * 7.5) * 0.09, ease);
      } else {
        body.position.y = lerpVal(body.position.y, baseBodyY + Math.sin(t * 1.6) * 0.006, ease);
        body.rotation.x = lerpVal(body.rotation.x, 0.02, ease);
        if (head) {
          head.rotation.x = lerpVal(head.rotation.x, -0.05, ease);
          head.rotation.y = lerpVal(head.rotation.y, Math.sin(t * 1.2) * 0.28, ease);
        }
        if (rArm) {
          rArm.rotation.x = lerpVal(rArm.rotation.x, -0.35, ease);
          rArm.rotation.z = lerpVal(rArm.rotation.z, 0.14, ease);
        }
        if (rForearm) rForearm.rotation.x = lerpVal(rForearm.rotation.x, -0.45 + Math.sin(t * 2.5) * 0.1, ease);
        if (lArm) {
          lArm.rotation.x = lerpVal(lArm.rotation.x, -0.18, ease);
          lArm.rotation.z = lerpVal(lArm.rotation.z, -0.1, ease);
        }
        if (lForearm) lForearm.rotation.x = lerpVal(lForearm.rotation.x, -0.32, ease);
      }
      return;
    }

    // 2. Seated / Selected static idle
    if (seated || selected || !layout) {
      if (s.x !== baseX || s.z !== baseZ) {
        s.x = baseX;
        s.z = baseZ;
        s.yaw = baseYaw;
      }
      root.position.set(s.x, 0, s.z);
      root.rotation.y = s.yaw;
      const idlePhase = s.idleTime * 1.7 + (variation % 11) * 0.7;
      body.position.y = baseBodyY + Math.sin(idlePhase) * 0.007;
      body.rotation.x = lerpVal(body.rotation.x, 0, ease);
      if (head) {
        head.rotation.x = baseHeadX + Math.sin(idlePhase * 0.6) * 0.03;
        head.rotation.y = baseHeadY + Math.sin(idlePhase * 0.42) * (seated ? 0.2 : 0.12);
      }
      if (lArm) {
        lArm.rotation.x = lerpVal(lArm.rotation.x, baseLeftArmX + Math.sin(idlePhase * 0.8) * 0.03, ease);
        lArm.rotation.z = lerpVal(lArm.rotation.z, -0.1, ease);
      }
      if (rArm) {
        rArm.rotation.x = lerpVal(rArm.rotation.x, baseRightArmX + Math.cos(idlePhase * 0.75) * 0.035, ease);
        rArm.rotation.z = lerpVal(rArm.rotation.z, 0.1, ease);
      }
      if (lForearm) lForearm.rotation.x = lerpVal(lForearm.rotation.x, baseLeftForearmX, ease);
      if (rForearm) rForearm.rotation.x = lerpVal(rForearm.rotation.x, baseRightForearmX, ease);
      if (!seated) {
        if (lLeg) lLeg.rotation.x = lerpVal(lLeg.rotation.x, 0, ease);
        if (rLeg) rLeg.rotation.x = lerpVal(rLeg.rotation.x, 0, ease);
        if (lKnee) lKnee.rotation.x = lerpVal(lKnee.rotation.x, 0, ease);
        if (rKnee) rKnee.rotation.x = lerpVal(rKnee.rotation.x, 0, ease);
      }
      return;
    }

    // 3. Standing Shopper multi-action state machine (walk -> browse / grab / steal)
    if (s.briskEscapeTimer > 0) s.briskEscapeTimer = Math.max(0, s.briskEscapeTimer - delta);

    const pickShelfAction = (hasSpot: boolean): { nextState: ShopperState; duration: number } => {
      if (!hasSpot || !hasFreeHand) {
        return { nextState: 'browse', duration: hasSpot ? 2.6 + nextRand(s) * 1.4 : 1.5 + nextRand(s) * 2.0 };
      }
      s.shelfVisits += 1;
      const r = nextRand(s);
      if (s.shelfVisits % 3 === 0 || r < 0.25) {
        return { nextState: 'steal', duration: 4.4 };
      }
      if (r < 0.65) {
        return { nextState: 'grab', duration: 4.2 };
      }
      return { nextState: 'browse', duration: 2.5 + nextRand(s) * 1.4 };
    };

    const startNextWalk = () => {
      s.shopperState = 'walk';
      s.stateElapsed = 0;
      s.stuckTimer = 0;
      s.lastProgressX = s.x;
      s.lastProgressZ = s.z;
      if (shelfSpots.length > 0) {
        const idx = Math.floor(nextRand(s) * shelfSpots.length) % shelfSpots.length;
        s.targetSpot = shelfSpots[idx];
        s.stateTimer = 5.5 + nextRand(s) * 3.5;
      } else {
        s.targetSpot = null;
        s.stateTimer = 2.6 + nextRand(s) * 3.2;
        const distHome = Math.hypot(s.x - baseX, s.z - baseZ);
        s.heading = distHome > 2.0
          ? Math.atan2(baseX - s.x, baseZ - s.z) + (nextRand(s) - 0.5) * 1.0
          : s.heading + (nextRand(s) - 0.5) * 2.2;
      }
    };

    if (s.shopperState === 'walk') {
      const activeSpeed = s.briskEscapeTimer > 0 ? s.speed * 1.32 : s.speed;
      if (s.targetSpot) {
        const toTargetX = s.targetSpot.x - s.x;
        const toTargetZ = s.targetSpot.z - s.z;
        const distToTarget = Math.hypot(toTargetX, toTargetZ);
        if (distToTarget < 0.28) {
          const picked = pickShelfAction(true);
          s.shopperState = picked.nextState;
          s.stateTimer = picked.duration;
          s.stateElapsed = 0;
        } else {
          s.heading = Math.atan2(toTargetX, toTargetZ);
        }
      } else {
        s.stateTimer -= delta;
        if (s.stateTimer <= 0) {
          const picked = pickShelfAction(false);
          s.shopperState = picked.nextState;
          s.stateTimer = picked.duration;
          s.stateElapsed = 0;
        }
      }

      let walkingNow = false;
      if (s.shopperState === 'walk') {
        const dx = Math.sin(s.heading) * activeSpeed * delta;
        const dz = Math.cos(s.heading) * activeSpeed * delta;
        const nx = s.x + dx;
        const nz = s.z + dz;
        if (Math.hypot(nx - baseX, nz - baseZ) <= 5.2 && isWalkablePoint(nx, nz, layout, 0.28)) {
          s.x = nx;
          s.z = nz;
          walkingNow = true;
          s.yaw += shortestAngleDiff(s.yaw, s.heading) * Math.min(1, delta * 8);
          s.stuckTimer += delta;
          if (s.stuckTimer >= 0.7) {
            const movedDist = Math.hypot(s.x - s.lastProgressX, s.z - s.lastProgressZ);
            s.lastProgressX = s.x;
            s.lastProgressZ = s.z;
            s.stuckTimer = 0;
            if (movedDist < 0.08) {
              s.targetSpot = null;
              s.heading += (nextRand(s) > 0.5 ? 1 : -1) * 1.6;
            }
          }
        } else {
          s.targetSpot = null;
          const r = nextRand(s);
          const toHome = Math.atan2(baseX - s.x, baseZ - s.z);
          s.heading = Math.hypot(s.x - baseX, s.z - baseZ) > 2.2
            ? toHome + (r - 0.5) * 1.1
            : s.heading + (r > 0.5 ? 1 : -1) * (1.2 + r * 1.1);
          if ((s.seed & 3) === 0) {
            const picked = pickShelfAction(false);
            s.shopperState = picked.nextState;
            s.stateTimer = picked.duration;
            s.stateElapsed = 0;
          }
        }
        if (s.targetSpot && s.stateElapsed >= s.stateTimer) {
          s.targetSpot = null;
          s.stateTimer = 2.0;
          s.stateElapsed = 0;
        }
      }

      root.position.set(s.x, 0, s.z);
      root.rotation.y = s.yaw;

      if (walkingNow) {
        s.phase += delta * activeSpeed * 7.2;
        const swing = Math.sin(s.phase) * 0.46;
        const breathBob = Math.abs(Math.sin(s.phase)) * 0.028;
        const concealing = s.briskEscapeTimer > 0;
        body.position.y = baseBodyY + breathBob - (concealing ? 0.015 : 0);
        body.rotation.x = lerpVal(body.rotation.x, concealing ? 0.08 : 0, ease);
        if (head) {
          head.rotation.x = baseHeadX * 0.4 + Math.cos(s.phase * 2) * 0.02;
          head.rotation.y = concealing
            ? Math.sin(s.idleTime * 2.4) * 0.36
            : Math.sin(s.idleTime * 0.8 + (variation % 7)) * 0.14;
        }
        const concealRight = concealing && rightHandFree;
        const concealLeft = concealing && useLeftHand;
        if (lArm) {
          if (concealLeft) {
            lArm.rotation.x = lerpVal(lArm.rotation.x, -0.45, ease);
            lArm.rotation.z = lerpVal(lArm.rotation.z, 0.26, ease);
          } else {
            lArm.rotation.x = baseLeftArmX * 0.45 - swing * 0.55;
            lArm.rotation.z = lerpVal(lArm.rotation.z, -0.1, ease);
          }
        }
        if (rArm) {
          if (concealRight) {
            rArm.rotation.x = lerpVal(rArm.rotation.x, -0.45, ease);
            rArm.rotation.z = lerpVal(rArm.rotation.z, -0.26, ease);
          } else {
            rArm.rotation.x = baseRightArmX * 0.45 + swing * 0.55;
            rArm.rotation.z = lerpVal(rArm.rotation.z, 0.1, ease);
          }
        }
        if (lForearm) lForearm.rotation.x = lerpVal(lForearm.rotation.x, concealLeft ? -1.15 : baseLeftForearmX * 0.5, ease);
        if (rForearm) rForearm.rotation.x = lerpVal(rForearm.rotation.x, concealRight ? -1.15 : baseRightForearmX * 0.5, ease);
        if (lLeg) lLeg.rotation.x = swing;
        if (rLeg) rLeg.rotation.x = -swing;
        if (lKnee) lKnee.rotation.x = Math.max(0, Math.sin(s.phase + 0.55)) * 0.42;
        if (rKnee) rKnee.rotation.x = Math.max(0, Math.sin(s.phase + Math.PI + 0.55)) * 0.42;
        return;
      }
    }

    // Shopper stationary shelf actions (browse / grab / steal)
    s.stateTimer -= delta;
    if (s.stateTimer <= 0) {
      if (s.shopperState === 'steal') {
        s.briskEscapeTimer = 2.6;
      }
      startNextWalk();
      return;
    }

    if (s.targetSpot) {
      s.yaw += shortestAngleDiff(s.yaw, s.targetSpot.faceYaw) * Math.min(1, delta * 7.5);
    }
    root.position.set(s.x, 0, s.z);
    root.rotation.y = s.yaw;

    const tAct = s.stateElapsed;
    const activeArm = useLeftHand ? lArm : rArm;
    const activeForearm = useLeftHand ? lForearm : rForearm;
    const offArm = useLeftHand ? rArm : lArm;
    const offForearm = useLeftHand ? rForearm : lForearm;
    const activeBaseArmX = useLeftHand ? baseLeftArmX : baseRightArmX;
    const activeBaseForearmX = useLeftHand ? baseLeftForearmX : baseRightForearmX;
    const offBaseArmX = useLeftHand ? baseRightArmX : baseLeftArmX;
    const offBaseForearmX = useLeftHand ? baseRightForearmX : baseLeftForearmX;
    const sideSign = useLeftHand ? -1 : 1;

    if (s.shopperState === 'browse') {
      if (lLeg) lLeg.rotation.x = lerpVal(lLeg.rotation.x, 0, ease);
      if (rLeg) rLeg.rotation.x = lerpVal(rLeg.rotation.x, 0, ease);
      if (lKnee) lKnee.rotation.x = lerpVal(lKnee.rotation.x, 0, ease);
      if (rKnee) rKnee.rotation.x = lerpVal(rKnee.rotation.x, 0, ease);
      const idlePhase = s.idleTime * 1.7 + (variation % 11) * 0.7;
      body.position.y = lerpVal(body.position.y, baseBodyY + Math.sin(idlePhase) * 0.007, ease);
      body.rotation.x = lerpVal(body.rotation.x, 0.02, ease);
      if (head) {
        head.rotation.x = lerpVal(head.rotation.x, -0.06 + Math.sin(tAct * 0.9) * 0.16, ease);
        head.rotation.y = lerpVal(head.rotation.y, Math.sin(tAct * 1.4) * 0.34, ease);
      }
      if (lArm) {
        lArm.rotation.x = lerpVal(lArm.rotation.x, useLeftHand ? -0.22 + Math.sin(tAct * 1.2) * 0.08 : baseLeftArmX, ease);
        lArm.rotation.z = lerpVal(lArm.rotation.z, -0.1, ease);
      }
      if (rArm) {
        rArm.rotation.x = lerpVal(rArm.rotation.x, rightHandFree ? -0.22 + Math.sin(tAct * 1.2) * 0.08 : baseRightArmX + Math.cos(idlePhase * 0.75) * 0.035, ease);
        rArm.rotation.z = lerpVal(rArm.rotation.z, 0.1, ease);
      }
      if (lForearm) lForearm.rotation.x = lerpVal(lForearm.rotation.x, useLeftHand ? -0.35 : baseLeftForearmX, ease);
      if (rForearm) rForearm.rotation.x = lerpVal(rForearm.rotation.x, rightHandFree ? -0.35 : baseRightForearmX, ease);
    } else if (s.shopperState === 'grab') {
      if (lLeg) lLeg.rotation.x = lerpVal(lLeg.rotation.x, 0, ease);
      if (rLeg) rLeg.rotation.x = lerpVal(rLeg.rotation.x, 0, ease);
      if (lKnee) lKnee.rotation.x = lerpVal(lKnee.rotation.x, 0, ease);
      if (rKnee) rKnee.rotation.x = lerpVal(rKnee.rotation.x, 0, ease);

      if (hasBasket) {
        // Basket in left hand, right hand free: reach -> inspect -> drop item into basket -> rest
        if (tAct < 0.85) {
          body.position.y = lerpVal(body.position.y, baseBodyY, ease);
          body.rotation.x = lerpVal(body.rotation.x, 0.1, ease);
          if (head) {
            head.rotation.x = lerpVal(head.rotation.x, 0.04, ease);
            head.rotation.y = lerpVal(head.rotation.y, 0, ease);
          }
          if (rArm) {
            rArm.rotation.x = lerpVal(rArm.rotation.x, -1.15, ease);
            rArm.rotation.z = lerpVal(rArm.rotation.z, 0.06, ease);
          }
          if (rForearm) rForearm.rotation.x = lerpVal(rForearm.rotation.x, -0.22, ease);
          if (lArm) {
            lArm.rotation.x = lerpVal(lArm.rotation.x, baseLeftArmX, ease);
            lArm.rotation.z = lerpVal(lArm.rotation.z, -0.1, ease);
          }
          if (lForearm) lForearm.rotation.x = lerpVal(lForearm.rotation.x, baseLeftForearmX, ease);
          if (heldItem) {
            heldItem.visible = false;
            heldItem.scale.set(1, 1, 1);
          }
        } else if (tAct < 2.05) {
          body.position.y = lerpVal(body.position.y, baseBodyY, ease);
          body.rotation.x = lerpVal(body.rotation.x, 0.03, ease);
          if (head) {
            head.rotation.x = lerpVal(head.rotation.x, 0.22, ease);
            head.rotation.y = lerpVal(head.rotation.y, 0.06, ease);
          }
          if (rArm) {
            rArm.rotation.x = lerpVal(rArm.rotation.x, -0.45, ease);
            rArm.rotation.z = lerpVal(rArm.rotation.z, -0.1, ease);
          }
          if (rForearm) rForearm.rotation.x = lerpVal(rForearm.rotation.x, -1.12, ease);
          if (lArm) {
            lArm.rotation.x = lerpVal(lArm.rotation.x, baseLeftArmX, ease);
            lArm.rotation.z = lerpVal(lArm.rotation.z, -0.1, ease);
          }
          if (lForearm) lForearm.rotation.x = lerpVal(lForearm.rotation.x, baseLeftForearmX, ease);
          if (heldItem) {
            heldItem.visible = true;
            heldItem.scale.set(1, 1, 1);
          }
        } else if (tAct < 3.25) {
          body.position.y = lerpVal(body.position.y, baseBodyY, ease);
          body.rotation.x = lerpVal(body.rotation.x, 0.06, ease);
          if (head) {
            head.rotation.x = lerpVal(head.rotation.x, 0.24, ease);
            head.rotation.y = lerpVal(head.rotation.y, 0.28, ease);
          }
          if (lArm) {
            lArm.rotation.x = lerpVal(lArm.rotation.x, -0.42, ease);
            lArm.rotation.z = lerpVal(lArm.rotation.z, 0.14, ease);
          }
          if (lForearm) lForearm.rotation.x = lerpVal(lForearm.rotation.x, -0.58, ease);
          if (rArm) {
            rArm.rotation.x = lerpVal(rArm.rotation.x, -0.46, ease);
            rArm.rotation.z = lerpVal(rArm.rotation.z, -0.52, ease);
          }
          if (rForearm) rForearm.rotation.x = lerpVal(rForearm.rotation.x, -0.68, ease);
          if (heldItem) {
            if (tAct < 2.55) {
              heldItem.visible = true;
              heldItem.scale.set(1, 1, 1);
            } else {
              const drop = Math.min(1, (tAct - 2.55) / 0.4);
              const sDrop = 1 - drop * 0.8;
              heldItem.visible = drop < 1;
              heldItem.scale.set(sDrop, sDrop, sDrop);
            }
          }
          if (basketAddedItem && tAct >= 2.85) basketAddedItem.visible = true;
        } else {
          body.position.y = lerpVal(body.position.y, baseBodyY, ease);
          body.rotation.x = lerpVal(body.rotation.x, 0, ease);
          if (head) {
            head.rotation.x = lerpVal(head.rotation.x, baseHeadX, ease);
            head.rotation.y = lerpVal(head.rotation.y, baseHeadY, ease);
          }
          if (rArm) {
            rArm.rotation.x = lerpVal(rArm.rotation.x, baseRightArmX, ease);
            rArm.rotation.z = lerpVal(rArm.rotation.z, 0.1, ease);
          }
          if (rForearm) rForearm.rotation.x = lerpVal(rForearm.rotation.x, baseRightForearmX, ease);
          if (lArm) {
            lArm.rotation.x = lerpVal(lArm.rotation.x, baseLeftArmX, ease);
            lArm.rotation.z = lerpVal(lArm.rotation.z, -0.1, ease);
          }
          if (lForearm) lForearm.rotation.x = lerpVal(lForearm.rotation.x, baseLeftForearmX, ease);
          if (heldItem) {
            heldItem.visible = false;
            heldItem.scale.set(1, 1, 1);
          }
        }
      } else if (tAct < 0.85) {
        // Reach empty active hand to shelf
        body.position.y = lerpVal(body.position.y, baseBodyY, ease);
        body.rotation.x = lerpVal(body.rotation.x, 0.1, ease);
        if (head) {
          head.rotation.x = lerpVal(head.rotation.x, 0.04, ease);
          head.rotation.y = lerpVal(head.rotation.y, 0, ease);
        }
        if (activeArm) {
          activeArm.rotation.x = lerpVal(activeArm.rotation.x, -1.15, ease);
          activeArm.rotation.z = lerpVal(activeArm.rotation.z, 0.06 * sideSign, ease);
        }
        if (activeForearm) activeForearm.rotation.x = lerpVal(activeForearm.rotation.x, -0.22, ease);
        if (offArm) {
          offArm.rotation.x = lerpVal(offArm.rotation.x, offBaseArmX, ease);
          offArm.rotation.z = lerpVal(offArm.rotation.z, -0.1 * sideSign, ease);
        }
        if (offForearm) offForearm.rotation.x = lerpVal(offForearm.rotation.x, offBaseForearmX, ease);
        if (heldItem) {
          heldItem.visible = false;
          heldItem.scale.set(1, 1, 1);
        }
      } else if (tAct < 2.25) {
        // Take item off shelf -> item appears on hand -> bring close to inspect
        body.position.y = lerpVal(body.position.y, baseBodyY, ease);
        body.rotation.x = lerpVal(body.rotation.x, 0.03, ease);
        if (head) {
          head.rotation.x = lerpVal(head.rotation.x, 0.22, ease);
          head.rotation.y = lerpVal(head.rotation.y, 0.06 * sideSign, ease);
        }
        if (activeArm) {
          activeArm.rotation.x = lerpVal(activeArm.rotation.x, -0.42, ease);
          activeArm.rotation.z = lerpVal(activeArm.rotation.z, -0.12 * sideSign, ease);
        }
        if (activeForearm) activeForearm.rotation.x = lerpVal(activeForearm.rotation.x, -1.15, ease);
        if (offArm) {
          offArm.rotation.x = lerpVal(offArm.rotation.x, bothHandsFree ? -0.32 : offBaseArmX, ease);
          offArm.rotation.z = lerpVal(offArm.rotation.z, (bothHandsFree ? 0.06 : -0.1) * sideSign, ease);
        }
        if (offForearm) offForearm.rotation.x = lerpVal(offForearm.rotation.x, bothHandsFree ? -0.74 : offBaseForearmX, ease);
        if (heldItem) {
          heldItem.visible = true;
          heldItem.scale.set(1, 1, 1);
        }
      } else if (tAct < 3.25) {
        // Reach arm back out to place item back onto shelf -> hand empties at 3.05s
        body.position.y = lerpVal(body.position.y, baseBodyY, ease);
        body.rotation.x = lerpVal(body.rotation.x, 0.09, ease);
        if (head) {
          head.rotation.x = lerpVal(head.rotation.x, 0.06, ease);
          head.rotation.y = lerpVal(head.rotation.y, 0, ease);
        }
        if (activeArm) {
          activeArm.rotation.x = lerpVal(activeArm.rotation.x, -1.12, ease);
          activeArm.rotation.z = lerpVal(activeArm.rotation.z, 0.06 * sideSign, ease);
        }
        if (activeForearm) activeForearm.rotation.x = lerpVal(activeForearm.rotation.x, -0.24, ease);
        if (offArm) {
          offArm.rotation.x = lerpVal(offArm.rotation.x, offBaseArmX, ease);
          offArm.rotation.z = lerpVal(offArm.rotation.z, -0.1 * sideSign, ease);
        }
        if (offForearm) offForearm.rotation.x = lerpVal(offForearm.rotation.x, offBaseForearmX, ease);
        if (heldItem) {
          heldItem.visible = tAct < 3.05;
          heldItem.scale.set(1, 1, 1);
        }
      } else {
        // Empty hand returns naturally to side
        body.position.y = lerpVal(body.position.y, baseBodyY, ease);
        body.rotation.x = lerpVal(body.rotation.x, 0, ease);
        if (head) {
          head.rotation.x = lerpVal(head.rotation.x, baseHeadX, ease);
          head.rotation.y = lerpVal(head.rotation.y, 0, ease);
        }
        if (activeArm) {
          activeArm.rotation.x = lerpVal(activeArm.rotation.x, activeBaseArmX, ease);
          activeArm.rotation.z = lerpVal(activeArm.rotation.z, 0.1 * sideSign, ease);
        }
        if (activeForearm) activeForearm.rotation.x = lerpVal(activeForearm.rotation.x, activeBaseForearmX, ease);
        if (offArm) {
          offArm.rotation.x = lerpVal(offArm.rotation.x, offBaseArmX, ease);
          offArm.rotation.z = lerpVal(offArm.rotation.z, -0.1 * sideSign, ease);
        }
        if (offForearm) offForearm.rotation.x = lerpVal(offForearm.rotation.x, offBaseForearmX, ease);
        if (heldItem) {
          heldItem.visible = false;
          heldItem.scale.set(1, 1, 1);
        }
      }
    } else {
      // 'steal': bend knees gently & crouch at hip pivot -> glance left/right -> snatch -> tuck into pocket/tote bag
      if (lLeg) lLeg.rotation.x = lerpVal(lLeg.rotation.x, -0.2, ease);
      if (rLeg) rLeg.rotation.x = lerpVal(rLeg.rotation.x, -0.2, ease);
      if (lKnee) lKnee.rotation.x = lerpVal(lKnee.rotation.x, 0.38, ease);
      if (rKnee) rKnee.rotation.x = lerpVal(rKnee.rotation.x, 0.38, ease);

      if (tAct < 1.05) {
        body.position.y = lerpVal(body.position.y, baseBodyY - 0.03, ease);
        body.rotation.x = lerpVal(body.rotation.x, 0.12, ease);
        if (head) {
          head.rotation.x = lerpVal(head.rotation.x, -0.04, ease);
          head.rotation.y = lerpVal(head.rotation.y, Math.sin(tAct * 5.2) * 0.68, delta * 12);
        }
        if (activeArm) {
          activeArm.rotation.x = lerpVal(activeArm.rotation.x, -0.25, ease);
          activeArm.rotation.z = lerpVal(activeArm.rotation.z, 0.05 * sideSign, ease);
        }
        if (activeForearm) activeForearm.rotation.x = lerpVal(activeForearm.rotation.x, -0.35, ease);
        if (offArm) {
          offArm.rotation.x = lerpVal(offArm.rotation.x, bothHandsFree ? -0.22 : offBaseArmX, ease);
          offArm.rotation.z = lerpVal(offArm.rotation.z, (bothHandsFree ? -0.04 : -0.1) * sideSign, ease);
        }
        if (offForearm) offForearm.rotation.x = lerpVal(offForearm.rotation.x, bothHandsFree ? -0.35 : offBaseForearmX, ease);
        if (heldItem) {
          heldItem.visible = false;
          heldItem.scale.set(1, 1, 1);
        }
      } else if (tAct < 1.85) {
        body.position.y = lerpVal(body.position.y, baseBodyY - 0.025, ease);
        body.rotation.x = lerpVal(body.rotation.x, 0.12, ease);
        if (head) {
          head.rotation.x = lerpVal(head.rotation.x, 0.12, ease);
          head.rotation.y = lerpVal(head.rotation.y, 0.1 * sideSign, ease);
        }
        if (activeArm) {
          activeArm.rotation.x = lerpVal(activeArm.rotation.x, -1.18, delta * 14);
          activeArm.rotation.z = lerpVal(activeArm.rotation.z, 0.05 * sideSign, ease);
        }
        if (activeForearm) activeForearm.rotation.x = lerpVal(activeForearm.rotation.x, -0.18, delta * 14);
        if (offArm) {
          offArm.rotation.x = lerpVal(offArm.rotation.x, bothHandsFree ? -0.22 : offBaseArmX, ease);
          offArm.rotation.z = lerpVal(offArm.rotation.z, (bothHandsFree ? -0.04 : -0.1) * sideSign, ease);
        }
        if (offForearm) offForearm.rotation.x = lerpVal(offForearm.rotation.x, bothHandsFree ? -0.35 : offBaseForearmX, ease);
        if (heldItem) {
          heldItem.visible = tAct >= 1.45;
          heldItem.scale.set(1, 1, 1);
        }
      } else if (tAct < 2.55) {
        // Bring snatched item flush to pocket opening / tote bag opening
        body.position.y = lerpVal(body.position.y, baseBodyY - 0.045, ease);
        body.rotation.x = lerpVal(body.rotation.x, 0.16, ease);
        if (head) {
          head.rotation.x = lerpVal(head.rotation.x, 0.18, ease);
          head.rotation.y = lerpVal(head.rotation.y, 0.45 * sideSign, delta * 10);
        }
        if (hasToteBag && !useLeftHand) {
          if (rArm) {
            rArm.rotation.x = lerpVal(rArm.rotation.x, 0.08, delta * 12);
            rArm.rotation.z = lerpVal(rArm.rotation.z, 0.14, delta * 12);
          }
          if (rForearm) rForearm.rotation.x = lerpVal(rForearm.rotation.x, -0.24, delta * 12);
        } else {
          if (activeArm) {
            activeArm.rotation.x = lerpVal(activeArm.rotation.x, 0.22, delta * 12);
            activeArm.rotation.z = lerpVal(activeArm.rotation.z, -0.16 * sideSign, delta * 12);
          }
          if (activeForearm) activeForearm.rotation.x = lerpVal(activeForearm.rotation.x, -0.74, delta * 12);
        }
        if (offArm) {
          offArm.rotation.x = lerpVal(offArm.rotation.x, bothHandsFree ? 0.12 : offBaseArmX, ease);
          offArm.rotation.z = lerpVal(offArm.rotation.z, (bothHandsFree ? 0.16 : -0.1) * sideSign, ease);
        }
        if (offForearm) offForearm.rotation.x = lerpVal(offForearm.rotation.x, bothHandsFree ? -0.68 : offBaseForearmX, ease);
        if (heldItem) {
          heldItem.visible = true;
          heldItem.scale.set(1, 1, 1);
        }
      } else if (tAct < 3.45) {
        // Slide hand down into pocket/bag and transfer item smoothly into stashedItem
        body.position.y = lerpVal(body.position.y, baseBodyY - 0.045, ease);
        body.rotation.x = lerpVal(body.rotation.x, 0.16, ease);
        if (head) {
          head.rotation.x = lerpVal(head.rotation.x, 0.08, ease);
          head.rotation.y = lerpVal(head.rotation.y, tAct > 2.95 ? -0.72 : 0.68, delta * 10);
        }
        if (hasToteBag && !useLeftHand) {
          if (rArm) {
            rArm.rotation.x = lerpVal(rArm.rotation.x, 0.02, delta * 12);
            rArm.rotation.z = lerpVal(rArm.rotation.z, 0.08, delta * 12);
          }
          if (rForearm) rForearm.rotation.x = lerpVal(rForearm.rotation.x, -0.1, delta * 12);
        } else {
          if (activeArm) {
            activeArm.rotation.x = lerpVal(activeArm.rotation.x, 0.08, delta * 12);
            activeArm.rotation.z = lerpVal(activeArm.rotation.z, -0.2 * sideSign, delta * 12);
          }
          if (activeForearm) activeForearm.rotation.x = lerpVal(activeForearm.rotation.x, -0.44, delta * 12);
        }
        if (offArm) {
          offArm.rotation.x = lerpVal(offArm.rotation.x, bothHandsFree ? 0.12 : offBaseArmX, ease);
          offArm.rotation.z = lerpVal(offArm.rotation.z, (bothHandsFree ? 0.16 : -0.1) * sideSign, ease);
        }
        if (offForearm) offForearm.rotation.x = lerpVal(offForearm.rotation.x, bothHandsFree ? -0.68 : offBaseForearmX, ease);
        if (heldItem) {
          const tuck = Math.min(1, Math.max(0, (tAct - 2.55) / 0.45));
          const sItem = 1 - tuck * 0.85;
          heldItem.visible = tuck < 1;
          heldItem.scale.set(sItem, sItem, sItem);
        }
      } else {
        body.position.y = lerpVal(body.position.y, baseBodyY - 0.015, ease);
        body.rotation.x = lerpVal(body.rotation.x, 0.06, ease);
        if (head) {
          head.rotation.x = lerpVal(head.rotation.x, baseHeadX, ease);
          head.rotation.y = lerpVal(head.rotation.y, (variation % 2 === 0 ? 1 : -1) * 0.55, ease);
        }
        if (activeArm) {
          activeArm.rotation.x = lerpVal(activeArm.rotation.x, activeBaseArmX, ease);
          activeArm.rotation.z = lerpVal(activeArm.rotation.z, 0.1 * sideSign, ease);
        }
        if (activeForearm) activeForearm.rotation.x = lerpVal(activeForearm.rotation.x, activeBaseForearmX, ease);
        if (offArm) {
          offArm.rotation.x = lerpVal(offArm.rotation.x, offBaseArmX, ease);
          offArm.rotation.z = lerpVal(offArm.rotation.z, -0.1 * sideSign, ease);
        }
        if (offForearm) offForearm.rotation.x = lerpVal(offForearm.rotation.x, offBaseForearmX, ease);
        if (heldItem) {
          heldItem.visible = false;
          heldItem.scale.set(1, 1, 1);
        }
      }
    }
  });

  return null;
}

export function personShirtColor(person: Person, obstacles?: Obstacle[], selected = false): string {
  if (selected) return '#b68552';
  const isStaff = isCashierPerson(person, obstacles);
  if (isStaff) return '#4b6c61';
  const variation = Array.from(person.id).reduce((sum, letter, idx) => sum + letter.charCodeAt(0) * (idx + 1), 0);
  return SHIRT_COLORS[variation % SHIRT_COLORS.length];
}

const PersonProceduralModel3D = memo(function PersonProceduralModel3D({
  person,
  obstacles,
  layout,
  animate = false,
  shadowTex = null,
  hideShadow = false,
  selected,
  onSelect,
}: {
  person: Person;
  obstacles?: Obstacle[];
  layout?: Layout;
  animate?: boolean;
  shadowTex?: Texture | null;
  hideShadow?: boolean;
  selected: boolean;
  onSelect: (selection: Selection) => void;
}) {
  const variation = Array.from(person.id).reduce((sum, letter, idx) => sum + letter.charCodeAt(0) * (idx + 1), 0);
  const isStaff = isCashierPerson(person, obstacles);
  const seat = useMemo(() => findNearbySeat(person, obstacles, layout), [person, obstacles, layout]);
  const posYaw = useMemo(() => (isStaff ? findNearestPosYaw(person, obstacles) : null), [isStaff, person, obstacles]);
  const seated = Boolean(seat);
  const baseX = seat ? seat.x : person.x;
  const baseZ = seat ? seat.y : person.y;
  const baseYaw = seat ? seat.yaw : posYaw ?? ((variation % 7) - 3) * 0.24;
  const hipDrop = seat ? seat.seatY + 0.085 - 0.855 : 0;
  const baseBodyY = 0.855 + hipDrop;

  const shirt = selected ? '#b68552' : isStaff ? '#4b6c61' : SHIRT_COLORS[variation % SHIRT_COLORS.length];
  const pants = isStaff ? '#37413d' : PANT_COLORS[variation % PANT_COLORS.length];
  const skin = SKIN_TONES[variation % SKIN_TONES.length];
  const hair = HAIR_COLORS[(variation >> 1) % HAIR_COLORS.length];
  const shoe = SHOE_COLORS[variation % SHOE_COLORS.length];
  const pose = isStaff ? 0 : variation % 4;
  const leftHandFree = !isStaff && !seated && (pose === 0 || pose === 2);
  const rightHandFree = !isStaff && !seated && (pose === 0 || pose === 1);
  const hasBasket = !isStaff && !seated && pose === 1;
  const bothHandsFree = leftHandFree && rightHandFree;

  const hasBackpack = !isStaff && !seated && variation % 4 === 0;
  const hasToteBag = !isStaff && !seated && !hasBackpack && variation % 4 === 2;
  const hasGlasses = variation % 5 === 3;
  const hasCasualCap = !isStaff && variation % 6 === 1;
  const hasHoodie = !isStaff && variation % 3 === 1;

  const skinMat = getSharedStandardMaterial({ color: skin, roughness: 0.85 });
  const shirtMat = getSharedStandardMaterial({ color: shirt, roughness: 0.88 });
  const pantsMat = getSharedStandardMaterial({ color: pants, roughness: 0.92 });
  const hairMat = getSharedStandardMaterial({ color: hair, roughness: 0.9 });
  const shoeMat = getSharedStandardMaterial({ color: shoe, roughness: 0.74 });

  const rootRef = useRef<Group>(null);
  const bodyRef = useRef<Group>(null);
  const headRef = useRef<Group>(null);
  const leftArmRef = useRef<Group>(null);
  const rightArmRef = useRef<Group>(null);
  const leftForearmRef = useRef<Group>(null);
  const rightForearmRef = useRef<Group>(null);
  const heldItemRef = useRef<Group>(null);
  const basketAddedItemRef = useRef<Group>(null);
  const leftLegRef = useRef<Group>(null);
  const rightLegRef = useRef<Group>(null);
  const leftKneeRef = useRef<Group>(null);
  const rightKneeRef = useRef<Group>(null);

  const leftArmX = seated ? -0.35 : pose === 1 ? -0.18 : pose === 3 ? -0.12 : 0.06;
  const rightArmX = seated ? -0.42 : pose === 0 ? -0.52 : pose === 2 ? -0.28 : pose === 3 ? -0.36 : 0.06;
  const leftForearmX = seated ? -0.68 : pose === 1 ? -0.35 : pose === 3 ? -0.25 : -0.15;
  const rightForearmX = seated ? -0.72 : pose === 0 ? -0.55 : pose === 2 ? -0.78 : pose === 3 ? -0.68 : -0.12;
  const hipY = seated ? seat!.seatY + 0.085 : 0.84;

  useEffect(() => {
    if (animate) return;
    if (rootRef.current) {
      rootRef.current.position.set(baseX, 0, baseZ);
      rootRef.current.rotation.y = baseYaw;
    }
    if (bodyRef.current) {
      bodyRef.current.position.y = baseBodyY;
      bodyRef.current.rotation.x = 0;
    }
    if (headRef.current) {
      headRef.current.rotation.x = seated ? 0.04 : pose === 0 ? -0.04 : pose === 2 ? 0.14 : 0.02;
      headRef.current.rotation.y = seated ? 0 : pose === 0 ? 0.15 : -0.08;
    }
    if (leftArmRef.current) {
      leftArmRef.current.rotation.x = leftArmX;
      leftArmRef.current.rotation.z = -0.1;
    }
    if (rightArmRef.current) {
      rightArmRef.current.rotation.x = rightArmX;
      rightArmRef.current.rotation.z = 0.1;
    }
    if (leftForearmRef.current) leftForearmRef.current.rotation.x = leftForearmX;
    if (rightForearmRef.current) rightForearmRef.current.rotation.x = rightForearmX;
    if (heldItemRef.current) {
      heldItemRef.current.visible = false;
      heldItemRef.current.scale.set(1, 1, 1);
    }
    if (basketAddedItemRef.current) basketAddedItemRef.current.visible = false;
    if (!seated) {
      if (leftLegRef.current) leftLegRef.current.rotation.x = 0;
      if (rightLegRef.current) rightLegRef.current.rotation.x = 0;
      if (leftKneeRef.current) leftKneeRef.current.rotation.x = 0;
      if (rightKneeRef.current) rightKneeRef.current.rotation.x = 0;
    }
  }, [animate, baseX, baseZ, baseYaw, baseBodyY, seated, pose, leftArmX, rightArmX, leftForearmX, rightForearmX]);

  return (
    <group
      ref={rootRef}
      position={[baseX, 0, baseZ]}
      rotation={[0, baseYaw, 0]}
      onClick={event => {
        if (event.delta > 5) return;
        event.stopPropagation();
        onSelect({ kind: 'person', id: person.id });
      }}
    >
      {animate && (
        <PersonAnimator
          personId={person.id}
          baseX={baseX}
          baseZ={baseZ}
          baseYaw={baseYaw}
          baseBodyY={baseBodyY}
          seated={seated}
          isStaff={isStaff}
          selected={selected}
          pose={pose}
          leftHandFree={leftHandFree}
          rightHandFree={rightHandFree}
          bothHandsFree={bothHandsFree}
          hasBasket={hasBasket}
          hasToteBag={hasToteBag}
          layout={layout}
          rootRef={rootRef}
          bodyRef={bodyRef}
          headRef={headRef}
          leftArmRef={leftArmRef}
          rightArmRef={rightArmRef}
          leftForearmRef={leftForearmRef}
          rightForearmRef={rightForearmRef}
          heldItemRef={heldItemRef}
          basketAddedItemRef={basketAddedItemRef}
          leftLegRef={leftLegRef}
          rightLegRef={rightLegRef}
          leftKneeRef={leftKneeRef}
          rightKneeRef={rightKneeRef}
        />
      )}
      {/* Ground subtle feathered contact shadow */}
      {!hideShadow && !seated && <mesh
        geometry={UNIT_PLANE}
        material={getSharedBasicMaterial({
          map: shadowTex ?? undefined,
          color: shadowTex ? '#ffffff' : '#2f352e',
          transparent: true,
          opacity: shadowTex ? 0.92 : 0.16,
          depthWrite: false,
        })}
        position={[0, 0.004, 0]}
        rotation={[-Math.PI / 2, 0, 0]}
        scale={[0.58, 0.58, 1]}
        raycast={() => {}}
      />}

      {/* Upper body pivoted at the hips/waist (y = 0.855 standing, drops cleanly onto cushion when seated) */}
      <group ref={bodyRef} position={[0, baseBodyY, 0]}>
        {/* Head & realistic facial features (~1.58 m standing eye line -> +0.71 above hips) */}
        <group ref={headRef} position={[0, 0.71, 0]} rotation={[seated ? 0.04 : pose === 0 ? -0.04 : pose === 2 ? 0.14 : 0.02, seated ? 0 : pose === 0 ? 0.15 : -0.08, 0]}>
          <mesh geometry={UNIT_SPHERE} material={skinMat} scale={[0.09568, 0.11648, 0.09984]} castShadow />
          {/* Hair crown + varied haircuts (tucked cleanly inside cap when wearing one) */}
          <mesh
            geometry={UNIT_SPHERE}
            material={hairMat}
            position={[0, (isStaff || hasCasualCap) ? 0.036 : 0.044, (isStaff || hasCasualCap) ? -0.005 : -0.014]}
            scale={(isStaff || hasCasualCap) ? [0.09844, 0.06848, 0.09951] : [0.10593, 0.07704, 0.11021]}
            castShadow
          />
          {!isStaff && !hasCasualCap && variation % 2 === 1 && (
            <mesh geometry={UNIT_SPHERE} material={hairMat} position={[0, 0.012, -0.114]} scale={[0.04232, 0.04232, 0.0391]} castShadow />
          )}
          {(isStaff || hasCasualCap) && (
            <group position={[0, 0.045, -0.004]}>
              <mesh material={getSharedStandardMaterial({ color: isStaff ? '#2e4840' : '#4a5568', roughness: 0.76 })} scale={[1.05, 0.76, 1.1]} castShadow>
                <sphereGeometry args={[0.109, 12, 8, 0, Math.PI * 2, 0, Math.PI * 0.58]} />
              </mesh>
              <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: isStaff ? '#263d36' : '#3a4454', roughness: 0.72 })} position={[0, 0.002, 0.122]} rotation={[0.14, 0, 0]} scale={[0.18, 0.012, 0.14]} castShadow />
            </group>
          )}
          {/* Ears, nose bridge, eyebrows, eyes & subtle mouth */}
          {[-1, 1].map((side) => (
            <mesh key={`ear-${side}`} geometry={UNIT_SPHERE} material={skinMat} position={[side * 0.094, -0.005, -0.005]} scale={[0.00945, 0.0168, 0.01365]} />
          ))}
          <mesh geometry={UNIT_SPHERE} material={skinMat} position={[0, -0.008, 0.098]} scale={[0.0093, 0.0162, 0.01125]} />
          {[-1, 1].map((side) => (
            <group key={`face-${side}`}>
              <mesh geometry={UNIT_SPHERE} material={getSharedStandardMaterial({ color: '#2f332e', roughness: 0.45 })} position={[side * 0.032, 0.012, 0.092]} scale={[0.0065, 0.0065, 0.0065]} />
              <mesh geometry={UNIT_BOX} material={hairMat} position={[side * 0.032, 0.026, 0.093]} scale={[0.022, 0.005, 0.006]} />
            </group>
          ))}
          {hasGlasses && (
            <group position={[0, 0.012, 0.099]}>
              {[-1, 1].map((side) => (
                <mesh key={`gl-${side}`} geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#252c2b', roughness: 0.25, metalness: 0.6 })} position={[side * 0.032, 0, 0]} scale={[0.038, 0.024, 0.006]} />
              ))}
              <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#252c2b', roughness: 0.25, metalness: 0.6 })} scale={[0.024, 0.005, 0.006]} />
            </group>
          )}
        </group>

        {/* Neck & Collar / Hoodie Hood */}
        <mesh position={[0, 0.565, 0]} material={skinMat} castShadow>
          <cylinderGeometry args={[0.045, 0.056, 0.09, 10]} />
        </mesh>
        <mesh position={[0, 0.52, 0]} material={shirtMat} castShadow>
          <cylinderGeometry args={[0.072, 0.088, 0.032, 10]} />
        </mesh>
        {hasHoodie && (
          <mesh geometry={UNIT_SPHERE} material={shirtMat} position={[0, 0.53, -0.078]} rotation={[0.35, 0, 0]} scale={[0.1012, 0.0598, 0.0782]} castShadow />
        )}

        {/* Contoured Torso, Shoulders & Staff Apron / Backpack / Tote */}
        <mesh position={[0, 0.3, 0]} scale={[1.04, 1, 0.64]} material={shirtMat} castShadow>
          <cylinderGeometry args={[0.175, 0.142, 0.45, 12]} />
        </mesh>
        {[-1, 1].map((side) => (
          <mesh key={`sh-${side}`} geometry={UNIT_SPHERE} material={shirtMat} position={[side * 0.175, 0.48, 0]} scale={[0.0558, 0.0527, 0.04836]} castShadow />
        ))}
        {isStaff && (
          <group>
            {/* Store apron bib, waist pocket, pen & brass name badge */}
            <mesh position={[0, 0.275, 0.044]} scale={[0.92, 1, 0.56]} castShadow>
              <cylinderGeometry args={[0.132, 0.146, 0.43, 12, 1, false, -Math.PI * 0.46, Math.PI * 0.92]} />
              <meshStandardMaterial color="#2b453d" roughness={0.86} />
            </mesh>
            <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#223831', roughness: 0.85 })} position={[0, 0.115, 0.114]} scale={[0.16, 0.11, 0.014]} castShadow />
            <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#efe8d5', roughness: 0.5 })} position={[0.068, 0.385, 0.105]} scale={[0.056, 0.032, 0.008]} castShadow />
          </group>
        )}
        {hasBackpack && (
          <group position={[0, 0.305, -0.155]}>
            <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#43525b', roughness: 0.82 })} scale={[0.24, 0.31, 0.115]} castShadow />
            <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#344047', roughness: 0.78 })} position={[0, -0.05, -0.062]} scale={[0.19, 0.13, 0.032]} castShadow />
          </group>
        )}
        {hasToteBag && (
          <group position={[0.21, 0.095, 0.02]}>
            <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#dfd3b6', roughness: 0.85 })} scale={[0.085, 0.24, 0.22]} castShadow />
            <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#9c7e54', roughness: 0.75 })} position={[0, 0.19, 0]} scale={[0.018, 0.16, 0.11]} />
          </group>
        )}

        {/* Pelvis & Leather Belt */}
        <mesh position={[0, 0.065, 0]} scale={[1.02, 1, 0.66]} material={getSharedStandardMaterial({ color: '#363c38', roughness: 0.72 })} castShadow>
          <cylinderGeometry args={[0.145, 0.145, 0.035, 12]} />
        </mesh>
        <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#b99c6b', roughness: 0.32, metalness: 0.72 })} position={[0, 0.065, 0.098]} scale={[0.038, 0.026, 0.01]} />
        <mesh position={[0, 0, 0]} scale={[1, 1, 0.68]} material={pantsMat} castShadow>
          <cylinderGeometry args={[0.144, 0.132, 0.11, 12]} />
        </mesh>

        {/* Left Arm */}
        <group ref={leftArmRef} position={[-0.195, 0.475, 0]} rotation={[leftArmX, 0, -0.1]}>
          <mesh geometry={getSharedCapsuleGeometry(0.052, 0.14)} material={shirtMat} position={[0, -0.105, 0]} castShadow />
          <group ref={leftForearmRef} position={[0, -0.21, 0]} rotation={[leftForearmX, 0, 0.04]}>
            <mesh geometry={getSharedCapsuleGeometry(0.038, 0.15)} material={skinMat} position={[0, -0.095, 0]} castShadow />
            <mesh geometry={UNIT_SPHERE} material={skinMat} position={[0, -0.205, 0.01]} scale={[0.0285, 0.0437, 0.02204]} castShadow />
            {!rightHandFree && leftHandFree && (
              <group ref={heldItemRef} visible={false} position={[0, -0.215, 0.032]}>
                <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#e4b363', roughness: 0.55 })} scale={[0.055, 0.078, 0.042]} />
              </group>
            )}
            {pose === 1 && !isStaff && !seated && (
              <group position={[-0.03, -0.33, 0.04]}>
                <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#6e867c', roughness: 0.74 })} scale={[0.19, 0.17, 0.27]} castShadow />
                <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#4e635b', roughness: 0.62 })} position={[0, 0.09, 0]} scale={[0.205, 0.02, 0.285]} />
                <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#3c4b45', roughness: 0.58 })} position={[0, 0.125, 0]} scale={[0.018, 0.075, 0.14]} />
                <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#d98a4e', roughness: 0.7 })} position={[-0.04, 0.095, -0.04]} scale={[0.06, 0.065, 0.08]} castShadow />
                <mesh position={[0.04, 0.1, 0.04]} material={getSharedStandardMaterial({ color: '#7aa892', roughness: 0.35 })} castShadow>
                  <cylinderGeometry args={[0.022, 0.022, 0.095, 8]} />
                </mesh>
                <mesh position={[-0.01, 0.11, 0.07]} rotation={[0.35, 0.2, 0]} material={getSharedStandardMaterial({ color: '#d8a256', roughness: 0.6 })} castShadow>
                  <cylinderGeometry args={[0.018, 0.018, 0.14, 8]} />
                </mesh>
                <group ref={basketAddedItemRef} visible={false} position={[0.035, 0.105, -0.05]} rotation={[0.1, 0.25, 0]}>
                  <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#e4b363', roughness: 0.55 })} scale={[0.055, 0.072, 0.042]} />
                </group>
              </group>
            )}
            {pose === 3 && !isStaff && !seated && (
              <group position={[-0.02, -0.34, 0.02]}>
                <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#cfb284', roughness: 0.82 })} scale={[0.11, 0.23, 0.19]} castShadow />
                <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#9e7f52', roughness: 0.7 })} position={[0, 0.13, 0]} scale={[0.014, 0.055, 0.09]} />
              </group>
            )}
          </group>
        </group>

        {/* Right Arm */}
        <group ref={rightArmRef} position={[0.195, 0.475, 0]} rotation={[rightArmX, 0, 0.1]}>
          <mesh geometry={getSharedCapsuleGeometry(0.052, 0.14)} material={shirtMat} position={[0, -0.105, 0]} castShadow />
          <group ref={rightForearmRef} position={[0, -0.21, 0]} rotation={[rightForearmX, 0, -0.05]}>
            <mesh geometry={getSharedCapsuleGeometry(0.038, 0.15)} material={skinMat} position={[0, -0.095, 0]} castShadow />
            <mesh geometry={UNIT_SPHERE} material={skinMat} position={[0, -0.205, 0.01]} scale={[0.0285, 0.0437, 0.02204]} castShadow />
            {rightHandFree && (
              <group ref={heldItemRef} visible={false} position={[0, -0.215, 0.032]}>
                <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#e4b363', roughness: 0.55 })} scale={[0.055, 0.078, 0.042]} />
              </group>
            )}
            {pose === 2 && !isStaff && (
              <group position={[-0.01, -0.215, 0.03]} rotation={[0.4, 0, 0]}>
                <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#232a2c', roughness: 0.35 })} scale={[0.05, 0.092, 0.008]} />
                <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#cfe8f5', emissive: '#a8d8f0', emissiveIntensity: 0.45, roughness: 0.15 })} position={[0, 0, 0.005]} scale={[0.042, 0.08, 0.002]} />
              </group>
            )}
            {pose === 3 && !isStaff && (
              <group position={[0, -0.195, 0.04]} rotation={[0.7, 0, 0]}>
                <mesh material={getSharedStandardMaterial({ color: '#efeae0', roughness: 0.55 })} castShadow>
                  <cylinderGeometry args={[0.034, 0.025, 0.115, 10]} />
                </mesh>
                <mesh material={getSharedStandardMaterial({ color: '#b38c60', roughness: 0.78 })}>
                  <cylinderGeometry args={[0.033, 0.03, 0.045, 10]} />
                </mesh>
                <mesh material={getSharedStandardMaterial({ color: '#2e3532', roughness: 0.45 })} position={[0, 0.062, 0]}>
                  <cylinderGeometry args={[0.036, 0.036, 0.014, 10]} />
                </mesh>
              </group>
            )}
            {isStaff && (
              <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#2c3a37', roughness: 0.35 })} position={[0, -0.215, 0.045]} rotation={[0.3, 0, 0]} scale={[0.028, 0.04, 0.075]} />
            )}
          </group>
        </group>
      </group>

      {/* Articulated Legs (bent smoothly on seats when sitting, swinging from hips when walking) */}
      {[-1, 1].map((side) => {
        const legRef = side < 0 ? leftLegRef : rightLegRef;
        const kneeRef = side < 0 ? leftKneeRef : rightKneeRef;
        const hipRotX = seated ? -1.42 : 0;
        const hipRotY = seated ? side * 0.04 : 0;
        const kneeY = seated ? -0.39 : -0.42;
        const kneeRotX = seated ? 1.42 : 0;
        const legZ = seated ? 0.02 : side * (pose === 0 || pose === 3 ? 0.025 : 0.01);
        return (
          <group key={`leg-${side}`} ref={legRef} position={[side * (seated ? 0.088 : 0.082), hipY, legZ]} rotation={[hipRotX, hipRotY, 0]}>
            <mesh geometry={getSharedCapsuleGeometry(0.066, 0.25)} material={pantsMat} position={[0, -0.215, 0]} castShadow />
            <group ref={kneeRef} position={[0, kneeY, 0]} rotation={[kneeRotX, 0, 0]}>
              <mesh geometry={getSharedCapsuleGeometry(0.053, 0.24)} material={pantsMat} position={[0, -0.15, 0.006]} castShadow />
              <mesh geometry={getSharedCapsuleGeometry(0.05, 0.11)} material={shoeMat} position={[0, -0.368, 0.038]} rotation={[Math.PI / 2, 0, 0]} scale={[1, 1.15, 0.68]} castShadow />
              <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#ecebe2', roughness: 0.78 })} position={[0, -0.406, 0.038]} scale={[0.09604, 0.024, 0.2184]} />
            </group>
          </group>
        );
      })}
      {selected && (
        <mesh position={[0, 0.018, 0]} rotation={[-Math.PI / 2, 0, 0]} raycast={() => {}}>
          <ringGeometry args={[0.26, 0.31, 28]} />
          <meshBasicMaterial color="#b68552" />
        </mesh>
      )}
    </group>
  );
});

export const PersonModel3D = memo(function PersonModel3D(props: {
  person: Person;
  obstacles?: Obstacle[];
  layout?: Layout;
  animate?: boolean;
  shadowTex?: Texture | null;
  hideShadow?: boolean;
  selected: boolean;
  onSelect: (selection: Selection) => void;
}) {
  const variation = Array.from(props.person.id).reduce((sum, letter, idx) => sum + letter.charCodeAt(0) * (idx + 1), 0);
  const isStaff = isCashierPerson(props.person, props.obstacles);
  const glbUrl = isStaff ? GLB_PERSON_URLS.cashier : GLB_PERSON_URLS.shoppers[variation % GLB_PERSON_URLS.shoppers.length];
  const gltf = usePersonGlb(glbUrl);

  if (gltf) {
    return <PersonGlbModel3D gltf={gltf} {...props} />;
  }
  return <PersonProceduralModel3D {...props} />;
});

export const PersonProxy3D = memo(function PersonProxy3D({
  person,
  obstacles,
  selected,
  onSelect,
}: {
  person: Person;
  obstacles?: Obstacle[];
  selected: boolean;
  onSelect: (selection: Selection) => void;
}) {
  const variation = Array.from(person.id).reduce((sum, letter, idx) => sum + letter.charCodeAt(0) * (idx + 1), 0);
  const isStaff = isCashierPerson(person, obstacles);
  const shirt = personShirtColor(person, obstacles, selected);
  const pants = isStaff ? '#37413d' : PANT_COLORS[variation % PANT_COLORS.length];
  const skin = SKIN_TONES[variation % SKIN_TONES.length];
  return (
    <group
      position={[person.x, 0, person.y]}
      onClick={(event) => {
        if (event.delta > 5) return;
        event.stopPropagation();
        onSelect({ kind: 'person', id: person.id });
      }}
    >
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: pants, roughness: 0.92 })} position={[0, 0.44, 0]} scale={[0.24, 0.88, 0.16]} />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: shirt, roughness: 0.88 })} position={[0, 1.15, 0]} scale={[0.36, 0.54, 0.2]} />
      <mesh geometry={UNIT_SPHERE} material={getSharedStandardMaterial({ color: skin, roughness: 0.85 })} position={[0, 1.56, 0]} scale={[0.105, 0.12, 0.105]} />
    </group>
  );
});
