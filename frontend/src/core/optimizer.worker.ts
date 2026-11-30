import type { Camera, Layout, Zone } from '../types';
import { DUAL_HEIGHT_SCORING, evaluate } from './optics';
import { optimizeCameras, minimumCamerasForTargets } from './optimizer';

export interface SolverRequest {
  layout: Layout;
  zones: Zone[];
  count: number;
  profiles: Camera[];
  mode: 'positions' | 'minimum' | 'unweighted';
}

self.onmessage = ({ data }: MessageEvent<SolverRequest>) => {
  try {
    const { layout, zones, count, profiles, mode } = data;
    if (mode === 'minimum') {
      self.postMessage({ result: minimumCamerasForTargets(layout, zones, profiles) });
      return;
    }
    const { cameras, diagnostics } = optimizeCameras(layout, zones, count, mode !== 'unweighted', { cameraProfiles: profiles, ...(mode === 'unweighted' ? { algorithm: 'greedy' as const } : {}) });
    const score = evaluate({ ...layout, cameras }, zones).score;
    const dualHeight = Boolean(layout.optimization?.dualHeight);
    const handTarget = layout.optimization?.handTarget ?? DUAL_HEIGHT_SCORING.handTargetPct;
    const handOk = !dualHeight || score.handCoverage === undefined || (score.handPriorityCells ?? 1) === 0 || score.handCoverage >= handTarget;
    self.postMessage({
      result: {
        cameras,
        diagnostics,
        metTargets: score.red >= 95 && score.yellow >= 80 && handOk,
        red: score.red,
        yellow: score.yellow,
        hand: score.handCoverage,
      }
    });
  } catch (error) {
    self.postMessage({ error: error instanceof Error ? error.message : 'Không thể tính phương án camera.' });
  }
};
