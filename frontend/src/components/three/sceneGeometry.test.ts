import { describe, expect, it } from 'vitest';
import { PerspectiveCamera, ShapeGeometry, Vector3 } from 'three';
import { PRESETS } from '../../data/presets';
import { cameraProjection } from '../../core/camera';
import { floorArea, floorOutline, pointInFloor, projectToSegment } from '../../core/footprint';
import { makeCamera, greedyPlace } from '../../core/optimizer';
import { buildZones, evaluate } from '../../core/optics';
import { exportBundle, parseBundle } from '../../core/io';
import { toApiPayload, fromApiResponse } from '../../core/api';
import { cameraAssemblyPose, cameraBasis, CAMERA_BODY_CLEARANCE, cameraPose, fixtureBodyRotation, floorShape, wallSegments } from './sceneGeometry';

describe('shared floor plan and 3D projection', () => {
  it.each(PRESETS)('triangulates $name without filling its exterior', layout => {
    const geometry = new ShapeGeometry(floorShape(layout));
    const position = geometry.getAttribute('position'), index = geometry.getIndex()!;
    let area = 0;
    for (let i = 0; i < index.count; i += 3) {
      const a = new Vector3().fromBufferAttribute(position, index.getX(i));
      const b = new Vector3().fromBufferAttribute(position, index.getX(i + 1));
      const c = new Vector3().fromBufferAttribute(position, index.getX(i + 2));
      area += b.clone().sub(a).cross(c.clone().sub(a)).length() / 2;
      expect(pointInFloor([(a.x + b.x + c.x) / 3, -(a.y + b.y + c.y) / 3], floorOutline(layout))).toBe(true);
    }
    expect(area).toBeCloseTo(floorArea(layout), 4);
    geometry.dispose();
  });

  it.each(PRESETS)('places wall-mounted lenses inside $name', layout => {
    for (const camera of layout.cameras) {
      const pose = cameraPose(camera, layout);
      expect(pointInFloor([pose.position.x, pose.position.z], floorOutline(layout))).toBe(true);
      expect(pose.position.y).toBe(camera.height);
      expect(pose.direction.length()).toBeCloseTo(1);
    }
  });

  it('keeps the whole camera body clear of walls at every pan, including polygon corners', () => {
    for (const layout of PRESETS) {
      const outline = floorOutline(layout);
      for (const [x, y] of outline) {
        let firstPosition: Vector3 | undefined;
        for (let pan = 0; pan < 360; pan += 15) {
          const camera = { ...makeCamera('C', x, y, pan), tilt: 35 };
          const pose = cameraAssemblyPose(camera, layout);
          const point: [number, number] = [pose.bodyPosition.x, pose.bodyPosition.z];
          expect(pointInFloor(point, outline)).toBe(true);
          for (let edge = 0; edge < outline.length; edge++) {
            expect(projectToSegment(point, outline[edge], outline[(edge + 1) % outline.length]).distance).toBeGreaterThanOrEqual(CAMERA_BODY_CLEARANCE - 0.001);
          }
          expect(pointInFloor([pose.position.x, pose.position.z], outline)).toBe(true);
          expect(pose.position.y).toBe(camera.height);
          firstPosition ??= pose.bodyPosition;
          expect(pose.bodyPosition.x).toBeCloseTo(firstPosition.x);
          expect(pose.bodyPosition.z).toBeCloseTo(firstPosition.z);
        }
      }
    }
  });

  it('uses a compact ceiling bracket for imported interior cameras without changing their optical pose', () => {
    const camera = { ...makeCamera('INSIDE', 5, 3, 90), tilt: 35 };
    const pose = cameraAssemblyPose(camera, PRESETS[0]);
    expect(pose.bodyPosition.x).toBe(5);
    expect(pose.bodyPosition.z).toBe(3);
    expect(pose.mountPosition.x).toBe(5);
    expect(pose.mountPosition.z).toBe(3);
    expect(pose.mountPosition.distanceTo(pose.bodyPosition)).toBeCloseTo(0.26);
    expect(pose.mountDirection.toArray()).toEqual([0, 1, 0]);
    const lens = cameraPose(camera, PRESETS[0]);
    expect(lens.position.toArray()).toEqual(pose.position.toArray());
    expect(lens.position.y).toBe(camera.height);
  });

  it('anchors ceiling optics exactly at the saved point and keeps the housing beneath the ceiling', () => {
    const layout = { ...PRESETS[0], ceilingHeight: 3.4 };
    for (const tilt of [0, 20, 45, 75, 90]) for (const pan of [0, 45, 90, 180, 270]) {
      const camera = { ...makeCamera('CEILING', 4, 3, pan), mount: 'ceiling' as const, height: 3.25, tilt };
      const pose = cameraAssemblyPose(camera, layout);
      expect(pose.position.toArray()).toEqual([4, 3.25, 3]);
      expect(pose.mountPosition.y).toBeCloseTo(3.385);
      const pitch = tilt * Math.PI / 180;
      const bodyTop = pose.bodyPosition.y + pose.bodyScale * (0.15 * Math.sin(pitch) + 0.1 * Math.cos(pitch));
      expect(bodyTop).toBeLessThanOrEqual(layout.ceilingHeight + 0.001);
      const axes = cameraBasis(camera);
      expect(axes.direction.dot(axes.up)).toBeCloseTo(0);
      expect(axes.direction.dot(axes.right)).toBeCloseTo(0);
      expect(axes.up.length()).toBeCloseTo(1);
    }
  });

  it('matches the perspective camera to horizontal and vertical FOV', () => {
    const layout = PRESETS[0];
    const camera = { ...makeCamera('TEST', 0, 3, 0), fov: 90, tilt: 30, vfov: 60 };
    const projection = cameraProjection(camera), pose = cameraPose(camera, layout);
    expect(pose.direction.y).toBeCloseTo(-0.5);
    const lens = new PerspectiveCamera(projection.vfov, projection.aspect, 0.03, 100);
    lens.position.copy(pose.position); lens.lookAt(pose.position.clone().add(pose.direction)); lens.updateMatrixWorld();
    const right = new Vector3().crossVectors(pose.direction, new Vector3(0, 1, 0)).normalize();
    const up = new Vector3().crossVectors(right, pose.direction).normalize();
    const center = pose.position.clone().addScaledVector(pose.direction, 5);
    expect(center.clone().project(lens).x).toBeCloseTo(0);
    expect(center.clone().project(lens).y).toBeCloseTo(0);
    expect(center.clone().addScaledVector(right, 5).project(lens).x).toBeCloseTo(1);
    expect(center.clone().addScaledVector(up, Math.tan(Math.PI / 6) * 5).project(lens).y).toBeCloseTo(1);
    expect(cameraProjection(makeCamera('OLD', 0, 0, 45)).aspect).toBeCloseTo(16 / 9);
  });

  it('faces wall shelves and coolers into the interior, including sloping walls', () => {
    for (const layout of PRESETS.slice(3)) {
      const outline = floorOutline(layout);
      for (const obstacle of layout.obstacles.filter(o => o.fixture === 'wall-shelf' || o.fixture === 'fridge')) {
        const center: [number, number] = [obstacle.x + obstacle.w / 2, obstacle.y + obstacle.h / 2];
        const nearest = outline.map((a, i) => projectToSegment(center, a, outline[(i + 1) % outline.length])).sort((a, b) => a.distance - b.distance)[0];
        const rotation = -obstacle.angle * Math.PI / 180 + fixtureBodyRotation(obstacle, outline);
        expect(Math.sin(rotation) * (center[0] - nearest.point[0]) + Math.cos(rotation) * (center[1] - nearest.point[1])).toBeGreaterThan(0);
      }
    }
  });

  it('faces wall-adjacent locked cabinets, freezers, lockers, ATMs, and seating away from walls and partitions across all presets', () => {
    const directional = new Set(['wall-shelf', 'fridge', 'freezer', 'locked-cabinet', 'locker', 'atm', 'bakery-case', 'seating', 'snack-bar', 'food-counter']);
    for (const layout of PRESETS) {
      const outline = floorOutline(layout);
      for (const obstacle of layout.obstacles) {
        if (!directional.has(obstacle.fixture ?? '') && obstacle.type !== 'pos') continue;
        const center: [number, number] = [obstacle.x + obstacle.w / 2, obstacle.y + obstacle.h / 2];
        const segs: [[number, number], [number, number]][] = outline.map((a, i) => [a, outline[(i + 1) % outline.length]]);
        for (const p of layout.obstacles) {
          if (p.fixture !== 'partition') continue;
          const px = p.x + p.w / 2, py = p.y + p.h / 2, ang = p.angle * Math.PI / 180;
          const half = Math.max(p.w, p.h) / 2;
          const [dx, dy] = p.w >= p.h ? [half * Math.cos(ang), half * Math.sin(ang)] : [-half * Math.sin(ang), half * Math.cos(ang)];
          segs.push([[px - dx, py - dy], [px + dx, py + dy]]);
        }
        const nearest = segs.map(([a, b]) => projectToSegment(center, a, b)).sort((a, b) => a.distance - b.distance)[0];
        const edgeClearance = nearest.distance - Math.min(obstacle.w, obstacle.h) / 2;
        if (edgeClearance >= 0.45) continue;
        const rotation = -obstacle.angle * Math.PI / 180 + fixtureBodyRotation(obstacle, outline, layout.obstacles);
        const dot = Math.sin(rotation) * (center[0] - nearest.point[0]) + Math.cos(rotation) * (center[1] - nearest.point[1]);
        expect(dot, `${layout.name} / ${obstacle.id} (${obstacle.fixture})`).toBeGreaterThan(0);
      }
    }
  });

  it('opens walls at entrances and handles either polygon winding', () => {
    const layout = { ...PRESETS[0], obstacles: [{ id: 'door', type: 'entrance' as const, label: 'Cửa', x: 1, y: 0, w: 2, h: 0.2, angle: 0, elev: 2.4 }] };
    const opening = wallSegments(layout).find(segment => segment.opening)!;
    expect(opening.start).toEqual([1, 0]); expect(opening.end).toEqual([3, 0]);
    for (const outline of [floorOutline(layout), floorOutline(layout).reverse()]) {
      for (const wall of wallSegments({ ...layout, floorPolygon: outline })) {
        const cx = (wall.start[0] + wall.end[0]) / 2, cy = (wall.start[1] + wall.end[1]) / 2;
        expect(pointInFloor([cx - wall.outward[0] * 0.01, cy - wall.outward[1] * 0.01], outline)).toBe(true);
      }
    }
  });

  it('keeps 3D lens settings through files, API payloads, and the local solver', () => {
    const camera = { ...makeCamera('C', 0, 0, 45), tilt: 35, vfov: 62 };
    const layout = { ...PRESETS[0], cameras: [camera] }, zones = buildZones(layout);
    expect(parseBundle(exportBundle(layout, evaluate(layout, zones).score)).cameras[0]).toMatchObject({ tilt: 35, vfov: 62 });
    expect(toApiPayload(layout, zones, 1, [camera]).cameraProfiles?.[0]).toMatchObject({ tilt: 35, vfov: 62 });
    expect(fromApiResponse({ cameras: [camera] }, layout)[0]).toMatchObject({ tilt: 35, vfov: 62 });
    expect(greedyPlace(layout, zones, 1, true, { cameraProfiles: [camera] })[0]).toMatchObject({ tilt: 35, vfov: 62 });
    expect(cameraProjection(makeCamera('OLD', 0, 0, 45)).tilt).toBe(20);
  });
});
