import type { Cell, Layout, Obstacle, Person, Score } from '../types';
import { addObstacle } from './editor';
import { FIXTURE_SPECS } from './fixtures';
import { footprintFits } from './footprint';
import { obstacleFitsRoom, obsPoly, placeObstacle, satCollide } from './geometry';
import { normalizeCameraPlacement } from './camera';

export interface FloorState {
  id: string;
  name: string;
  layout: Layout;
  people: Person[];
}

export interface FloorOffset {
  floorIndex: number;
  xM: number;
  yM: number;
  widthM: number;
  heightM: number;
}

/** Arranges all floors cleanly side-by-side (or in a grid for 4+ floors) on the shared 2.5D canvas. */
export function computeFloorOffsets(floors: readonly FloorState[]): FloorOffset[] {
  if (floors.length === 0) return [];
  if (floors.length === 1) {
    const f = floors[0].layout;
    return [{ floorIndex: 0, xM: 0, yM: 0, widthM: f.widthM, heightM: f.heightM }];
  }
  const maxW = Math.max(...floors.map((f) => f.layout.widthM));
  const gapM = Math.max(2.5, Math.min(8, Math.round(maxW * 0.18)));
  const cols = floors.length <= 3 ? floors.length : Math.ceil(Math.sqrt(floors.length));
  const rows = Math.ceil(floors.length / cols);

  const colWidths = Array.from({ length: cols }, () => 0);
  const rowHeights = Array.from({ length: rows }, () => 0);
  floors.forEach((f, idx) => {
    const r = Math.floor(idx / cols);
    const c = idx % cols;
    colWidths[c] = Math.max(colWidths[c], f.layout.widthM);
    rowHeights[r] = Math.max(rowHeights[r], f.layout.heightM);
  });

  const colX: number[] = [];
  let cx = 0;
  for (let c = 0; c < cols; c++) {
    colX.push(cx);
    cx += colWidths[c] + gapM;
  }
  const rowY: number[] = [];
  let cy = 0;
  for (let r = 0; r < rows; r++) {
    rowY.push(cy);
    cy += rowHeights[r] + gapM;
  }

  return floors.map((f, idx) => {
    const r = Math.floor(idx / cols);
    const c = idx % cols;
    return {
      floorIndex: idx,
      xM: colX[c],
      yM: rowY[r],
      widthM: f.layout.widthM,
      heightM: f.layout.heightM,
    };
  });
}

function tryAddCompactStairs(layout: Layout): Obstacle | null {
  const step = Math.max(0.5, layout.gridM);
  const sizes: Array<[number, number, number]> = [
    [1.8, 1.1, 0],
    [1.1, 1.8, 0],
    [1.5, 0.9, 0],
  ];
  for (const [w, h, angle] of sizes) {
    const template: Obstacle = {
      id: 'obs-stairs',
      type: 'shelf',
      fixture: 'stairs',
      label: 'Cầu thang',
      x: 0,
      y: 0,
      w,
      h,
      elev: Math.min(2.2, layout.ceilingHeight ?? 3.2),
      angle,
      riskCategory: FIXTURE_SPECS.stairs.defaultRiskCategory,
      riskWmax: FIXTURE_SPECS.stairs.defaultWmax,
    };
    const candidates: Array<{ cx: number; cy: number; wallDist: number }> = [];
    for (let cy = step; cy < layout.heightM; cy += step) {
      for (let cx = step; cx < layout.widthM; cx += step) {
        const wallDist = Math.min(cx, layout.widthM - cx, cy, layout.heightM - cy);
        candidates.push({ cx, cy, wallDist });
      }
    }
    candidates.sort((a, b) => a.wallDist - b.wallDist);
    for (const { cx, cy } of candidates) {
      const placed = placeObstacle(template, cx, cy, layout.widthM, layout.heightM, step);
      if (!obstacleFitsRoom(placed, layout.widthM, layout.heightM) || !footprintFits(placed, layout.floorPolygon)) continue;
      if (!layout.obstacles.some((o) => satCollide(obsPoly(placed), obsPoly(o)))) {
        return placed;
      }
    }
  }
  return null;
}

function adaptObstacleForUpperFloor(obs: Obstacle, floorNum: number): Obstacle | null {
  // Street-level entrances don't appear on upper floors; stairs & structural elements align identically.
  if (obs.type === 'entrance') return null;
  if (obs.fixture === 'stairs' || obs.fixture === 'column' || obs.fixture === 'partition') {
    return structuredClone(obs);
  }
  const copy = structuredClone(obs);
  if (obs.type === 'pos') {
    return {
      ...copy,
      type: 'shelf',
      fixture: floorNum % 2 === 0 ? 'promo-island' : 'snack-bar',
      label: floorNum % 2 === 0 ? `Quầy trưng bày T${floorNum}` : `Quầy dịch vụ T${floorNum}`,
      elev: Math.min(1.15, copy.elev || 1.1),
      riskCategory: 'high',
      riskWmax: 4.5,
    };
  }
  if (obs.fixture === 'atm' || obs.fixture === 'basket-stand') {
    return {
      ...copy,
      fixture: 'seating',
      label: `Ghế nghỉ T${floorNum}`,
      elev: 0.78,
      riskCategory: 'bulky',
      riskWmax: 2.0,
    };
  }
  if (obs.fixture === 'gondola' && floorNum % 2 === 1) {
    return {
      ...copy,
      label: `${obs.label} (T${floorNum})`,
      riskCategory: obs.riskCategory === 'bulky' ? 'standard' : obs.riskCategory,
    };
  }
  return copy;
}

/**
 * Generates an adapted upper floor from `baseLayout`, adding an aligned staircase to both
 * the base floor (if missing) and the new upper floor.
 */
export function createNextFloorLayout(
  baseLayout: Layout,
  nextFloorNumber: number
): { updatedBase: Layout; newFloor: Layout } {
  let updatedBase = structuredClone(baseLayout);
  const existingStairs = updatedBase.obstacles.find((o) => o.fixture === 'stairs');

  if (!existingStairs) {
    const added = addObstacle(updatedBase, 'shelf', 'stairs');
    if (added) {
      const stairObs = added.obstacles[added.obstacles.length - 1];
      updatedBase = {
        ...added,
        obstacles: added.obstacles.map((o) => (o === stairObs ? { ...o, label: 'Cầu thang' } : o)),
      };
    } else {
      const compact = tryAddCompactStairs(updatedBase);
      if (compact) {
        updatedBase = { ...updatedBase, obstacles: [...updatedBase.obstacles, compact], walkways: undefined };
      } else {
        const fallback = placeObstacle(
          {
            id: 'obs-stairs',
            type: 'shelf',
            fixture: 'stairs',
            label: 'Cầu thang',
            x: 0,
            y: 0,
            w: Math.min(1.8, updatedBase.widthM * 0.4),
            h: Math.min(1.1, updatedBase.heightM * 0.4),
            elev: Math.min(2.2, updatedBase.ceilingHeight ?? 3.2),
            angle: 0,
            riskCategory: FIXTURE_SPECS.stairs.defaultRiskCategory,
            riskWmax: FIXTURE_SPECS.stairs.defaultWmax,
          },
          updatedBase.widthM * 0.25,
          updatedBase.heightM * 0.25,
          updatedBase.widthM,
          updatedBase.heightM,
          updatedBase.gridM
        );
        updatedBase = { ...updatedBase, obstacles: [...updatedBase.obstacles, fallback], walkways: undefined };
      }
    }
  }

  const baseTitle = updatedBase.name.replace(/\s*·\s*Tầng\s*\d+$/i, '');
  const upperObstacles = updatedBase.obstacles
    .map((o) => adaptObstacleForUpperFloor(o, nextFloorNumber))
    .filter((o): o is Obstacle => o !== null);

  const upperCameras = updatedBase.cameras.map((cam, idx) =>
    normalizeCameraPlacement(
      {
        ...structuredClone(cam),
        id: `CAM-${String(idx + 1).padStart(2, '0')}`,
      },
      updatedBase
    )
  );

  const newFloor: Layout = {
    ...structuredClone(updatedBase),
    name: `${baseTitle} · Tầng ${nextFloorNumber}`,
    obstacles: upperObstacles,
    cameras: upperCameras,
    risk: {},
    riskStrokes: [],
    walkways: undefined,
    people: [],
  };

  return { updatedBase, newFloor };
}

/**
 * Splits `totalBudget` cameras across floors proportionally by `floorRiskWeights`
 * using the Hamilton largest-remainder method while honoring optional `manualOverrides`.
 */
export function allocateCameraBudget(
  floorRiskWeights: readonly number[],
  totalBudget: number,
  manualOverrides?: Record<number, number>
): number[] {
  const n = floorRiskWeights.length;
  if (n === 0) return [];
  const budget = Math.max(0, Math.round(totalBudget));
  const alloc = new Array<number>(n).fill(0);
  const fixed = new Array<boolean>(n).fill(false);

  let used = 0;
  if (manualOverrides) {
    for (let i = 0; i < n; i++) {
      const ov = manualOverrides[i];
      if (typeof ov === 'number' && Number.isFinite(ov) && ov >= 0) {
        const clamped = Math.min(Math.max(0, budget - used), Math.round(ov));
        alloc[i] = clamped;
        fixed[i] = true;
        used += clamped;
      }
    }
  }

  const freeIndices: number[] = [];
  for (let i = 0; i < n; i++) {
    if (!fixed[i]) freeIndices.push(i);
  }
  let remaining = Math.max(0, budget - used);
  if (freeIndices.length === 0 || remaining === 0) return alloc;

  if (remaining >= freeIndices.length) {
    for (const idx of freeIndices) alloc[idx] = 1;
    remaining -= freeIndices.length;
  }
  if (remaining === 0) return alloc;

  const weights = freeIndices.map((idx) => Math.max(1e-6, Number.isFinite(floorRiskWeights[idx]) ? floorRiskWeights[idx] : 1));
  const totalW = weights.reduce((a, b) => a + b, 0) || freeIndices.length;
  const quotas = weights.map((w) => (w / totalW) * remaining);
  const floors = quotas.map((q) => Math.floor(q));
  freeIndices.forEach((idx, j) => {
    alloc[idx] += floors[j];
  });
  let leftover = remaining - floors.reduce((a, b) => a + b, 0);
  const order = freeIndices
    .map((idx, j) => ({ idx, rem: quotas[j] - floors[j], weight: weights[j] }))
    .sort((a, b) => b.rem - a.rem || b.weight - a.weight);
  for (let k = 0; k < leftover; k++) {
    alloc[order[k % order.length].idx] += 1;
  }
  return alloc;
}

export type StairDirection = 'up' | 'down' | 'both';

/** Top floors descend; ground floor ascends; intermediate floors connect both ways. */
export function stairDirectionForFloor(floorIndex: number, totalFloors: number): StairDirection {
  if (totalFloors <= 1 || floorIndex <= 0) return 'up';
  if (floorIndex >= totalFloors - 1) return 'down';
  return 'both';
}

/** Combine multiple floors' DORI scores into a cell-weighted multi-floor summary score. */
export function aggregateFloorScores(scores: readonly Score[]): Score {
  if (scores.length === 0) {
    return { red: 0, yellow: 0, redMinPpm: 0, weighted: 0, cams: 0, ms: 0 };
  }
  let redCells = 0;
  let redOkWeighted = 0;
  let yellowCells = 0;
  let yellowOkWeighted = 0;
  let handCells = 0;
  let handOkWeighted = 0;
  let hasHand = false;
  let headOnlyCells = 0;
  let minPpm = Infinity;
  let weightedSum = 0;
  let camsSum = 0;
  let msSum = 0;

  for (const s of scores) {
    const rN = s.redCells ?? 1;
    const yN = s.yellowCells ?? 1;
    redCells += rN;
    redOkWeighted += s.red * rN;
    yellowCells += yN;
    yellowOkWeighted += s.yellow * yN;
    if (s.handCoverage !== undefined) {
      hasHand = true;
      const hN = s.handPriorityCells ?? 1;
      handCells += hN;
      handOkWeighted += s.handCoverage * hN;
    }
    if (rN > 0) {
      minPpm = Math.min(minPpm, s.redMinPpm);
    }
    headOnlyCells += s.headOnlyCells ?? 0;
    weightedSum += s.weighted;
    camsSum += s.cams;
    msSum += s.ms;
  }

  const round1 = (v: number) => Math.round(v * 10) / 10;
  const red = redCells > 0 ? round1(redOkWeighted / redCells) : 100;
  const yellow = yellowCells > 0 ? round1(yellowOkWeighted / yellowCells) : 100;
  const handCoverage = hasHand ? (handCells > 0 ? round1(handOkWeighted / handCells) : 100) : undefined;
  const totalVisibleRef = Math.max(1, redCells + yellowCells);

  return {
    red,
    yellow,
    redCells,
    yellowCells,
    redMinPpm: Number.isFinite(minPpm) ? Math.round(minPpm) : 0,
    weighted: round1(weightedSum),
    ...(hasHand ? { handCoverage, handPriorityCells: handCells } : {}),
    ...(headOnlyCells > 0 ? { headOnlyCells, headOnlyPct: round1((headOnlyCells / totalVisibleRef) * 100) } : {}),
    cams: camsSum,
    ms: Math.round(msSum * 100) / 100,
  };
}

export interface AggregatedRiskMetrics {
  lowPercent: number;
  mediumPercent: number;
  highPercent: number;
  highCoverage: number | null;
  highTotal: number;
  uncoveredHigh: number;
  firstUncovered: { r: number; c: number } | null;
  firstUncoveredFloorIndex: number | null;
}

export function aggregateFloorRiskMetrics(perFloorCells: readonly (readonly Cell[])[]): AggregatedRiskMetrics {
  const totals = { low: 0, medium: 0, high: 0 };
  let openCount = 0;
  let highTotal = 0;
  let uncoveredHigh = 0;
  let firstUncovered: { r: number; c: number } | null = null;
  let firstUncoveredFloorIndex: number | null = null;

  perFloorCells.forEach((cells, floorIdx) => {
    for (const cell of cells) {
      if (cell.solid) continue;
      openCount++;
      if (cell.w >= 4) {
        totals.high++;
        highTotal++;
        if (cell.ppm <= 0) {
          uncoveredHigh++;
          if (!firstUncovered) {
            firstUncovered = { r: cell.r, c: cell.c };
            firstUncoveredFloorIndex = floorIdx;
          }
        }
      } else if (cell.w >= 2) {
        totals.medium++;
      } else {
        totals.low++;
      }
    }
  });

  const percent = (count: number) => (openCount ? Math.round((count / openCount) * 100) : 0);
  return {
    lowPercent: percent(totals.low),
    mediumPercent: percent(totals.medium),
    highPercent: percent(totals.high),
    highCoverage: highTotal ? Math.round(((highTotal - uncoveredHigh) / highTotal) * 100) : null,
    highTotal,
    uncoveredHigh,
    firstUncovered,
    firstUncoveredFloorIndex,
  };
}
