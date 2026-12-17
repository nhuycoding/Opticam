import { describe, expect, it } from 'vitest';
import { buildZones } from './optics';
import { applyRoomKind, mergeRooms, splitRoomPolygon } from './rooms';
import type { Layout, RoomZone } from '../types';

describe('rooms engine & zone risk scoring', () => {
  const baseLayout: Layout = {
    version: '1.0',
    name: 'Multi-room Test',
    widthM: 10,
    heightM: 6,
    gridM: 1,
    pixelsPerMeter: 60,
    targetHeight: 1.6,
    ceilingHeight: 3.2,
    obstacles: [],
    risk: {},
    riskStrokes: [],
    cameras: [],
    rooms: [
      {
        id: 'R1',
        name: 'Restroom',
        kind: 'restroom',
        polygon: [[0, 0], [3, 0], [3, 3], [0, 3]],
        monitor: false,
        riskWeight: 0,
        doriTarget: 'none',
      },
      {
        id: 'R2',
        name: 'Cashier',
        kind: 'cashier',
        polygon: [[6, 0], [10, 0], [10, 6], [6, 6]],
        monitor: true,
        riskWeight: 3.5,
        doriTarget: 'identify',
      },
    ],
  };

  it('marks unmonitored rooms solid and applies monitored room riskWeight baseline', () => {
    const zones = buildZones(baseLayout);
    const restCells = zones.filter((z) => z.cx < 3 && z.cy < 3);
    expect(restCells.length).toBeGreaterThan(0);
    expect(restCells.every((z) => z.solid && z.w >= 1 && z.w <= 5)).toBe(true);

    const cashCells = zones.filter((z) => z.cx > 6 && z.cy < 6);
    expect(cashCells.length).toBeGreaterThan(0);
    expect(cashCells.every((z) => !z.solid && z.w === 3.5)).toBe(true);
  });

  it('updates defaults on kind change, splits vertically/horizontally, and merges polygons', () => {
    const start: RoomZone = {
      id: 'R1',
      name: 'Sales Floor',
      kind: 'retail',
      polygon: [[0, 0], [6, 0], [6, 4], [0, 4]],
      monitor: true,
      riskWeight: 1.5,
      areaM2: 24,
    };
    const asStorage = applyRoomKind(start, 'storage');
    expect(asStorage.kind).toBe('storage');
    expect(asStorage.monitor).toBe(true);
    expect(asStorage.riskWeight).toBe(2.5);
    expect(asStorage.name).toBe('Storage');

    const split = splitRoomPolygon(asStorage, 'vertical');
    expect(split).not.toBeNull();
    const [left, right] = split!;
    expect(left.areaM2).toBeCloseTo(12, 0);
    expect(right.areaM2).toBeCloseTo(12, 0);

    const merged = mergeRooms(left, right);
    expect(merged.areaM2).toBeGreaterThan(20);
  });
});
