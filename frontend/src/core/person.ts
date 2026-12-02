import { pointInFloor, projectToSegment } from './footprint';
import type { Pt } from './geometry';
import type { Obstacle, Person } from '../types';
import { distToObs, round2 } from './geometry';

export const PERSON_FOOTPRINT_RADIUS = 0.28;
export const MAX_PEOPLE = 250;

export function isCashierPerson(person: Person, obstacles?: Obstacle[]): boolean {
  if (person.role === 'cashier') return true;
  if (person.role === 'shopper') return false;
  return (obstacles ?? []).some((o) => o.type === 'pos' && distToObs(person.x, person.y, o) <= 1.15);
}

export function findCashierSpot(
  roomW: number,
  roomH: number,
  obstacles: Obstacle[],
  people: Person[],
  floorPolygon?: Pt[]
): [number, number] | null {
  const posList = obstacles.filter((o) => o.type === 'pos');
  if (!posList.length) return null;

  const candidates: Array<[number, number]> = [];
  for (const pos of posList) {
    const cx = pos.x + pos.w / 2;
    const cy = pos.y + pos.h / 2;
    const rad = ((pos.angle || 0) * Math.PI) / 180;
    const cos = Math.cos(rad);
    const sin = Math.sin(rad);
    const halfW = pos.w / 2;
    const halfD = pos.h / 2;
    const localOffsets: Array<[number, number]> = [
      [0, -(halfD + 0.48)],
      [-halfW * 0.45, -(halfD + 0.48)],
      [halfW * 0.45, -(halfD + 0.48)],
      [0, halfD + 0.48],
      [-(halfW + 0.48), 0],
      [halfW + 0.48, 0],
      [0, -(halfD + 0.78)],
      [0, halfD + 0.78],
    ];
    for (const [lx, ly] of localOffsets) {
      candidates.push([
        round2(cx + lx * cos - ly * sin),
        round2(cy + lx * sin + ly * cos),
      ]);
    }
  }

  for (const [x, y] of candidates) {
    if (
      canPlacePerson(x, y, roomW, roomH, obstacles, floorPolygon) &&
      people.every((p) => Math.hypot(x - p.x, y - p.y) >= 0.55)
    ) {
      return [x, y];
    }
  }
  return null;
}

export function isSeatableFixture(obstacle: Obstacle): boolean {
  if (obstacle.fixture === 'chair') return true;
  return (
    obstacle.fixture === 'seating' &&
    (obstacle.elev <= 0.56 || /ghế chờ|waiting|bench/i.test(obstacle.label ?? ''))
  );
}

export function canPlacePerson(
  x: number,
  y: number,
  roomW: number,
  roomH: number,
  obstacles: Obstacle[],
  floorPolygon?: Pt[]
): boolean {
  if (!Number.isFinite(x) || !Number.isFinite(y)) return false;
  const radius = PERSON_FOOTPRINT_RADIUS;
  if (x < radius || y < radius || x > roomW - radius || y > roomH - radius) return false;
  if (floorPolygon && (!pointInFloor([x, y], floorPolygon) || floorPolygon.some((a, i) => projectToSegment([x, y], a, floorPolygon[(i + 1) % floorPolygon.length]).distance < radius))) return false;
  return obstacles.every((obstacle) =>
    obstacle.type === 'entrance' || isSeatableFixture(obstacle) || distToObs(x, y, obstacle) >= radius
  );
}
