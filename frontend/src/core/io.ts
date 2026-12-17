import { floorOutline, footprintFits, pointInFloor, validateFloorPolygon } from './footprint';
import type { Fixture, ShelfTier } from '../types';
import { PERSON_TARGETS, type Camera, type Layout, type Obstacle, type Person, type RiskStroke, type Score, type ShelfRiskCategory } from '../types';
import { buildCameraSchedule } from './bom';
import { isFixtureName } from './fixtures';
import { GOODS_BY_ID } from './craved';
import { clamp, distToObs, norm360, obstacleFitsRoom, round2 } from './geometry';
import { SHELF_RISK_PROFILES } from './optics';
import { canPlacePerson, MAX_PEOPLE } from './person';
import { ceilingHeightFor, normalizeCameraPlacement } from './camera';

const num = (v: unknown, d: number) => (typeof v === 'number' && Number.isFinite(v) ? v : d);
const TYPES = ['shelf', 'pos', 'entrance'];

/** Chấp nhận nhiều tên khoá (pan | pan_angle | angle) để khớp schema backend. */
export function normalizeCameras(list: any[], widthM: number, heightM: number, layout: Pick<Layout, 'ceilingHeight'> = {}): Camera[] {
  if (!Array.isArray(list)) throw new Error('Danh sách camera không hợp lệ.');
  const ids = new Set<string>();
  return list.map((c: any, i: number): Camera => {
    if (!c || typeof c !== 'object' || Array.isArray(c)) throw new Error(`Camera #${i + 1} không hợp lệ.`);
    let id = String(c.id ?? `CAM-${String(i + 1).padStart(2, '0')}`);
    if (!id || ids.has(id)) id = `CAM-${String(i + 1).padStart(2, '0')}`;
    while (ids.has(id)) id += '-copy';
    ids.add(id);
    return normalizeCameraPlacement({
      id, x: clamp(num(c.x, 0), 0, widthM), y: clamp(num(c.y, 0), 0, heightM),
      pan: norm360(num(c.pan ?? c.pan_angle ?? c.angle, 0)),
      fov: clamp(num(c.fov, 85), 30, 140), res: clamp(num(c.res, 2560), 640, 7680),
      range: clamp(num(c.range, 10), 1, 30), height: clamp(num(c.height, 2.4), 1.8, 6),
      ...(['wall', 'ceiling'].includes(c.mount) ? { mount: c.mount as Camera['mount'] } : {}),
      ...(c.mount === 'ceiling' ? { ceilingDrop: num(c.ceilingDrop, 0.15) } : {}),
      ...(c.tilt !== undefined ? { tilt: clamp(num(c.tilt, c.mount === 'ceiling' ? 45 : 20), 0, 90) } : {}),
      ...(c.vfov !== undefined ? { vfov: clamp(num(c.vfov, 55), 10, 120) } : {}),
      target: typeof c.target === 'string' ? c.target : undefined,
      model: typeof c.model === 'string' ? c.model : undefined
    }, layout);
  });
}

export function layoutFloorCount(layout: Pick<Layout, 'floors' | 'floorCount'>): number {
  if (layout.floors?.length) return Math.max(1, layout.floors.length);
  if (typeof layout.floorCount === 'number' && Number.isFinite(layout.floorCount)) {
    return clamp(Math.round(layout.floorCount), 1, 10);
  }
  return 1;
}

/** Chuẩn hoá & kiểm tra toàn vẹn dữ liệu; chấp nhận cả file xuất cũ của bản Pygame (width/height/pan_angle...). */
export function normalizeLayout(raw: any): Layout {
  return normalizeLayoutInternal(raw, 0);
}

function normalizeLayoutInternal(raw: any, depth: number): Layout {
  const L = raw?.layout ?? raw;
  if (!L || typeof L !== 'object' || !Array.isArray(L.obstacles)) throw new Error('File không đúng định dạng layout OptiCam.');
  const widthM = num(L.widthM ?? L.width, 10), heightM = num(L.heightM ?? L.height, 6);
  const ceilingHeight = ceilingHeightFor({ ceilingHeight: L.ceilingHeight });
  if (widthM < 3 || heightM < 3 || widthM > 150 || heightM > 150) throw new Error('Kích thước mặt bằng ngoài khoảng 3–150 m.');
  const floorPolygon = validateFloorPolygon(L.floorPolygon, widthM, heightM);
  const gridM = num(L.gridM ?? L.grid_size, 0.5);
  if (gridM < 0.1 || gridM > 2) throw new Error('Kích thước ô phải trong khoảng 0,1–2 m.');
  if (Math.ceil(widthM / gridM) * Math.ceil(heightM / gridM) > 12000) throw new Error('Mặt bằng vượt giới hạn 12.000 ô. Hãy tăng kích thước ô.');
  if (L.obstacles.length > 1000) throw new Error('Mặt bằng hỗ trợ tối đa 1.000 vật cản.');
  if (Array.isArray(L.riskStrokes) && L.riskStrokes.length > 50000) throw new Error('Số nét cọ vượt giới hạn 50.000.');
  const obstacleIds = new Set<string>();
  const obstacles: Obstacle[] = L.obstacles.map((o: any, i: number): Obstacle => {
    if (!o || typeof o !== 'object') throw new Error(`Vật cản #${i + 1} không hợp lệ.`);
    if (!TYPES.includes(o.type)) throw new Error(`Vật cản #${i + 1}: loại "${o.type}" không hợp lệ.`);
    const defaults = o.type === 'shelf'
      ? { wmax: 3, r0: 1, radius: 2 }
      : o.type === 'entrance' && /wc|toilet|vệ sinh|restroom|kho|cold|office|văn phòng|nhân viên|staff|break|kỹ thuật|rửa|hậu cần|utility|wash|backroom/i.test(String(o.label ?? o.name ?? ''))
        ? { wmax: 1, r0: 0.4, radius: 0.8 }
        : { wmax: 5, r0: 1, radius: 2.5 };
    const categoryValues: ShelfRiskCategory[] = ['high', 'standard', 'bulky', 'custom'];
    const hasRiskWmax = typeof o.riskWmax === 'number' && Number.isFinite(o.riskWmax);
    const riskCategory: ShelfRiskCategory | undefined = o.type !== 'shelf'
      ? undefined
      : categoryValues.includes(o.riskCategory)
        ? o.riskCategory
        : hasRiskWmax && Math.abs(o.riskWmax - SHELF_RISK_PROFILES.standard.wmax) > 1e-9
          ? 'custom'
          : 'standard';
    const defaultWmax = o.type === 'shelf'
      ? SHELF_RISK_PROFILES[riskCategory ?? 'standard'].wmax
      : defaults.wmax;
    const riskR0 = Math.max(0, num(o.riskR0, defaults.r0));
    const id = String(o.id || `obs_${i}`);
    if (obstacleIds.has(id)) throw new Error(`Mã vật cản bị trùng ${id}.`);
    obstacleIds.add(id);
    const tiers: ShelfTier[] | undefined = Array.isArray(o.tiers)
      ? o.tiers
          .filter((tier: any) => tier && typeof tier === 'object' && Number.isFinite(tier.zMin) && Number.isFinite(tier.zMax))
          .slice(0, 8)
          .map((tier: any, tierIdx: number): ShelfTier => ({
            id: String(tier.id || `t${tierIdx + 1}`),
            name: String(tier.name || `Tầng ${tierIdx + 1}`),
            zMin: Math.max(0, num(tier.zMin, 0)),
            zMax: Math.max(0.1, num(tier.zMax, 0.5)),
            goodsIds: Array.isArray(tier.goodsIds)
              ? tier.goodsIds.filter((gid: unknown): gid is string => typeof gid === 'string' && GOODS_BY_ID.has(gid)).slice(0, 8)
              : [],
          }))
      : undefined;
    const obsW = num(o.w ?? o.width, 1);
    const obsH = num(o.h ?? o.height, 1);
    const obsPolygon: [number, number][] | undefined = Array.isArray(o.polygon)
      ? o.polygon
          .filter((pt: any) => Array.isArray(pt) && pt.length >= 2 && Number.isFinite(pt[0]) && Number.isFinite(pt[1]))
          .slice(0, 32)
          .map(([px, py]: [number, number]) => [clamp(px, 0, Math.max(0.2, obsW)), clamp(py, 0, Math.max(0.2, obsH))] as [number, number])
      : undefined;
    const obstacle: Obstacle = {
      ...(isFixtureName(o.fixture) ? { fixture: o.fixture as Fixture } : {}),
      id, type: o.type, label: String(o.label ?? o.name ?? o.type),
      x: num(o.x, 0), y: num(o.y, 0), w: obsW, h: obsH,
      ...(obsPolygon && obsPolygon.length >= 3 ? { polygon: obsPolygon } : {}),
      elev: num(o.elev ?? o.elevation, o.type === 'shelf' ? 1.8 : 1.1), angle: num(o.angle, 0),
      ...(riskCategory ? { riskCategory } : {}),
      ...(tiers?.length ? { tiers } : {}),
      riskWmax: Math.min(5, Math.max(1, num(o.riskWmax, defaultWmax))),
      riskR0,
      riskR: Math.max(riskR0 + 0.1, num(o.riskR, defaults.radius))
    };
    if (obstacle.w <= 0 || obstacle.h <= 0 || obstacle.elev < 0 || !obstacleFitsRoom(obstacle, widthM, heightM) || !footprintFits(obstacle, floorPolygon)) {
      throw new Error(`Vật cản #${i + 1} có kích thước hoặc vị trí ngoài mặt bằng.`);
    }
    return obstacle;
  });
  const cameras = normalizeCameras(L.cameras ?? [], widthM, heightM, { ceilingHeight });
  const cameraFloor = floorOutline({ widthM, heightM, floorPolygon });
  if (cameras.some(camera => camera.mount === 'ceiling' && ![[0, 0], [.12, 0], [-.12, 0], [0, .12], [0, -.12]].every(([dx, dy]) =>
    pointInFloor([camera.x + dx, camera.y + dy], cameraFloor)))) {
    throw new Error('Camera gắn trần cần cách tường tối thiểu 0,12 m.');
  }
  if (cameras.some(camera => camera.mount === 'ceiling' && obstacles.some(obstacle =>
    obstacle.type !== 'entrance' && obstacle.elev >= camera.height - .08 && distToObs(camera.x, camera.y, obstacle) < 0.12))) {
    throw new Error('Camera gắn trần giao với vật cản cao. Hãy đổi vị trí hoặc giảm chiều dài gá.');
  }
  if (L.people !== undefined && (!Array.isArray(L.people) || L.people.length > MAX_PEOPLE)) throw new Error(`Mỗi mặt bằng hỗ trợ tối đa ${MAX_PEOPLE} người.`);
  const personIds = new Set<string>();
  const people: Person[] = (L.people ?? []).map((person: any, index: number) => {
    if (!person || typeof person !== 'object' || !Number.isFinite(person.x) || !Number.isFinite(person.y) || !canPlacePerson(person.x, person.y, widthM, heightM, [], floorPolygon)) throw new Error(`Người #${index + 1} có vị trí không hợp lệ.`);
    const id = String(person.id || `PERSON-${String(index + 1).padStart(2, '0')}`);
    if (personIds.has(id)) throw new Error(`Mã người bị trùng ${id}.`);
    personIds.add(id);
    const role = person.role === 'cashier' || person.role === 'shopper' ? person.role : undefined;
    return role ? { id, x: person.x, y: person.y, role } : { id, x: person.x, y: person.y };
  });
  if (floorPolygon && cameras.some(camera => !pointInFloor([camera.x, camera.y], floorPolygon))) throw new Error('Camera nằm ngoài đường bao cửa hàng.');
  const targetHeight = PERSON_TARGETS.find((target) => target.height === L.targetHeight)?.height ?? 1.6;
  const riskStrokes: RiskStroke[] = Array.isArray(L.riskStrokes)
    ? L.riskStrokes.filter((stroke: any) => Number.isFinite(stroke?.x) && Number.isFinite(stroke?.y) &&
      Number.isFinite(stroke?.radius) && stroke.radius > 0 && Number.isFinite(stroke?.weight))
      .map((stroke: any) => ({
        x: num(stroke.x, 0), y: num(stroke.y, 0), radius: num(stroke.radius, 0.25),
        weight: clamp(num(stroke.weight, 1), 1, 5)
      }))
    : [];
  const legacyStrokes = Object.entries(L.risk && typeof L.risk === 'object' ? L.risk : {})
    .flatMap(([key, value]) => {
      const match = /^(\d+)_(\d+)$/.exec(key);
      if (!match || typeof value !== 'number' || !Number.isFinite(value)) return [];
      const row = Number(match[1]), col = Number(match[2]), gridM = num(L.gridM ?? L.grid_size, 0.5);
      return [{ x: (col + 0.5) * gridM, y: (row + 0.5) * gridM, radius: gridM / Math.SQRT2, weight: clamp(value, 1, 5) }];
    });
  const bg = L.background ?? undefined;
  if (bg !== undefined && (!bg || typeof bg !== 'object' || typeof bg.dataUrl !== 'string' ||
      !/^data:image\/[a-zA-Z0-9.+-]+;base64,/.test(bg.dataUrl) ||
      !Number.isFinite(bg.widthM) || bg.widthM <= 0 || !Number.isFinite(bg.opacity))) {
    throw new Error('Ảnh nền trong file không hợp lệ.');
  }
  const VALID_ROOM_KINDS = ['retail', 'cashier', 'lobby', 'corridor', 'storage', 'backroom', 'office', 'restroom', 'changing_room', 'other'];
  const VALID_DORI_TARGETS = ['identify', 'recognize', 'observe', 'detect', 'none'];
  const rooms = Array.isArray(L.rooms)
    ? L.rooms
      .filter((r: any) => r && typeof r.name === 'string' && Array.isArray(r.polygon) && r.polygon.length >= 3)
      .slice(0, 64)
      .map((r: any, idx: number) => ({
        id: String(r.id || `ROOM-${idx + 1}`),
        name: String(r.name).slice(0, 40),
        kind: (VALID_ROOM_KINDS.includes(r.kind) ? r.kind : 'other') as any,
        polygon: r.polygon.slice(0, 32).map((p: any) => [clamp(num(p[0], 0), 0, widthM), clamp(num(p[1], 0), 0, heightM)] as [number, number]),
        monitor: r.monitor !== false,
        ...(Number.isFinite(r.areaM2) ? { areaM2: Number(r.areaM2) } : {}),
        ...(typeof r.riskWeight === 'number' && Number.isFinite(r.riskWeight) ? { riskWeight: clamp(r.riskWeight, 0, 5) } : {}),
        ...(VALID_DORI_TARGETS.includes(r.doriTarget) ? { doriTarget: r.doriTarget as any } : {}),
      }))
    : undefined;
  const normalizedFloors = depth === 0 && Array.isArray(L.floors) && L.floors.length > 0
    ? L.floors.slice(0, 10).map((floorRaw: any) => normalizeLayoutInternal(floorRaw, depth + 1))
    : undefined;
  const parsedFloorCount = typeof L.floorCount === 'number' && Number.isFinite(L.floorCount)
    ? clamp(Math.round(L.floorCount), 1, 10)
    : undefined;
  const derivedFloorCount = normalizedFloors?.length
    ? clamp(Math.max(normalizedFloors.length, parsedFloorCount ?? 1), 1, 10)
    : parsedFloorCount && parsedFloorCount > 1
      ? parsedFloorCount
      : undefined;
  const windows = Array.isArray(L.windows)
    ? L.windows
      .filter((w: any) => w && [w.x1, w.y1, w.x2, w.y2].every((v) => typeof v === 'number' && Number.isFinite(v)) && Math.hypot(w.x2 - w.x1, w.y2 - w.y1) >= 0.35)
      .slice(0, 64)
      .map((w: any, idx: number) => ({
        id: typeof w.id === 'string' && w.id.trim() ? w.id.trim().slice(0, 64) : `WIN-${idx + 1}`,
        x1: round2(clamp(w.x1, 0, widthM)),
        y1: round2(clamp(w.y1, 0, heightM)),
        x2: round2(clamp(w.x2, 0, widthM)),
        y2: round2(clamp(w.y2, 0, heightM)),
        sillM: typeof w.sillM === 'number' && Number.isFinite(w.sillM) ? round2(clamp(w.sillM, 0, Math.max(0, ceilingHeight - 0.6))) : 0.6,
        heightM: typeof w.heightM === 'number' && Number.isFinite(w.heightM) ? round2(clamp(w.heightM, 0.3, Math.max(0.4, ceilingHeight - 0.12))) : 1.85,
        ...(typeof w.label === 'string' && w.label.trim() ? { label: w.label.trim().slice(0, 32) } : {}),
      }))
    : undefined;
  return {
    floorPolygon,
    ...(rooms?.length ? { rooms } : {}),
    ...(windows?.length ? { windows } : {}),
    ceilingHeight,
    ...(derivedFloorCount ? { floorCount: derivedFloorCount } : {}),
    ...(normalizedFloors?.length ? { floors: normalizedFloors } : {}),
    optimization: {
      algorithm: L.optimization?.algorithm === 'greedy' ? 'greedy' : L.optimization?.algorithm === 'hybrid' ? 'hybrid' : 'kpi_hybrid',
      mounts: ['wall', 'ceiling'].includes(L.optimization?.mounts) ? L.optimization.mounts : 'mixed',
      ...(L.optimization?.dualHeight ? { dualHeight: true } : {}),
      ...(Number.isFinite(L.optimization?.handTarget) ? { handTarget: clamp(num(L.optimization.handTarget, 80), 0, 100) } : {})
    },
    ...(people.length ? { people } : {}),
    description: typeof L.description === 'string' ? L.description : undefined,
    designNotes: Array.isArray(L.designNotes) ? L.designNotes.filter((note: unknown) => typeof note === 'string').slice(0, 12) : undefined,
    walkways: Array.isArray(L.walkways) ? L.walkways.filter((route: any) => typeof route.label === 'string' && Array.isArray(route.points) && route.points.length >= 2 && route.points.length <= 32 && route.points.every((point: any) => Array.isArray(point) && point.length === 2 && point.every(Number.isFinite) && (!floorPolygon || pointInFloor(point as [number, number], floorPolygon)))).slice(0, 12) : undefined,
    version: String(L.version ?? '1.0'), name: String(L.name ?? 'Layout'), widthM, heightM,
    gridM, pixelsPerMeter: clamp(num(L.pixelsPerMeter, 68), 30, 120), targetHeight,
    background: bg ? { dataUrl: bg.dataUrl, widthM: clamp(bg.widthM, 0.1, 400), opacity: clamp(bg.opacity, 0, 1), visible: bg.visible !== false } : undefined, obstacles, risk: {}, riskStrokes: [...legacyStrokes, ...riskStrokes], cameras
  };
}

export function download(name: string, data: string | Blob, mime = 'application/json') {
  const blob = typeof data === 'string' ? new Blob([data], { type: mime }) : data;
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

/** Bundle dự án: Layout + Camera + Risk + Score + Bảng thông số lắp đặt. */
export const exportBundle = (l: Layout, score: Score) =>
  JSON.stringify({ format: 'opticam-bundle', version: '1.0', exportedAt: new Date().toISOString(), layout: l, score, cameraSchedule: buildCameraSchedule(l, score) }, null, 2);

export function parseBundle(text: string): Layout {
  if (new Blob([text]).size > 5 * 1024 * 1024) throw new Error('File JSON vượt giới hạn 5 MB.');
  try {
    return normalizeLayout(JSON.parse(text.replace(/^\uFEFF/, '')));
  } catch (error) {
    if (error instanceof SyntaxError) throw new Error('Nội dung JSON không hợp lệ.');
    throw error;
  }
}
