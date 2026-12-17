import { describe, expect, it } from 'vitest';
import type { Layout } from '../../types';
import { buildOccluderSegments, computeLodLevel, isOccluded2D, QUALITY_PROFILES } from './visibilityEngine';

const sampleLayout = (): Layout => ({
  version: '1.1',
  name: 'LOD Test Store',
  widthM: 20,
  heightM: 14,
  gridM: 0.5,
  pixelsPerMeter: 50,
  targetHeight: 1.6,
  ceilingHeight: 3.4,
  obstacles: [
    { id: 'entry-1', type: 'entrance', label: 'Cửa chính', x: 9, y: 13.84, w: 2.0, h: 0.16, elev: 2.4, angle: 0 },
    { id: 'part-1', type: 'shelf', fixture: 'partition', label: 'Vách ngăn', x: 8, y: 0, w: 0.16, h: 6, elev: 3.4, angle: 0 },
    { id: 'col-1', type: 'shelf', fixture: 'column', label: 'Cột', x: 14, y: 6, w: 0.5, h: 0.5, elev: 3.4, angle: 0 },
    { id: 'fridge-tall', type: 'shelf', fixture: 'fridge', label: 'Tủ mát', x: 10, y: 3, w: 2.2, h: 0.7, elev: 2.1, angle: 0 },
    { id: 'gondola-low', type: 'shelf', fixture: 'gondola', label: 'Kệ giữa', x: 12, y: 8, w: 2.4, h: 0.8, elev: 1.5, angle: 0 },
  ],
  risk: {},
  riskStrokes: [],
  cameras: [],
});

describe('computeLodLevel', () => {
  it('returns LOD 0 when render distance is Infinity', () => {
    expect(computeLodLevel(150, Infinity, null)).toBe(0);
    expect(computeLodLevel(500, Infinity, 2)).toBe(0);
  });

  it('transitions smoothly across 4 LOD tiers based on renderDist fractions', () => {
    const d = 40; // t01=18, t12=30, t23=48
    expect(computeLodLevel(10, d, null)).toBe(0);
    expect(computeLodLevel(20, d, null)).toBe(1);
    expect(computeLodLevel(34, d, null)).toBe(2);
    expect(computeLodLevel(52, d, null)).toBe(3);
  });

  it('applies hysteresis around tier boundaries to prevent popping flicker', () => {
    const d = 40; // t01=18, h=1.6 -> [16.4, 19.6]
    expect(computeLodLevel(19.0, d, 0)).toBe(0);
    expect(computeLodLevel(20.0, d, 0)).toBe(1);
    expect(computeLodLevel(17.0, d, 1)).toBe(1);
    expect(computeLodLevel(16.0, d, 1)).toBe(0);

    // Large distance jump skips straight to culled
    expect(computeLodLevel(55, d, 0)).toBe(3);
  });
});

describe('buildOccluderSegments & isOccluded2D', () => {
  it('includes walls, partitions, columns, and tall fridges while skipping low gondolas', () => {
    const layout = sampleLayout();
    const occ = buildOccluderSegments(layout, 3.4);
    expect(occ.some((s) => s.id === 'part-1')).toBe(true);
    expect(occ.some((s) => s.id === 'col-1')).toBe(true);
    expect(occ.some((s) => s.id === 'fridge-tall')).toBe(true);
    expect(occ.some((s) => s.id === 'gondola-low')).toBe(false);
    expect(occ.some((s) => s.id === 'entry-1')).toBe(false);
  });

  it('culls objects completely behind tall partitions at walk height but keeps them visible from high Orbit', () => {
    const layout = sampleLayout();
    const occ = buildOccluderSegments(layout, 3.4);

    // Camera on West side (x=4, z=3) looking East through partition (x=8.08, z=0..6) at small shelf (x=10, z=2.5)
    expect(isOccluded2D(4, 1.65, 3, 10, 1.0, 2.5, 0.5, occ)).toBe(true);

    // High Orbit camera above wall height (y=12) looking down sees over partition
    expect(isOccluded2D(4, 12, 3, 10, 1.0, 2.5, 0.5, occ)).toBe(false);
  });

  it('does not self-occlude a tall fridge or cull wide shelves peeking past a narrow column', () => {
    const layout = sampleLayout();
    const occ = buildOccluderSegments(layout, 3.4);

    expect(isOccluded2D(11, 1.65, 1.5, 11.1, 1.05, 3.35, 1.2, occ, 'fridge-tall')).toBe(false);

    // Wide shelf behind narrow column x=14..14.5 has outer sample rays unblocked
    expect(isOccluded2D(14.25, 1.65, 2.0, 14.25, 1.0, 10.0, 2.0, occ)).toBe(false);
  });
});

describe('QUALITY_PROFILES', () => {
  it('orders DPR, LOD scale, and default render distances monotonically from low to medium to high', () => {
    const { low, medium, high } = QUALITY_PROFILES;
    expect(low.maxDpr).toBeLessThan(medium.maxDpr);
    expect(medium.maxDpr).toBeLessThan(high.maxDpr);
    expect(low.lodScale).toBeLessThan(medium.lodScale);
    expect(medium.lodScale).toBeLessThan(high.lodScale);
    expect(low.defaultWalkDist).toBeLessThan(medium.defaultWalkDist);
    expect(medium.defaultWalkDist).toBeLessThan(high.defaultWalkDist);
    expect(low.defaultOrbitDist).toBeLessThan(medium.defaultOrbitDist);
    expect(medium.defaultOrbitDist).toBeLessThan(high.defaultOrbitDist);
    expect(low.shadows).toBe(false);
    expect(low.postEffects).toBe(false);
    expect(high.shadows).toBe(true);
    expect(high.postEffects).toBe(true);
  });
});
