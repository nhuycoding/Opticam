import { describe, expect, it } from 'vitest';
import { PRESETS, withManualCams } from '../data/presets';
import { footprintFits, pointInFloor } from './footprint';
import { obsPoly, satCollide } from './geometry';
import { exportBundle, normalizeLayout, parseBundle } from './io';
import { canPlacePerson, MAX_PEOPLE } from './person';
import { buildZones, evaluate } from './optics';

describe('populated store layouts', () => {
  const populated = PRESETS.find(preset => preset.people?.length)!;
  it('provides customers and staff in valid floor locations', () => {
    expect(populated.people).toHaveLength(7);
    for (const person of populated.people!) expect(canPlacePerson(person.x, person.y, populated.widthM, populated.heightM, populated.obstacles, populated.floorPolygon), person.id).toBe(true);
    expect(withManualCams(populated).people).toEqual(populated.people);
  });
  it('populates the new and upgraded retail blueprint layouts with valid fixtures, cameras, and humans', () => {
    const populatedList = PRESETS.slice(3).filter((p) => (p.people?.length ?? 0) > 0);
    expect(populatedList.length).toBeGreaterThanOrEqual(20);
    for (const layout of populatedList) {
      expect(layout.people?.length ?? 0, layout.name).toBeGreaterThanOrEqual(6);
      expect(layout.cameras.length, layout.name).toBeGreaterThanOrEqual(4);
      for (const cam of layout.cameras) {
        expect(pointInFloor([cam.x, cam.y], layout.floorPolygon ?? [[0, 0], [layout.widthM, 0], [layout.widthM, layout.heightM], [0, layout.heightM]]), `${layout.name}:${cam.id}`).toBe(true);
      }
      for (const obs of layout.obstacles) {
        expect(footprintFits(obs, layout.floorPolygon), `${layout.name}:${obs.id}`).toBe(true);
      }
      for (let i = 0; i < layout.obstacles.length; i++) {
        for (let j = i + 1; j < layout.obstacles.length; j++) {
          expect(
            satCollide(obsPoly(layout.obstacles[i]), obsPoly(layout.obstacles[j])),
            `${layout.name}: ${layout.obstacles[i].id} overlaps ${layout.obstacles[j].id}`
          ).toBe(false);
        }
      }
      for (const person of layout.people!) {
        expect(
          canPlacePerson(person.x, person.y, layout.widthM, layout.heightM, layout.obstacles, layout.floorPolygon),
          `${layout.name}:${person.id} at (${person.x}, ${person.y})`
        ).toBe(true);
      }
    }
  });
  it('round trips people in saved projects and supports older projects', () => {
    const loaded = parseBundle(exportBundle(populated, evaluate(populated, buildZones(populated)).score));
    expect(loaded.people).toEqual(populated.people);
    expect(normalizeLayout({ ...populated, people: undefined }).people).toBeUndefined();
  });
  it('rejects malformed, duplicate, exterior, and excessive people on import', () => {
    for (const people of [[null], [{ id: 'P', x: Number.NaN, y: 1 }], [{ id: 'P', x: populated.widthM + 1, y: 4 }], [populated.people![0], populated.people![0]], Array.from({ length: MAX_PEOPLE + 1 }, (_, i) => ({ id: String(i), x: 1, y: 1 }))]) {
      expect(() => normalizeLayout({ ...populated, people })).toThrow();
    }
  });
});
