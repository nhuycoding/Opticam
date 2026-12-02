import type { Camera, Layout, Zone } from '../types';
import { DUAL_HEIGHT_SCORING, evaluate } from './optics';
import { optimizeCameras, minimumCamerasForTargets, type OptTraceStep } from './optimizer';

export interface SolverRequest {
  layout: Layout;
  zones: Zone[];
  count: number;
  profiles: Camera[];
  mode: 'positions' | 'minimum' | 'unweighted';
  startK?: number;
  recordTrace?: boolean;
}

self.onmessage = ({ data }: MessageEvent<SolverRequest>) => {
  try {
    const { layout, zones, count, profiles, mode, startK, recordTrace } = data;
    if (mode === 'minimum') {
      self.postMessage({
        result: minimumCamerasForTargets(layout, zones, profiles, 95, 80, {
          startK,
          recordTrace,
          onProgress: (progress) => self.postMessage({ progress }),
          onStep: (step: OptTraceStep) => {
            if (step.kind === 'scan' || step.kind === 'probe_k') {
              self.postMessage({ step });
            }
          },
        })
      });
      return;
    }
    self.postMessage({ progress: { pct: 35, label: `Đang tối ưu ${count} camera…` } });
    const { cameras, diagnostics, trace } = optimizeCameras(layout, zones, count, mode !== 'unweighted', {
      cameraProfiles: profiles,
      ...(mode === 'unweighted' ? { algorithm: 'greedy' as const } : {}),
      recordTrace,
      onStep: (step: OptTraceStep) => {
        if (step.kind === 'scan') {
          self.postMessage({ step });
        }
      },
    });
    const score = evaluate({ ...layout, cameras }, zones).score;
    const dualHeight = Boolean(layout.optimization?.dualHeight);
    const handTarget = layout.optimization?.handTarget ?? DUAL_HEIGHT_SCORING.handTargetPct;
    const handOk = !dualHeight || score.handCoverage === undefined || (score.handPriorityCells ?? 1) === 0 || score.handCoverage >= handTarget;
    self.postMessage({
      result: {
        cameras,
        diagnostics,
        ...(trace ? { trace } : {}),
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
