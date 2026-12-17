import type { Cell, Layout, Score, Zone } from '../types';
import { buildZones, evaluate } from './optics';
import { manualFourCorners } from './optimizer';

export interface EvalWorkerRequest {
  id: number;
  layout: Layout;
}

export interface EvalWorkerProgress {
  id: number;
  progress: {
    stage: number;
    label: string;
    pct: number;
  };
}

export interface EvalWorkerResponse {
  id: number;
  zones: Zone[];
  cells: Cell[];
  score: Score;
  manual: Score;
  error?: string;
}

self.onmessage = ({ data }: MessageEvent<EvalWorkerRequest>) => {
  try {
    const { id, layout } = data;
    self.postMessage({ id, progress: { stage: 0, label: 'Đang phân tích lưới & vật cản…', pct: 24 } } satisfies EvalWorkerProgress);
    const zones = buildZones(layout);
    self.postMessage({ id, progress: { stage: 1, label: 'Đang tính PPM & tầm tay 1.0 m…', pct: 58 } } satisfies EvalWorkerProgress);
    const { cells, score } = evaluate(layout, zones);
    self.postMessage({ id, progress: { stage: 2, label: 'Đang chuẩn bị bản đồ DORI…', pct: 84 } } satisfies EvalWorkerProgress);
    const manual = evaluate({ ...layout, cameras: manualFourCorners(layout) }, zones).score;
    self.postMessage({ id, zones, cells, score, manual } satisfies EvalWorkerResponse);
  } catch (error) {
    self.postMessage({ id: data.id, error: (error as Error).message });
  }
};
