import type { Layout, Score } from '../types';
import { cameraMount, cameraProjection } from './camera';
import { buildZones, evaluate } from './optics';

export interface CameraScheduleRow {
  id: string;
  name: string;
  mount: 'wall' | 'ceiling';
  mountLabel: 'Tường' | 'Trần';
  x: number;
  y: number;
  z: number;
  pan: number;
  tilt: number;
  fov: number;
  res: number;
  range: number;
  target: string;
  model: string;
}

export type BomRow = CameraScheduleRow;

export interface CameraScheduleSummary {
  totalCameras: number;
  wallCameras: number;
  ceilingCameras: number;
  redPct: number;
  yellowPct: number;
  handCoveragePct?: number;
  weightedScore: number;
}

export interface CameraSchedule {
  rows: CameraScheduleRow[];
  totalCameras: number;
  summary: CameraScheduleSummary;
}

export function buildCameraSchedule(l: Layout, score?: Score): CameraSchedule {
  const resolvedScore = score ?? evaluate(l, buildZones(l)).score;
  const rows: CameraScheduleRow[] = l.cameras.map((c) => {
    const mount = cameraMount(c);
    const model = c.model ?? 'Dome IP 4MP';
    return {
      id: c.id,
      name: model,
      mount,
      mountLabel: mount === 'ceiling' ? 'Trần' : 'Tường',
      x: c.x,
      y: c.y,
      z: c.height,
      pan: c.pan,
      tilt: cameraProjection(c).tilt,
      fov: c.fov,
      res: c.res,
      range: c.range,
      target: c.target ?? 'Giám sát bổ sung',
      model,
    };
  });
  const wallCameras = rows.filter((r) => r.mount === 'wall').length;
  const ceilingCameras = rows.length - wallCameras;
  return {
    rows,
    totalCameras: rows.length,
    summary: {
      totalCameras: rows.length,
      wallCameras,
      ceilingCameras,
      redPct: resolvedScore.red,
      yellowPct: resolvedScore.yellow,
      handCoveragePct: resolvedScore.handCoverage,
      weightedScore: resolvedScore.weighted,
    },
  };
}

export const buildBom = buildCameraSchedule;

function csvCell(v: string | number): string {
  const text = String(v);
  const safe = typeof v === 'string' && /^[=+@\-\t\r\n]/.test(text) ? `'${text}` : text;
  return `"${safe.replace(/"/g, '""')}"`;
}

export function scheduleToCsv(l: Layout, score?: Score): string {
  const s = buildCameraSchedule(l, score);
  const head = [
    'Mã camera',
    'Tên / Model',
    'Kiểu lắp',
    'X (m)',
    'Y (m)',
    'Z (m)',
    'Pan (°)',
    'Tilt (°)',
    'FOV (°)',
    'Độ phân giải (px)',
    'Tầm xa (m)',
    'Mục tiêu',
  ];
  const lines = s.rows.map((r) =>
    [r.id, r.name, r.mountLabel, r.x, r.y, r.z, r.pan, r.tilt, r.fov, r.res, r.range, r.target]
      .map(csvCell)
      .join(','),
  );
  const kpiParts = [
    `${s.totalCameras} camera (${s.summary.wallCameras} tường / ${s.summary.ceilingCameras} trần)`,
    `Đỏ ${s.summary.redPct.toFixed(1)}%`,
    `Vàng ${s.summary.yellowPct.toFixed(1)}%`,
    ...(s.summary.handCoveragePct != null ? [`Tầm tay 1.0m ${s.summary.handCoveragePct.toFixed(1)}%`] : []),
    `Điểm ${s.summary.weightedScore.toFixed(1)}`,
  ];
  const summaryRow = ['TỔNG HỢP', kpiParts.join(' | '), '', '', '', '', '', '', '', '', '', '']
    .map(csvCell)
    .join(',');
  return '\uFEFF' + [head.map(csvCell).join(','), ...lines, summaryRow].join('\r\n');
}

export const bomToCsv = scheduleToCsv;
