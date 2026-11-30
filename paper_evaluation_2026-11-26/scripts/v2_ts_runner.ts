import * as fs from 'fs';
import { normalizeLayout } from '../../frontend/src/core/io';
import { buildBom } from '../../frontend/src/core/bom';
import { GOODS_CATALOG } from '../../frontend/src/core/craved';
import { buildZones, DUAL_HEIGHT_SCORING, evaluate, type DualHeightConfig } from '../../frontend/src/core/optics';
import {
  makeCamera,
  minimumCamerasForTargets,
  optimizeCameras,
  prepareCandidateGroups,
  solvePrepared,
  type CandOpts,
  type SolverParams,
} from '../../frontend/src/core/optimizer';
import type { Camera, Layout, Zone } from '../../frontend/src/types';

interface TaskConfig {
  id: string;
  algorithm?: 'greedy' | 'hybrid' | 'kpi_hybrid';
  dualHeight?: boolean;
  aisleAnchors?: boolean;
  redTarget?: number;
  yellowTarget?: number;
  handTarget?: number;
  dualConfig?: Partial<DualHeightConfig>;
  solverParams?: SolverParams;
  ks?: number[];
  computeMinK?: boolean;
  minKMax?: number;
}

interface LayoutInput {
  name: string;
  raw: Record<string, unknown>;
  presetK: number;
  minKMax: number;
  ks: number[];
  configs: TaskConfig[];
}

function minPairDist(cams: Camera[]): number {
  if (cams.length < 2) return 999;
  let best = Infinity;
  for (let i = 0; i < cams.length; i++) {
    for (let j = i + 1; j < cams.length; j++) {
      const d = Math.hypot(cams[i].x - cams[j].x, cams[i].y - cams[j].y);
      if (d < best) best = d;
    }
  }
  return Math.round(best * 1000) / 1000;
}

function summarizeEval(layout: Layout, zones: Zone[], cams: Camera[], ms: number, dualHeight: boolean, handTarget: number) {
  const ev = evaluate({ ...layout, cameras: cams }, zones, { handTargetPct: handTarget });
  const cells = ev.cells.filter(c => !c.solid);
  const redCells = cells.filter(c => c.w >= 4);
  const yelCells = cells.filter(c => c.w >= 2 && c.w < 4);
  const cellArea = layout.gridM * layout.gridM;
  const redUncovM2 = Math.round(redCells.filter(c => c.ppm < 250).length * cellArea * 1000) / 1000;
  const yelUncovM2 = Math.round(yelCells.filter(c => c.ppm < 125).length * cellArea * 1000) / 1000;
  const maxW = cells.reduce((s, c) => s + c.w, 0);
  const weightedPct = maxW > 0 ? Math.round((ev.score.weighted / maxW) * 10000) / 100 : 100;
  const ceilCount = cams.filter(c => c.mount === 'ceiling').length;
  const uniqueXY = new Set(cams.map(c => `${c.x.toFixed(2)}_${c.y.toFixed(2)}`)).size;
  const handOk = !dualHeight || ev.score.handCoverage === undefined || (ev.score.handPriorityCells ?? 1) === 0 || ev.score.handCoverage >= handTarget;
  const bom = buildBom({ ...layout, cameras: cams });
  return {
    k: cams.length,
    uniqueXY,
    ceilCount,
    wallCount: cams.length - ceilCount,
    minPairDist: minPairDist(cams),
    red: ev.score.red,
    yellow: ev.score.yellow,
    redMinPpm: ev.score.redMinPpm,
    hand: ev.score.handCoverage ?? 100,
    handPriorityCells: ev.score.handPriorityCells ?? 0,
    headOnlyCells: ev.score.headOnlyCells ?? 0,
    headOnlyPct: ev.score.headOnlyPct ?? 0,
    weighted: ev.score.weighted,
    weightedPct,
    redUncovM2,
    yelUncovM2,
    kpiPassRY: ev.score.red >= 95 && ev.score.yellow >= 80,
    kpiPassAll: ev.score.red >= 95 && ev.score.yellow >= 80 && handOk,
    totalCableM: bom.totalCableM,
    totalCostVnd: bom.totalCostVnd,
    ms: Math.round(ms * 100) / 100,
  };
}

function buildProfiles(layout: Layout, maxK: number): Camera[] {
  const fallback = layout.cameras[0] ?? makeCamera('CAM-01', 0, 0, 45);
  return Array.from({ length: maxK }, (_, i) => layout.cameras[i] ?? fallback);
}

function main() {
  const args = process.argv.slice(2);
  const mode = args[0] ?? 'run';

  if (mode === 'audit') {
    const out = {
      goodsCatalog: GOODS_CATALOG.map(g => ({
        id: g.id,
        label: g.label,
        category: g.category,
        wmax: g.wmax,
        sizeHint: g.sizeHint,
        craved: g.craved,
      })),
      dualHeightDefaults: DUAL_HEIGHT_SCORING,
    };
    process.stdout.write(JSON.stringify(out));
    return;
  }

  const inputPath = args[1];
  const outputPath = args[2];
  const items: LayoutInput[] = JSON.parse(fs.readFileSync(inputPath, 'utf8'));
  const results: Array<Record<string, unknown>> = [];

  for (const item of items) {
    const baseNorm = normalizeLayout(item.raw);
    const zones = buildZones(baseNorm);
    const free = zones.filter(z => !z.solid);
    const weights = free.map(z => z.w);
    const maxBudget = Math.max(item.minKMax, ...item.ks, item.presetK);
    const profiles = buildProfiles(baseNorm, maxBudget);

    // Cache candidate groups by (aisleAnchors, dualHeight) for massive speedup across param sweeps
    const candCache = new Map<string, ReturnType<typeof prepareCandidateGroups>>();
    const getGroups = (aisleAnchors: boolean, dualHeight: boolean) => {
      const ck = `${aisleAnchors}_${dualHeight}`;
      if (!candCache.has(ck)) {
        candCache.set(ck, prepareCandidateGroups(baseNorm, free, maxBudget, {
          cameraProfiles: profiles,
          dualHeight,
          aisleAnchors,
        }));
      }
      return candCache.get(ck)!;
    };

    const configOutputs: Record<string, unknown> = {};
    for (const cfg of item.configs) {
      const alg = cfg.algorithm ?? 'kpi_hybrid';
      const dual = cfg.dualHeight ?? true;
      const aisle = cfg.aisleAnchors ?? false;
      const rt = cfg.redTarget ?? 95;
      const yt = cfg.yellowTarget ?? 80;
      const ht = cfg.handTarget ?? cfg.dualConfig?.handTargetPct ?? 80;
      const dualCfg: Partial<DualHeightConfig> = { ...(cfg.dualConfig ?? {}), handTargetPct: ht };
      const layoutWithMode: Layout = {
        ...baseNorm,
        optimization: {
          algorithm: alg,
          mounts: baseNorm.optimization?.mounts ?? 'mixed',
          dualHeight: dual,
          handTarget: ht,
        },
      };

      const { groups, candidateCount } = getGroups(aisle, dual);
      const byK: Record<number, unknown> = {};
      const allKs = new Set<number>(cfg.ks ?? item.ks);
      if (cfg.computeMinK) {
        const mMax = cfg.minKMax ?? item.minKMax;
        for (let k = 1; k <= mMax; k++) allKs.add(k);
      }

      const sortedKs = [...allKs].sort((a, b) => a - b);
      for (const k of sortedKs) {
        const sol = solvePrepared(
          free,
          weights,
          groups.slice(0, k),
          k,
          alg,
          true,
          candidateCount,
          rt,
          yt,
          dual,
          dualCfg,
          cfg.solverParams,
        );
        byK[k] = summarizeEval(layoutWithMode, zones, sol.cameras, sol.diagnostics.ms, dual, ht);
      }
      configOutputs[cfg.id] = { byK, candidateCount };
    }

    results.push({
      name: item.name,
      widthM: baseNorm.widthM,
      heightM: baseNorm.heightM,
      gridM: baseNorm.gridM,
      freeCells: free.length,
      presetK: item.presetK,
      configs: configOutputs,
    });
  }

  fs.writeFileSync(outputPath, JSON.stringify(results));
}

main();
