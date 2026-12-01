import type { Cell, Layout, Score, Zone } from '../types';
import { buildZones, evaluate } from './optics';
import { manualFourCorners } from './optimizer';

export interface EvalWorkerRequest {
  id: number;
  layout: Layout;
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
    const zones = buildZones(layout);
    const { cells, score } = evaluate(layout, zones);
    const manual = evaluate({ ...layout, cameras: manualFourCorners(layout) }, zones).score;
    self.postMessage({ id, zones, cells, score, manual } satisfies EvalWorkerResponse);
  } catch (error) {
    self.postMessage({ id: data.id, error: (error as Error).message });
  }
};
