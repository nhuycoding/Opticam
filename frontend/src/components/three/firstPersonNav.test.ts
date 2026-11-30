import { describe, expect, it } from 'vitest';
import { Vector3 } from 'three';
import { PRESETS } from '../../data/presets';
import {
  findWalkSpawn,
  isWalkablePoint,
  resolveWalkMove,
  stepFirstPersonMovement,
  WALK_EYE_HEIGHT,
  yawPitchFromDirection,
} from './firstPersonNav';

describe('firstPersonNav', () => {
  it('spawns inside unobstructed store space away from shelves and walls', () => {
    for (const preset of PRESETS.slice(0, 8)) {
      const spawn = findWalkSpawn(preset);
      expect(spawn.y).toBe(WALK_EYE_HEIGHT);
      expect(isWalkablePoint(spawn.x, spawn.z, preset)).toBe(true);
    }
  });

  it('prevents walking through walls or solid shelves and slides along edges', () => {
    const layout = PRESETS[0]; // 10x6m with shelf at x: 4..5, y: 1..5
    // Try walking straight into the left face of shelf 1 from x=3.70, z=3.0
    const [nx, nz] = resolveWalkMove(3.7, 3.0, 0.5, 0.4, layout);
    expect(nx).toBeLessThan(3.85);
    expect(nz).toBeGreaterThan(3.15);
    expect(isWalkablePoint(nx, nz, layout)).toBe(true);

    // Try walking past room perimeter
    const [bx, bz] = resolveWalkMove(0.4, 3.0, -1.0, 0.25, layout);
    expect(bx).toBeGreaterThanOrEqual(0.2);
    expect(bz).toBeGreaterThan(3.0);
  });

  it('supports 6-DoF movement and clamps pitch cleanly in freecam', () => {
    const layout = PRESETS[0];
    const start = { x: 5, y: 2.0, z: 3 };
    const moved = stepFirstPersonMovement({
      mode: 'freecam',
      ...start,
      yaw: 0,
      pitch: 0.4,
      forward: 1,
      strafe: 0,
      vertical: 1,
      sprint: true,
      dt: 0.05,
      layout,
    });
    expect(moved.z).toBeLessThan(start.z);
    expect(moved.y).toBeGreaterThan(start.y);

    const { yaw, pitch } = yawPitchFromDirection(new Vector3(0, 1, -1));
    expect(yaw).toBeCloseTo(0, 4);
    expect(pitch).toBeCloseTo(Math.PI / 4, 3);
  });
});
