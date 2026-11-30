import { describe, expect, it } from 'vitest';
import { withManualCams, PRESETS } from '../data/presets';
import { pointInFloor } from './footprint';
import { buildZones, DUAL_HEIGHT_SCORING, dualEffectiveFactor, evaluate } from './optics';
import { buildCandidates, greedyPlace, minimumCamerasForTargets, optimizeCameras } from './optimizer';

const base = () => ({ ...withManualCams(PRESETS[0]), widthM: 4, heightM: 3, gridM: 1, obstacles: [], cameras: [] });

describe('Wall and ceiling placement search', () => {
  it('samples both installation surfaces, changes pitch and respects the physical ceiling', () => {
    const l = { ...base(), ceilingHeight: 3.6 };
    const candidates = buildCandidates(l, buildZones(l));
    expect(new Set(candidates.map(({ cam }) => cam.mount))).toEqual(new Set(['wall', 'ceiling']));
    const ceiling = candidates.filter(({ cam }) => cam.mount === 'ceiling');
    expect(ceiling.length).toBeGreaterThan(0);
    expect(ceiling.every(({ cam }) => Math.abs(cam.height - 3.45) < 1e-9)).toBe(true);
    expect(new Set(ceiling.map(({ cam }) => cam.tilt)).size).toBeGreaterThan(1);
  });
  it('keeps ceiling anchors in concave floor polygons and out of columns at lens height', () => {
    const l = { ...base(), widthM: 6, heightM: 6, floorPolygon: [[0,0],[6,0],[6,3],[3,3],[3,6],[0,6]] as [number,number][], obstacles: [{ id:'column', type:'shelf' as const, label:'Column', x:0,y:0,w:2,h:2,elev:4,angle:0 }] };
    const candidates = buildCandidates(l, buildZones(l), { mounts:'ceiling' });
    expect(candidates.length).toBeGreaterThan(0);
    for (const { cam } of candidates) {
      expect(pointInFloor([cam.x,cam.y],l.floorPolygon)).toBe(true);
      expect(cam.x<=2 && cam.y<=2).toBe(false);
    }
  });
  it('improves a real store over Greedy using the identical candidate pool', () => {
    const l = withManualCams(PRESETS[2]), zones = buildZones(l);
    const greedy = optimizeCameras(l,zones,3,true,{algorithm:'greedy'});
    const hybrid = optimizeCameras(l,zones,3,true,{algorithm:'hybrid'});
    expect(hybrid.diagnostics.candidateCount).toBe(greedy.diagnostics.candidateCount);
    expect(hybrid.diagnostics.greedyScore).toBeCloseTo(greedy.diagnostics.finalScore,8);
    expect(hybrid.diagnostics.iterations).toBeGreaterThan(0);
    expect(hybrid.diagnostics.finalScore).toBeGreaterThan(greedy.diagnostics.finalScore);
    expect(evaluate({...l,cameras:hybrid.cameras},zones).score.weighted).toBeGreaterThan(evaluate({...l,cameras:greedy.cameras},zones).score.weighted);
    // Golden fixture also checked in the backend: parity of pose/pitch and objective.
    expect(hybrid.diagnostics.finalScore).toBeCloseTo(508.17339711675044,6);
    expect(hybrid.cameras.map(c=>[c.mount,c.x,c.y,c.pan,c.tilt])).toEqual([
      ['wall',7.5,0,120,35],['ceiling',1.4166666666666667,5.5,330,35],['wall',4.5,0,150,20]
    ]);
  });
  it.each(['wall','ceiling','mixed'] as const)('keeps %s search deterministic, distinct and no worse than its baseline', (mounts) => {
    const l={...base(),optimization:{mounts,algorithm:'hybrid' as const}}, zones=buildZones(l);
    const result=optimizeCameras(l,zones,3);
    expect(result.cameras).toEqual(optimizeCameras(l,zones,3).cameras);
    expect(result.diagnostics.finalScore).toBeGreaterThanOrEqual(result.diagnostics.greedyScore-1e-9);
    expect(new Set(result.cameras.map(c=>[c.mount,c.x,c.y,c.pan,c.tilt].join('/'))).size).toBe(result.cameras.length);
    if(mounts!=='mixed')expect(result.cameras.every(c=>c.mount===mounts)).toBe(true);
    expect(greedyPlace(l,zones,3)).toHaveLength(result.cameras.length);
  });
  it('bounds dense pool memory and supports an empty/unobservable room', () => {
    const l={...base(),widthM:40,heightM:30,gridM:.32};
    const zones=buildZones(l);
    expect(buildCandidates(l,zones).length*zones.length).toBeLessThanOrEqual(1_500_000);
    expect(optimizeCameras(l,zones.map(z=>({...z,solid:true})),3).cameras).toEqual([]);
  });
  it('promotes Two-Stage kpi_hybrid (T2) and dedicated per-K minimumCamerasForTargets (T3) with cross-stack parity', () => {
    const circleK = withManualCams(PRESETS[1]), zCK = buildZones(circleK);
    const ckBase = optimizeCameras(circleK, zCK, 3, true, { algorithm: 'hybrid' });
    const ckKpi = optimizeCameras(circleK, zCK, 3, true, { algorithm: 'kpi_hybrid' });
    expect(evaluate({ ...circleK, cameras: ckBase.cameras }, zCK).score.red).toBeLessThan(95);
    const ckScore = evaluate({ ...circleK, cameras: ckKpi.cameras }, zCK).score;
    expect(ckScore.red).toBeGreaterThanOrEqual(95);
    expect(ckScore.yellow).toBeGreaterThanOrEqual(80);
    expect(ckKpi.diagnostics.finalScore).toBeCloseTo(655.8522728639972, 6);
    expect(ckKpi.cameras.map(c => [c.mount, Number(c.x.toFixed(4)), c.y, c.pan, c.tilt])).toEqual([
      ['ceiling', 5.2885, 5.5, 210, 35], ['ceiling', 12.0192, 5.5, 240, 35], ['ceiling', 4.3269, 5.5, 330, 35]
    ]);

    const mini = withManualCams(PRESETS[2]), zM = buildZones(mini);
    const profiles = Array.from({ length: 6 }, (_, i) => mini.cameras[i] ?? { ...mini.cameras[0], id: `CAM-0${i + 1}` });
    const minSol = minimumCamerasForTargets(mini, zM, profiles);
    expect(minSol.metTargets).toBe(true);
    expect(minSol.cameras.length).toBeLessThanOrEqual(3);
    expect(minSol.red).toBeGreaterThanOrEqual(95);
    expect(minSol.yellow).toBeGreaterThanOrEqual(80);
  });

  it('flags head-only occlusion behind 1.45m shelves and enforces 1.0m hand visibility in dualHeight mode', () => {
    const l = withManualCams(PRESETS[0]);
    const shelf = { id: 'mid-shelf', type: 'shelf' as const, label: 'Kệ 1.45m', x: 3.0, y: 1.5, w: 0.8, h: 3.0, elev: 1.45, angle: 0 };
    const single = { ...l, obstacles: [l.obstacles[0], shelf], cameras: [{ ...l.cameras[0], x: 0.2, y: 3.0, pan: 0, height: 2.6, tilt: 20 }] };
    const zones = buildZones(single);
    const stdEval = evaluate(single, zones);
    expect(stdEval.score.headOnlyCells).toBeGreaterThan(0);
    const dualLayout = { ...single, optimization: { algorithm: 'kpi_hybrid' as const, mounts: 'mixed' as const, dualHeight: true } };
    const dualEval = evaluate(dualLayout, zones);
    expect(dualEval.score.weighted).toBeLessThan(stdEval.score.weighted);
    // Headline 1.6m face KPI stays intact rather than dropping to 0% behind baseboard shadows
    expect(dualEval.score.red).toBe(stdEval.score.red);
    expect(dualEval.score.yellow).toBe(stdEval.score.yellow);
    expect(dualEval.score.handCoverage).toBeTypeOf('number');
    const opt = optimizeCameras(dualLayout, zones, 3, true);
    expect(opt.cameras).toHaveLength(3);
    expect(evaluate({ ...dualLayout, cameras: opt.cameras }, zones).score.headOnlyCells).toBeLessThan(stdEval.score.headOnlyCells!);
  });

  it('applies graded partial credit to 1.0m occluded cells and exempts bulky and outer-fade zones below W=3.0', () => {
    const redOccluded = dualEffectiveFactor(4.5, 260, 0, true);
    expect(redOccluded).toBeCloseTo(DUAL_HEIGHT_SCORING.redFaceShare, 4);
    const redObserved = dualEffectiveFactor(4.5, 260, 70, true);
    expect(redObserved).toBeGreaterThan(redOccluded);
    expect(redObserved).toBeLessThan(1.0);
    const yellowOccluded = dualEffectiveFactor(3.0, 140, 0, true);
    expect(yellowOccluded).toBeCloseTo(0.75 * DUAL_HEIGHT_SCORING.yellowFaceShare, 4);
    const outerFadeOccluded = dualEffectiveFactor(2.4, 260, 0, true);
    expect(outerFadeOccluded).toBeCloseTo(1.0, 4);
    const bulkyOccluded = dualEffectiveFactor(1.8, 260, 0, true);
    expect(bulkyOccluded).toBeCloseTo(1.0, 4);
  });

  it('spreads cameras spatially without stacking when optimizing high camera counts (K=16 and K=24 on 2000m²)', () => {
    const store = withManualCams(PRESETS[0]);
    const opt16 = optimizeCameras(store, buildZones(store), 16, true, { algorithm: 'kpi_hybrid' });
    expect(opt16.cameras).toHaveLength(16);
    const unique16 = new Set(opt16.cameras.map(c => `${c.x.toFixed(2)}_${c.y.toFixed(2)}`));
    expect(unique16.size).toBe(16);

    const mega = PRESETS.find(p => p.name.includes('2000 m²'))!;
    const opt24 = optimizeCameras(mega, buildZones(mega), 24, true, { algorithm: 'kpi_hybrid' });
    expect(opt24.cameras).toHaveLength(24);
    let minPair = Infinity;
    for (let i = 0; i < opt24.cameras.length; i++) {
      for (let j = i + 1; j < opt24.cameras.length; j++) {
        minPair = Math.min(minPair, Math.hypot(opt24.cameras[i].x - opt24.cameras[j].x, opt24.cameras[i].y - opt24.cameras[j].y));
      }
    }
    expect(minPair).toBeGreaterThanOrEqual(1.0);
  });

  it('places all 100 distributed ceiling and wall cameras with improved coverage on 2000 m² EXP 24 with heterogeneous profiles', () => {
    const mega = PRESETS.find(p => p.name.includes('2000 m²'))!;
    const zones = buildZones(mega);
    const profilesFor = (k: number) => Array.from({ length: k }, (_, i) => mega.cameras[i] ?? mega.cameras[0]);

    const opt40 = optimizeCameras(mega, zones, 40, true, { algorithm: 'kpi_hybrid', cameraProfiles: profilesFor(40) });
    const eval40 = evaluate({ ...mega, cameras: opt40.cameras }, zones);

    const opt100 = optimizeCameras(mega, zones, 100, true, { algorithm: 'kpi_hybrid', cameraProfiles: profilesFor(100) });
    const eval100 = evaluate({ ...mega, cameras: opt100.cameras }, zones);

    expect(opt100.cameras).toHaveLength(100);
    const unique100 = new Set(opt100.cameras.map(c => `${c.x.toFixed(2)}_${c.y.toFixed(2)}`));
    expect(unique100.size).toBeGreaterThanOrEqual(85);
    const ceilingCount = opt100.cameras.filter(c => c.mount === 'ceiling').length;
    expect(ceilingCount).toBeGreaterThanOrEqual(40);
    let minPair = Infinity;
    for (let i = 0; i < opt100.cameras.length; i++) {
      for (let j = i + 1; j < opt100.cameras.length; j++) {
        minPair = Math.min(minPair, Math.hypot(opt100.cameras[i].x - opt100.cameras[j].x, opt100.cameras[i].y - opt100.cameras[j].y));
      }
    }
    expect(minPair).toBeGreaterThanOrEqual(1.0);
    expect(eval100.score.weighted).toBeGreaterThan(eval40.score.weighted);
    expect(eval100.score.red).toBeGreaterThan(eval40.score.red);
  }, 15_000);
});
