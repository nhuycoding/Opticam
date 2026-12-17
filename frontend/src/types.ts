export type ObsType = 'shelf' | 'pos' | 'entrance';
export type Fixture =
  | 'wall-shelf'
  | 'gondola'
  | 'endcap'
  | 'promo-island'
  | 'checkout-rack'
  | 'fridge'
  | 'freezer'
  | 'locked-cabinet'
  | 'food-counter'
  | 'snack-bar'
  | 'bakery-case'
  | 'seating'
  | 'chair'
  | 'atm'
  | 'basket-stand'
  | 'locker'
  | 'partition'
  | 'column'
  | 'stairs';
export type ShelfRiskCategory = 'high' | 'standard' | 'bulky' | 'custom';
export type Weight = number;
export type Dori = 'identification' | 'recognition' | 'observation' | 'detection' | 'blind';

export interface ShelfTier {
  id: string;
  name: string;
  zMin: number;
  zMax: number;
  goodsIds: string[];
}
export const PERSON_TARGETS = [
  { height: 1.6, label: 'Mặt' },
  { height: 1.2, label: 'Ngực' },
  { height: 0.9, label: 'Thắt lưng' }
] as const;
export type TargetHeight = typeof PERSON_TARGETS[number]['height'];

/** Toạ độ & kích thước tính bằng MÉT. (x, y) = góc trái-trên của hình chữ nhật CHƯA xoay; angle xoay quanh tâm. */
export interface Obstacle {
  id: string; type: ObsType; label: string;
  x: number; y: number; w: number; h: number;
  polygon?: [number, number][]; // optional custom polygon points relative to (x, y) in meters
  fixture?: Fixture;
  elev: number;   // cao độ (m): kệ 1.8, POS 1.1, cửa 2.4
  angle: number;  // độ, bước 15
  riskCategory?: ShelfRiskCategory;
  riskWmax?: number;
  riskR0?: number;
  riskR?: number;
  tiers?: ShelfTier[];
}

export interface Camera {
  id: string; x: number; y: number;
  pan: number;    // góc xoay ngang, bước Δθ = 15°
  fov: number; res: number; range: number; height: number;
  tilt?: number;  // góc chúc xuống so với phương ngang, độ
  vfov?: number;  // FOV dọc, mặc định suy ra từ FOV ngang và tỷ lệ 16:9
  mount?: 'wall' | 'ceiling';
  ceilingDrop?: number; // khoảng cách từ trần đến ống kính (m), chỉ dùng khi gắn trần
  target?: string; model?: string;
}

export interface Person {
  id: string;
  x: number;
  y: number;
  posture?: 'standing' | 'sitting';
  role?: 'shopper' | 'cashier';
}

export const PERSON_REGIONS = [
  { key: 'face', label: 'Mặt', height: 1.6 },
  { key: 'chest', label: 'Ngực', height: 1.2 },
  { key: 'abdomen', label: 'Bụng', height: 0.9 },
  { key: 'legs', label: 'Chân', height: 0.3 }
] as const;
export type PersonRegion = typeof PERSON_REGIONS[number];

export interface Background { dataUrl: string; widthM: number; opacity: number; visible: boolean }

export interface RiskStroke {
  x: number;
  y: number;
  radius: number;
  weight: Weight;
}

export type OptimizationAlgorithm = 'greedy' | 'hybrid' | 'kpi_hybrid';
export type RoomKind =
  | 'retail'
  | 'cashier'
  | 'lobby'
  | 'corridor'
  | 'storage'
  | 'backroom'
  | 'office'
  | 'restroom'
  | 'changing_room'
  | 'other';

export type RoomDoriTarget = 'identify' | 'recognize' | 'observe' | 'detect' | 'none';

export interface RoomZone {
  id: string;
  name: string;
  kind?: RoomKind;
  polygon: [number, number][];
  monitor: boolean;
  areaM2?: number;
  riskWeight?: number;
  doriTarget?: RoomDoriTarget;
}

export interface WallWindow {
  id: string;
  x1: number; y1: number;
  x2: number; y2: number;
  sillM?: number;
  heightM?: number;
  label?: string;
}

export interface Layout {
  version: string; name: string;
  widthM: number; heightM: number; gridM: number; pixelsPerMeter: number;
  targetHeight: TargetHeight;
  ceilingHeight?: number;
  floorCount?: number;
  floors?: Layout[];
  optimization?: { algorithm: OptimizationAlgorithm; mounts: 'wall' | 'mixed' | 'ceiling'; dualHeight?: boolean; handTarget?: number };
  floorPolygon?: [number, number][];
  rooms?: RoomZone[];
  windows?: WallWindow[];
  description?: string;
  designNotes?: string[];
  walkways?: { label: string; points: [number, number][] }[];
  background?: Background;
  obstacles: Obstacle[];
  risk: Record<string, Weight>;   // Legacy per-cell overrides, key "row_col"
  riskStrokes: RiskStroke[];
  cameras: Camera[];
  people?: Person[];
}

export interface Zone { r: number; c: number; cx: number; cy: number; w: Weight; solid: boolean }
export interface Cell extends Zone { ppm: number; dori: Dori; handPpm?: number; headOnly?: boolean }

export interface Score {
  red: number; yellow: number;   // % ô đạt chuẩn DORI của vùng
  redCells?: number; yellowCells?: number;
  redMinPpm: number;
  weighted: number;              // Σ W × Score_DORI
  handCoverage?: number;         // % ô ưu tiên (W ≥ 2) đạt tầm tay 1.0 m (≥ 62.5 PPM)
  handPriorityCells?: number;    // số ô ưu tiên (W ≥ 3) cần kiểm tra tầm tay 1.0 m
  headOnlyCells?: number; headOnlyPct?: number;
  cams: number; ms: number;
}
