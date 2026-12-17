import { describe, expect, it } from 'vitest';
import { PRESETS } from '../data/presets';
import { findStairLandingSpawn, isWalkablePoint, stepFirstPersonMovement, WALK_EYE_HEIGHT } from '../components/three/firstPersonNav';
import { layoutFloorCount, normalizeLayout } from './io';
import { aggregateFloorRiskMetrics, aggregateFloorScores, allocateCameraBudget, computeFloorOffsets, createNextFloorLayout, stairDirectionForFloor, type FloorState } from './floors';

describe('allocateCameraBudget', () => {
  it('splits 100 cameras proportionally by floor risk weights', () => {
    expect(allocateCameraBudget([60, 40], 100)).toEqual([60, 40]);
    expect(allocateCameraBudget([50, 30, 20], 100)).toEqual([50, 30, 20]);
  });

  it('guarantees exact budget conservation with Hamilton largest remainder', () => {
    const alloc = allocateCameraBudget([55, 31, 14], 100);
    expect(alloc).toHaveLength(3);
    expect(alloc.reduce((a, b) => a + b, 0)).toBe(100);
    expect(alloc[0]).toBeGreaterThan(alloc[1]);
    expect(alloc[1]).toBeGreaterThan(alloc[2]);
    expect(alloc.every((c) => c >= 1)).toBe(true);
  });

  it('respects manual overrides while redistributing remaining cameras proportionally', () => {
    const alloc = allocateCameraBudget([50, 30, 20], 100, { 0: 70 });
    expect(alloc).toEqual([70, 18, 12]);
    expect(alloc.reduce((a, b) => a + b, 0)).toBe(100);
  });

  it('handles small budgets below floor count cleanly', () => {
    const alloc = allocateCameraBudget([5, 3, 2], 2);
    expect(alloc.reduce((a, b) => a + b, 0)).toBe(2);
    expect(alloc.every((c) => c >= 0)).toBe(true);
  });
});

describe('createNextFloorLayout', () => {
  it('places aligned stairs on ground and upper floor, removes entrances, and adapts upper layout', () => {
    const base = structuredClone(PRESETS[0]);
    const { updatedBase, newFloor } = createNextFloorLayout(base, 2);

    const baseStairs = updatedBase.obstacles.find((o) => o.fixture === 'stairs');
    const upperStairs = newFloor.obstacles.find((o) => o.fixture === 'stairs');
    expect(baseStairs).toBeDefined();
    expect(upperStairs).toBeDefined();
    expect(upperStairs?.x).toBe(baseStairs?.x);
    expect(upperStairs?.y).toBe(baseStairs?.y);

    expect(newFloor.obstacles.some((o) => o.type === 'entrance')).toBe(false);
    expect(newFloor.name).toMatch(/· Tầng 2$/);
    expect(newFloor.people).toEqual([]);
    for (const obs of newFloor.obstacles) {
      expect(obs.x).toBeGreaterThanOrEqual(-0.01);
      expect(obs.y).toBeGreaterThanOrEqual(-0.01);
      expect(obs.x + obs.w).toBeLessThanOrEqual(newFloor.widthM + 0.01);
      expect(obs.y + obs.h).toBeLessThanOrEqual(newFloor.heightM + 0.01);
    }

    const third = createNextFloorLayout(updatedBase, 3).newFloor;
    expect(third.name).toMatch(/· Tầng 3$/);
    expect(third.name).not.toContain('Tầng 2');
  });
});

describe('computeFloorOffsets', () => {
  it('places floors non-overlapping in side-by-side / grid arrangement', () => {
    const base = structuredClone(PRESETS[0]);
    const makeFloor = (n: number): FloorState => ({
      id: `f-${n}`,
      name: `Tầng ${n}`,
      layout: base,
      people: [],
    });

    expect(computeFloorOffsets([makeFloor(1)])).toEqual([
      { floorIndex: 0, xM: 0, yM: 0, widthM: base.widthM, heightM: base.heightM },
    ]);

    const four = [makeFloor(1), makeFloor(2), makeFloor(3), makeFloor(4)];
    const offsets = computeFloorOffsets(four);
    expect(offsets).toHaveLength(4);
    for (let i = 0; i < offsets.length; i++) {
      for (let j = i + 1; j < offsets.length; j++) {
        const a = offsets[i];
        const b = offsets[j];
        const separatedX = a.xM + a.widthM <= b.xM || b.xM + b.widthM <= a.xM;
        const separatedY = a.yM + a.heightM <= b.yM || b.yM + b.heightM <= a.yM;
        expect(separatedX || separatedY).toBe(true);
      }
    }
  });
});

describe('multi-floor schema normalization', () => {
  it('normalizes floorCount and nested floors while computing layoutFloorCount cleanly', () => {
    const base = structuredClone(PRESETS[0]);
    expect(layoutFloorCount(base)).toBe(1);

    const withCount = normalizeLayout({ ...base, floorCount: 3 });
    expect(withCount.floorCount).toBe(3);
    expect(layoutFloorCount(withCount)).toBe(3);

    const { updatedBase, newFloor } = createNextFloorLayout(base, 2);
    const withFloors = normalizeLayout({ ...updatedBase, floors: [updatedBase, newFloor] });
    expect(withFloors.floors).toHaveLength(2);
    expect(withFloors.floorCount).toBe(2);
    expect(layoutFloorCount(withFloors)).toBe(2);
    expect(withFloors.floors?.[1]?.floors).toBeUndefined();
  });
});

describe('stair direction and 3D walk floor traversal', () => {
  it('assigns up on floor 1, down on top floor, and both on intermediate floors', () => {
    expect(stairDirectionForFloor(0, 1)).toBe('up');
    expect(stairDirectionForFloor(0, 2)).toBe('up');
    expect(stairDirectionForFloor(1, 2)).toBe('down');
    expect(stairDirectionForFloor(1, 3)).toBe('both');
    expect(stairDirectionForFloor(2, 3)).toBe('down');
  });

  it('walks upstairs to floor 2 and downstairs back to floor 1 on aligned stairs', () => {
    const preset2f = PRESETS.find((p) => (p.floors?.length ?? 0) >= 2)!;
    const f1 = preset2f.floors![0];
    const f2 = preset2f.floors![1];
    const stair = f1.obstacles.find((o) => o.fixture === 'stairs')!;
    const midZ = stair.y + stair.h / 2;

    // Facing +X (east) -> yaw = -Math.PI / 2 (since fwdX = -sin(yaw) = +1)
    const midStepUp = stepFirstPersonMovement({
      mode: 'walk',
      x: stair.x + stair.w * 0.45,
      y: WALK_EYE_HEIGHT,
      z: midZ,
      yaw: -Math.PI / 2,
      pitch: 0,
      forward: 1,
      strafe: 0,
      vertical: 0,
      sprint: false,
      dt: 0.05,
      layout: f1,
      stairDirection: 'up',
      wallHeight: f1.ceilingHeight ?? 3.6,
    });
    expect(midStepUp.y).toBeGreaterThan(WALK_EYE_HEIGHT + 0.5);
    expect(midStepUp.stairTransition).toBeUndefined();

    const topStepUp = stepFirstPersonMovement({
      mode: 'walk',
      x: stair.x + stair.w * 0.9,
      y: WALK_EYE_HEIGHT,
      z: midZ,
      yaw: -Math.PI / 2,
      pitch: 0,
      forward: 1,
      strafe: 0,
      vertical: 0,
      sprint: false,
      dt: 0.05,
      layout: f1,
      stairDirection: 'up',
      wallHeight: f1.ceilingHeight ?? 3.6,
    });
    expect(topStepUp.stairTransition).toBe('up');

    const arrivedF2 = findStairLandingSpawn(f2, 'below');
    expect(isWalkablePoint(arrivedF2.x, arrivedF2.z, f2)).toBe(true);

    // Facing -X (west) -> yaw = +Math.PI / 2 (since fwdX = -sin(yaw) = -1)
    const bottomStepDown = stepFirstPersonMovement({
      mode: 'walk',
      x: stair.x + stair.w * 0.08,
      y: WALK_EYE_HEIGHT,
      z: midZ,
      yaw: Math.PI / 2,
      pitch: 0,
      forward: 1,
      strafe: 0,
      vertical: 0,
      sprint: false,
      dt: 0.05,
      layout: f2,
      stairDirection: 'down',
      wallHeight: f2.ceilingHeight ?? 3.6,
    });
    expect(bottomStepDown.y).toBeLessThan(WALK_EYE_HEIGHT - 1.0);
    expect(bottomStepDown.stairTransition).toBe('down');

    const arrivedF1 = findStairLandingSpawn(f1, 'above');
    expect(isWalkablePoint(arrivedF1.x, arrivedF1.z, f1)).toBe(true);
  });

  it('prevents chain-teleporting on intermediate floors (stairDirection="both") in a 5-floor building', () => {
    const preset5f = PRESETS.find((p) => (p.floors?.length ?? 0) >= 5)!;
    const f1 = preset5f.floors![0];
    const f2 = preset5f.floors![1];
    const stair = f1.obstacles.find((o) => o.fixture === 'stairs')!;
    const wallH = f1.ceilingHeight ?? 3.6;
    const slabGap = 0.154;
    const rise = wallH + slabGap;
    const lanePlusZ = stair.y + stair.h * 0.75; // v >= 0 lane

    // Step reaches u = 0.90 climbing Floor 1 -> triggers 'up' to Floor 2
    const climbF1 = stepFirstPersonMovement({
      mode: 'walk',
      x: stair.x + stair.w * 0.9,
      y: WALK_EYE_HEIGHT,
      z: lanePlusZ,
      yaw: -Math.PI / 2,
      pitch: 0,
      forward: 1,
      strafe: 0,
      vertical: 0,
      sprint: false,
      dt: 0.05,
      layout: f1,
      stairDirection: 'up',
      wallHeight: wallH,
      upRise: rise,
    });
    expect(climbF1.stairTransition).toBe('up');

    // Immediately after switching to Floor 2 ('both'), continuous local Y is climbF1.y - rise (just below Floor 2 eye level).
    // Even with v >= 0, height awareness keeps player on the incoming top of the Floor 2 down-flight instead of jumping +3.3m or re-triggering 'up'.
    const arriveF2 = stepFirstPersonMovement({
      mode: 'walk',
      x: stair.x + stair.w * 0.9,
      y: climbF1.y - rise,
      z: lanePlusZ,
      yaw: -Math.PI / 2,
      pitch: 0,
      forward: 1,
      strafe: 0,
      vertical: 0,
      sprint: false,
      dt: 0.05,
      layout: f2,
      stairDirection: 'both',
      wallHeight: wallH,
      downDrop: rise,
      upRise: rise,
    });
    expect(arriveF2.stairTransition).toBeUndefined();
    expect(arriveF2.y).toBeCloseTo(WALK_EYE_HEIGHT - (1 - 0.9) * rise, 0);

    // Entering Floor 2 stair from the bottom while standing flat on Floor 2 climbs UP toward Floor 3 (does NOT trigger 'down')
    const enterUpFromF2 = stepFirstPersonMovement({
      mode: 'walk',
      x: stair.x + stair.w * 0.08,
      y: WALK_EYE_HEIGHT,
      z: stair.y + stair.h * 0.25,
      yaw: -Math.PI / 2,
      pitch: 0,
      forward: 1,
      strafe: 0,
      vertical: 0,
      sprint: false,
      dt: 0.05,
      layout: f2,
      stairDirection: 'both',
      wallHeight: wallH,
      downDrop: rise,
      upRise: rise,
    });
    expect(enterUpFromF2.stairTransition).toBeUndefined();
    expect(enterUpFromF2.y).toBeGreaterThan(WALK_EYE_HEIGHT);
  });
});

describe('multi-floor score and risk aggregation', () => {
  it('computes cell-weighted combined DORI scores across multiple floors', () => {
    const combined = aggregateFloorScores([
      {
        red: 100,
        yellow: 80,
        redCells: 60,
        yellowCells: 100,
        redMinPpm: 310,
        weighted: 1400.5,
        handCoverage: 90,
        handPriorityCells: 40,
        cams: 9,
        ms: 12.2,
      },
      {
        red: 75,
        yellow: 90,
        redCells: 20,
        yellowCells: 100,
        redMinPpm: 240,
        weighted: 920.3,
        handCoverage: 70,
        handPriorityCells: 40,
        cams: 8,
        ms: 9.8,
      },
    ]);
    // red = (100*60 + 75*20) / 80 = 93.8
    expect(combined.red).toBe(93.8);
    expect(combined.yellow).toBe(85);
    expect(combined.handCoverage).toBe(80);
    expect(combined.redMinPpm).toBe(240);
    expect(combined.weighted).toBe(2320.8);
    expect(combined.cams).toBe(17);
  });

  it('aggregates high-risk coverage and points to the floor containing uncovered high cells', () => {
    const f1Cells = [
      { r: 0, c: 0, cx: 0.5, cy: 0.5, w: 5 as const, solid: false, ppm: 300, dori: 'identification' as const },
      { r: 0, c: 1, cx: 1.5, cy: 0.5, w: 3 as const, solid: false, ppm: 150, dori: 'recognition' as const },
    ];
    const f2Cells = [
      { r: 2, c: 3, cx: 3.5, cy: 2.5, w: 5 as const, solid: false, ppm: 0, dori: 'blind' as const },
      { r: 1, c: 1, cx: 1.5, cy: 1.5, w: 1 as const, solid: false, ppm: 90, dori: 'observation' as const },
    ];
    const risk = aggregateFloorRiskMetrics([f1Cells, f2Cells]);
    expect(risk.highTotal).toBe(2);
    expect(risk.uncoveredHigh).toBe(1);
    expect(risk.highCoverage).toBe(50);
    expect(risk.firstUncovered).toEqual({ r: 2, c: 3 });
    expect(risk.firstUncoveredFloorIndex).toBe(1);
  });
});
