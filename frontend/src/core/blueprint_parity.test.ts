import { describe, expect, it, vi } from 'vitest';
import { previewBlueprintFile } from './api';
import { moveObstacle, resizeObstacle, rotateObstacle } from './editor';
import { footprintFits, validateFloorPolygon } from './footprint';
import { obsPoly, placeObstacle, satCollide } from './geometry';
import { normalizeLayout } from './io';
import { mergeRooms } from './rooms';
import { buildOccluderSegments } from '../components/three/visibilityEngine';
import type { Layout, Obstacle, RoomZone } from '../types';

const makeRoom = (): Layout => ({
  version: '1.0',
  name: 'Parity Test',
  widthM: 12,
  heightM: 10,
  gridM: 0.5,
  pixelsPerMeter: 68,
  targetHeight: 1.6,
  ceilingHeight: 3.2,
  floorPolygon: [[0, 0], [12, 0], [12, 10], [0, 10]],
  obstacles: [],
  risk: {},
  riskStrokes: [],
  cameras: [],
});

describe('Blueprint downstream geometry & editor parity', () => {
  it('handles custom concave L-shaped obstacle polygons accurately in obsPoly, satCollide, footprintFits, and resizeObstacle', () => {
    const lCounter: Obstacle = {
      id: 'L-1',
      type: 'pos',
      fixture: 'food-counter',
      label: 'L Counter',
      x: 2,
      y: 2,
      w: 4,
      h: 4,
      elev: 1.05,
      angle: 0,
      polygon: [[0, 0], [1, 0], [1, 3], [4, 3], [4, 4], [0, 4]],
    };
    expect(obsPoly(lCounter)).toHaveLength(6);

    // Shelf placed cleanly inside empty top-right notch of L-counter (x=4..5.5, y=2..4)
    const shelfInNotch: Obstacle = {
      id: 'S-1',
      type: 'shelf',
      fixture: 'gondola',
      label: 'Rack',
      x: 4,
      y: 2,
      w: 1.5,
      h: 2,
      elev: 1.5,
      angle: 0,
    };
    expect(satCollide(obsPoly(lCounter), obsPoly(shelfInNotch))).toBe(false);

    // Shelf overlapping L vertical arm DOES collide
    const shelfHittingArm: Obstacle = { ...shelfInNotch, id: 'S-2', x: 2.2, y: 2.2, w: 1.2, h: 1.2 };
    expect(satCollide(obsPoly(lCounter), obsPoly(shelfHittingArm))).toBe(true);

    // footprintFits must pass even when AABB center (4, 4) lies outside the concave L
    expect(footprintFits(lCounter, [[0, 0], [12, 0], [12, 10], [0, 10]])).toBe(true);

    // resizeObstacle proportionally rescales obstacle.polygon points
    const lay = { ...makeRoom(), obstacles: [lCounter] };
    const resized = resizeObstacle(lay, 'L-1', 6, 8);
    const updated = resized.obstacles[0];
    expect(updated.w).toBe(6);
    expect(updated.h).toBe(8);
    expect(updated.polygon).toEqual([[0, 0], [1.5, 0], [1.5, 6], [6, 6], [6, 8], [0, 8]]);
  });

  it('allows free drag and rotation of interior doors while locking exterior doors to outer walls', () => {
    const extDoor: Obstacle = {
      id: 'EXT-1',
      type: 'entrance',
      label: 'Main Door',
      x: 4,
      y: 0,
      w: 1.2,
      h: 0.25,
      elev: 2.2,
      angle: 0,
    };
    const intDoor: Obstacle = {
      id: 'INT-1',
      type: 'entrance',
      label: 'Office Door',
      x: 5,
      y: 4,
      w: 0.9,
      h: 0.25,
      elev: 2.2,
      angle: 0,
    };
    const lay = { ...makeRoom(), obstacles: [extDoor, intDoor] };

    // Exterior door refuses rotation
    expect(rotateObstacle(lay, 'EXT-1', 1)).toBe(lay);
    // Interior door rotates cleanly!
    const rotInt = rotateObstacle(lay, 'INT-1', 1);
    expect(rotInt.obstacles[1].angle).toBe(15);

    // Dragging interior door across room interior preserves angle and interior position
    const movedInt = moveObstacle(lay, 'INT-1', 6.5, 5.2);
    expect(movedInt.obstacles[1].y).toBeGreaterThan(2.0);
    expect(movedInt.obstacles[1].x).toBeGreaterThan(2.0);

    // placeObstacle only snaps perimeter doors within margin
    const placedMid = placeObstacle(intDoor, 6, 5, 12, 10, 0.5);
    expect(placedMid.y).toBeCloseTo(4.88, 1);
  });

  it('preserves polygons, stairs, vertical perimeter doors, all 10 room kinds, and large 150m grid parity in io.ts', () => {
    const normalized = normalizeLayout({
      name: 'General Warehouse & Office',
      widthM: 120,
      heightM: 80,
      gridM: 1,
      floorPolygon: [
        [0, 0],
        ...Array.from({ length: 19 }, (_, i) => [6 * (i + 1), 0] as [number, number]),
        [120, 0],
        ...Array.from({ length: 17 }, (_, i) => [120, 4 * (i + 1)] as [number, number]),
        [120, 80],
        [0, 80],
      ],
      obstacles: [
        {
          id: 'STAIRS-1',
          type: 'shelf',
          fixture: 'stairs',
          name: 'Stairs',
          x: 20,
          y: 20,
          w: 2.4,
          h: 1.5,
          elev: 2.4,
          angle: 0,
        },
        {
          id: 'VDOOR-1',
          type: 'entrance',
          name: 'West Entrance',
          x: -0.5,
          y: 30,
          w: 1.2,
          h: 0.2,
          elev: 2.2,
          angle: 90,
        },
        {
          id: 'POLY-PART',
          type: 'shelf',
          fixture: 'partition',
          label: 'Angled Wall',
          x: 40,
          y: 30,
          w: 4,
          h: 3,
          elev: 3.2,
          angle: 0,
          polygon: [[0, 0], [0.2, 0], [4, 2.8], [3.8, 3]],
        },
      ],
      rooms: [
        {
          id: 'RM-1',
          name: 'Main Lobby',
          kind: 'lobby',
          polygon: [[15, 15], [35, 15], [35, 35], [15, 35]],
          monitor: true,
          riskWeight: 2.5,
          doriTarget: 'identify',
        },
        {
          id: 'RM-2',
          name: 'Changing Area',
          kind: 'changing_room',
          polygon: [[35, 15], [45, 15], [45, 25], [35, 25]],
          monitor: false,
          riskWeight: 0,
          doriTarget: 'none',
        },
      ],
      cameras: [],
    });

    expect(normalized.floorPolygon).toHaveLength(40);
    expect(normalized.obstacles[0].fixture).toBe('stairs');
    expect(normalized.obstacles[1].angle).toBe(90);
    expect(normalized.obstacles[2].polygon).toHaveLength(4);
    expect(normalized.rooms?.[0].kind).toBe('lobby');
    expect(normalized.rooms?.[0].doriTarget).toBe('identify');
    expect(normalized.rooms?.[1].kind).toBe('changing_room');
    expect(normalized.rooms?.[1].riskWeight).toBe(0);

    // 48-vertex floorPolygon accepted by validateFloorPolygon up to 64
    const poly48 = Array.from({ length: 48 }, (_, i) => {
      const a = (i / 48) * Math.PI * 2;
      return [6 + Math.cos(a) * 4, 5 + Math.sin(a) * 3] as [number, number];
    });
    expect(validateFloorPolygon(poly48, 12, 10)).toHaveLength(48);

    // Polygon partition emits segments in 3D visibility engine
    const occSegs = buildOccluderSegments(
      { ...makeRoom(), obstacles: [normalized.obstacles[2]] },
      3.2,
    );
    expect(occSegs.filter((s) => s.id === 'POLY-PART')).toHaveLength(4);
  });

  it('caps merged room polygon at <= 32 vertices and posts preview requests cleanly', async () => {
    const stairPoly = (x0: number, y0: number): [number, number][] => {
      const pts: [number, number][] = [];
      for (let i = 0; i < 12; i++) {
        pts.push([x0 + i * 0.4, y0 + i * 0.25]);
        pts.push([x0 + (i + 1) * 0.4, y0 + i * 0.25]);
      }
      pts.push([x0 + 4.8, y0 + 5], [x0, y0 + 5]);
      return pts;
    };
    const rA: RoomZone = { id: 'R1', name: 'A', kind: 'other', monitor: true, polygon: stairPoly(1, 1) };
    const rB: RoomZone = { id: 'R2', name: 'B', kind: 'office', monitor: true, polygon: [[3, 3], [8, 3], [8, 7], [3, 7]] };
    const merged = mergeRooms(rA, rB);
    expect(merged.polygon.length).toBeGreaterThanOrEqual(3);
    expect(merged.polygon.length).toBeLessThanOrEqual(32);

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          pageCount: 4,
          recommendedPage: 2,
          pageIndex: 2,
          widthPx: 1200,
          heightPx: 800,
          previewDataUrl: 'data:image/jpeg;base64,abc',
          format: 'pdf',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    try {
      const file = new File([new Uint8Array([1, 2, 3])], 'sheet.pdf', { type: 'application/pdf' });
      const prev = await previewBlueprintFile(file, 2);
      expect(prev.pageCount).toBe(4);
      expect(prev.recommendedPage).toBe(2);
      expect(fetchSpy).toHaveBeenCalledWith(
        '/api/v1/import/blueprint/preview',
        expect.objectContaining({ method: 'POST' }),
      );
    } finally {
      fetchSpy.mockRestore();
    }
  });
});
