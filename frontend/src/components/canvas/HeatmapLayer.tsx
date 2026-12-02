import { floorOutline, pointInFloor } from '../../core/footprint';
import { distToObs } from '../../core/geometry';
import { traceOutline } from './planDrawing';
import { memo, useLayoutEffect, useMemo, useRef } from 'react';
import type Konva from 'konva';
import { Group, Layer, Shape } from 'react-konva';
import type { Cell, Layout, Obstacle } from '../../types';
import { PlanAnnotationsLayer } from './PlanAnnotationsLayer';
import { DORI_COLOR, PAD, priorityBand, riskColor, shouldShowRiskWeight, type PriorityBand, type ViewMode } from './shared';
import { useOptRevealState } from '../SmoothLoadingOverlay';

const MIN_REVEAL_MS = 1150;
const MAX_REVEAL_MS = 3200;
const WAVE_PARTICLES = Array.from({ length: 24 }, (_, i) => ({
  angle: 0.04 + ((i + 0.5) / 24) * (Math.PI * 0.49),
  rOffset: ((i * 41) % 44) - 28,
  size: 4.5 + ((i * 19) % 10) * 0.45,
  tilt: ((i % 5) - 2) * 0.35,
  phase: i * 0.85,
}));

/** LAYER 2 — Heatmap DORI / Ma trận rủi ro. Một Shape duy nhất; đo thời gian vẽ vào drawMsRef (KPI ≤ 200 ms). */
export const HeatmapLayer = memo(function HeatmapLayer({ layout, cells, cellPx, view, drawMsRef, riskFilter, focusCell, showBoundaries, zoom, numberMasks, offsetX = 0, offsetY = 0 }: {
  layout: Layout;
  cells: Cell[]; cellPx: number; view: ViewMode; drawMsRef: { current: number };
  riskFilter: PriorityBand | null;
  focusCell: { r: number; c: number } | null; showBoundaries: boolean; zoom: number;
  numberMasks: { x: number; y: number; width: number; height: number }[];
  offsetX?: number; offsetY?: number;
}) {
  const cellsByPosition = useMemo(
    () => new Map(cells.map((cell) => [`${cell.r}_${cell.c}`, cell])),
    [cells]
  );
  const boundarySubCells = useMemo(() => {
    const pickOpenNeighbor = (r: number, c: number, sr: number, sc: number): Cell | undefined => {
      const dr = sr === 0 ? -1 : sr === 2 ? 1 : 0;
      const dc = sc === 0 ? -1 : sc === 2 ? 1 : 0;
      const candidates = [
        dc !== 0 ? cellsByPosition.get(`${r}_${c + dc}`) : undefined,
        dr !== 0 ? cellsByPosition.get(`${r + dr}_${c}`) : undefined,
        dr !== 0 && dc !== 0 ? cellsByPosition.get(`${r + dr}_${c + dc}`) : undefined,
        cellsByPosition.get(`${r}_${c - 1}`),
        cellsByPosition.get(`${r}_${c + 1}`),
        cellsByPosition.get(`${r - 1}_${c}`),
        cellsByPosition.get(`${r + 1}_${c}`),
      ];
      return candidates.find((n) => n && !n.solid);
    };

    const nearRadius = Math.max(layout.gridM * 0.9, 0.25);
    const nonMonitorRooms = (layout.rooms ?? []).filter((rm) => !rm.monitor);
    const solidObstacles = layout.obstacles
      .filter((o) => o.type !== 'entrance')
      .map((o) => {
        if (o.polygon && o.polygon.length >= 3) {
          return { o, minX: -Infinity, maxX: Infinity, minY: -Infinity, maxY: Infinity };
        }
        if (o.angle) {
          const pad = Math.hypot(o.w, o.h) * 0.5 + nearRadius;
          const ox = o.x + o.w / 2;
          const oy = o.y + o.h / 2;
          return { o, minX: ox - pad, maxX: ox + pad, minY: oy - pad, maxY: oy + pad };
        }
        return {
          o,
          minX: o.x - nearRadius,
          maxX: o.x + o.w + nearRadius,
          minY: o.y - nearRadius,
          maxY: o.y + o.h + nearRadius,
        };
      });

    const fills: Array<{ gridC: number; gridR: number; neighbor: Cell }> = [];
    for (const c of cells) {
      if (!c.solid) continue;
      const left = cellsByPosition.get(`${c.r}_${c.c - 1}`);
      const right = cellsByPosition.get(`${c.r}_${c.c + 1}`);
      const up = cellsByPosition.get(`${c.r - 1}_${c.c}`);
      const down = cellsByPosition.get(`${c.r + 1}_${c.c}`);
      const hasOpenAdj =
        (left !== undefined && !left.solid) ||
        (right !== undefined && !right.solid) ||
        (up !== undefined && !up.solid) ||
        (down !== undefined && !down.solid);
      if (!hasOpenAdj) continue;

      const cx = (c.c + 0.5) * layout.gridM;
      const cy = (c.r + 0.5) * layout.gridM;
      const nearObs: Obstacle[] = [];
      for (const entry of solidObstacles) {
        if (cx < entry.minX || cx > entry.maxX || cy < entry.minY || cy > entry.maxY) continue;
        if (distToObs(cx, cy, entry.o) <= nearRadius) nearObs.push(entry.o);
      }
      if (nearObs.length === 0) continue;

      for (let sr = 0; sr < 3; sr++) {
        for (let sc = 0; sc < 3; sc++) {
          const sx = (c.c + (sc + 0.5) / 3) * layout.gridM;
          const sy = (c.r + (sr + 0.5) / 3) * layout.gridM;
          if (layout.floorPolygon && !pointInFloor([sx, sy], layout.floorPolygon)) continue;
          if (nonMonitorRooms.some((rm) => pointInFloor([sx, sy], rm.polygon))) continue;
          if (nearObs.some((o) => distToObs(sx, sy, o) < 1e-9)) continue;
          const neighbor = pickOpenNeighbor(c.r, c.c, sr, sc);
          if (!neighbor) continue;
          fills.push({ gridC: c.c + sc / 3, gridR: c.r + sr / 3, neighbor });
        }
      }
    }
    return fills;
  }, [cells, cellsByPosition, layout.obstacles, layout.floorPolygon, layout.rooms, layout.gridM]);
  const layerRef = useRef<Konva.Layer>(null);
  const clipGroupRef = useRef<Konva.Group>(null);
  const cacheGroupRef = useRef<Konva.Group>(null);
  const waveShapeRef = useRef<Konva.Shape>(null);
  const waveStateRef = useRef<{ radius: number; t: number; elapsed: number; view: ViewMode }>({ radius: 0, t: 0, elapsed: 0, view });
  const { hold: holdReveal, seq: optRevealSeq } = useOptRevealState();
  const prevSeqRef = useRef<number>(optRevealSeq);
  const wasHeldRef = useRef<boolean>(false);
  const animatedViewsRef = useRef<Set<ViewMode>>(new Set());
  const areaM2 = Math.max(1, layout.widthM * layout.heightM);
  const revealDurationMs = Math.round(Math.min(MAX_REVEAL_MS, Math.max(MIN_REVEAL_MS, 820 + Math.sqrt(areaM2) * 28)));
  const W = layout.widthM * layout.pixelsPerMeter, H = layout.heightM * layout.pixelsPerMeter;
  useLayoutEffect(() => {
    const group = cacheGroupRef.current;
    if (!group || typeof group.cache !== 'function') return;
    try {
      group.clearCache();
      if (view === 'off' || W <= 0 || H <= 0) return;
      group.cache({ x: 0, y: 0, width: W, height: H, pixelRatio: 1 });
    } catch {
      // Ignore headless/JSDOM canvas cache errors in tests.
    }
  }, [layout, cells, cellPx, view, riskFilter, focusCell, showBoundaries, zoom, numberMasks, W, H, boundarySubCells]);

  useLayoutEffect(() => {
    const layer = layerRef.current;
    const clipGroup = clipGroupRef.current;
    const waveShape = waveShapeRef.current;
    if (!layer || !clipGroup || typeof layer.batchDraw !== 'function') return;
    const clearClip = () => {
      if (typeof clipGroup.clipFunc === 'function') {
        clipGroup.clipFunc(undefined as unknown as (ctx: CanvasRenderingContext2D) => void);
      }
      if (waveShape && typeof waveShape.visible === 'function') {
        waveShape.visible(false);
      }
      layer.batchDraw();
    };
    if (view === 'off' || W <= 0 || H <= 0 || import.meta.env.MODE === 'test' || typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
      prevSeqRef.current = optRevealSeq;
      wasHeldRef.current = false;
      clearClip();
      return;
    }
    if (holdReveal) {
      wasHeldRef.current = true;
      if (typeof clipGroup.clipFunc === 'function') {
        clipGroup.clipFunc((ctx) => {
          ctx.beginPath();
          ctx.rect(0, 0, 0, 0);
        });
      }
      if (waveShape && typeof waveShape.visible === 'function') {
        waveShape.visible(false);
      }
      layer.batchDraw();
      return;
    }
    const isOptReveal = wasHeldRef.current || prevSeqRef.current !== optRevealSeq;
    const isFirstVisit = !animatedViewsRef.current.has(view);
    const shouldAnimate = isOptReveal || isFirstVisit;
    prevSeqRef.current = optRevealSeq;
    wasHeldRef.current = false;
    animatedViewsRef.current.add(view);
    if (!shouldAnimate || typeof clipGroup.clipFunc !== 'function') {
      clearClip();
      return;
    }

    const maxR = Math.hypot(W, H) + 12;
    let start: number | null = null;
    let rafId = 0;
    clipGroup.clipFunc((ctx) => {
      ctx.beginPath();
      ctx.rect(0, 0, 0, 0);
    });
    if (waveShape && typeof waveShape.visible === 'function') {
      waveShape.visible(true);
    }
    layer.batchDraw();
    const tick = (now: number) => {
      if (start === null) start = now;
      const elapsed = now - start;
      const t = Math.min(1, elapsed / revealDurationMs);
      const eased = 1 - Math.pow(1 - t, 1.6);
      const radius = eased * maxR;
      waveStateRef.current = { radius, t, elapsed, view };
      clipGroup.clipFunc((ctx) => {
        ctx.beginPath();
        ctx.arc(0, 0, radius, 0, Math.PI * 2);
        ctx.closePath();
      });
      layer.batchDraw();
      if (t < 1) {
        rafId = window.requestAnimationFrame(tick);
      } else {
        clearClip();
      }
    };
    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [view, holdReveal, optRevealSeq, W, H, revealDurationMs]);

  return (
    <Layer ref={layerRef} x={PAD + offsetX} y={PAD + offsetY} listening={false}>
      <Group ref={clipGroupRef}>
        <Group ref={cacheGroupRef} clipFunc={ctx => traceOutline(ctx, floorOutline(layout), layout.pixelsPerMeter)}><Shape visible={view !== 'off'} sceneFunc={(ctx) => {
        const t0 = performance.now();
        let lastFill = '';
        let lastAlpha = -1;
        let hasHeadOnly = false;
        if (view === 'dori') {
          for (const c of cells) {
            if (c.solid) continue;
            const fill = DORI_COLOR[c.dori];
            if (fill !== lastFill) {
              ctx.setAttr('fillStyle', fill);
              lastFill = fill;
            }
            ctx.fillRect(c.c * cellPx, c.r * cellPx, cellPx, cellPx);
            if (c.headOnly) hasHeadOnly = true;
          }
          if (hasHeadOnly) {
            ctx.beginPath();
            for (const c of cells) {
              if (c.solid || !c.headOnly) continue;
              const x0 = c.c * cellPx, y0 = c.r * cellPx;
              ctx.moveTo(x0, y0 + cellPx);
              ctx.lineTo(x0 + cellPx, y0);
              ctx.moveTo(x0, y0 + cellPx * 0.5);
              ctx.lineTo(x0 + cellPx * 0.5, y0);
              ctx.moveTo(x0 + cellPx * 0.5, y0 + cellPx);
              ctx.lineTo(x0 + cellPx, y0 + cellPx * 0.5);
            }
            ctx.setAttr('strokeStyle', 'rgba(217,119,6,.55)');
            ctx.setAttr('lineWidth', 1);
            ctx.stroke();
          }
        } else {
          for (const c of cells) {
            if (c.solid) continue;
            const band = priorityBand(c.w);
            const alpha = riskFilter && band !== riskFilter ? 0.12 : 1;
            if (alpha !== lastAlpha) {
              ctx.setAttr('globalAlpha', alpha);
              lastAlpha = alpha;
            }
            const fill = riskColor(c.w);
            if (fill !== lastFill) {
              ctx.setAttr('fillStyle', fill);
              lastFill = fill;
            }
            ctx.fillRect(c.c * cellPx, c.r * cellPx, cellPx, cellPx);
            if (shouldShowRiskWeight(c.w, layout.gridM)) {
              const lx = c.c * cellPx, ly = c.r * cellPx;
              const labelBlocked = numberMasks.some((mask) =>
                lx < mask.x + mask.width && lx + cellPx > mask.x &&
                ly < mask.y + mask.height && ly + cellPx > mask.y
              );
              if (!labelBlocked) {
                ctx.setAttr('font', `700 ${Math.min(12 / zoom, cellPx * 0.32)}px "Segoe UI", sans-serif`);
                ctx.setAttr('textAlign', 'center');
                ctx.setAttr('textBaseline', 'middle');
                ctx.setAttr('lineWidth', 2.5);
                ctx.setAttr('strokeStyle', 'rgba(255,254,247,.9)');
                ctx.strokeText(c.w.toFixed(1), (c.c + 0.5) * cellPx, (c.r + 0.5) * cellPx);
                ctx.setAttr('fillStyle', '#594e37');
                lastFill = '#594e37';
                ctx.fillText(c.w.toFixed(1), (c.c + 0.5) * cellPx, (c.r + 0.5) * cellPx);
              }
            }
          }
          if (lastAlpha !== 1) ctx.setAttr('globalAlpha', 1);
        }
        if (view === 'risk' && showBoundaries) {
          ctx.beginPath();
          for (const c of cells) {
            if (c.solid) continue;
            const right = cellsByPosition.get(`${c.r}_${c.c + 1}`);
            const below = cellsByPosition.get(`${c.r + 1}_${c.c}`);
            if (right && !right.solid && priorityBand(c.w) !== priorityBand(right.w)) {
              ctx.moveTo((c.c + 1) * cellPx, c.r * cellPx);
              ctx.lineTo((c.c + 1) * cellPx, (c.r + 1) * cellPx);
            }
            if (below && !below.solid && priorityBand(c.w) !== priorityBand(below.w)) {
              ctx.moveTo(c.c * cellPx, (c.r + 1) * cellPx);
              ctx.lineTo((c.c + 1) * cellPx, (c.r + 1) * cellPx);
            }
          }
          ctx.setAttr('strokeStyle', 'rgba(112,92,58,.35)');
          ctx.setAttr('lineWidth', 1);
          ctx.stroke();
        }
        if (focusCell && view === 'risk') {
          ctx.setAttr('strokeStyle', 'rgba(9,18,23,.9)');
          ctx.setAttr('lineWidth', 4);
          ctx.strokeRect(focusCell.c * cellPx, focusCell.r * cellPx, cellPx, cellPx);
          ctx.setAttr('strokeStyle', '#fff');
          ctx.setAttr('lineWidth', 1.5);
          ctx.strokeRect(focusCell.c * cellPx + 1, focusCell.r * cellPx + 1, cellPx - 2, cellPx - 2);
        }
        // Sub-grid 3x3 visual fill for partial boundary cells around furniture so aisles have no patchy holes
        const subStepPx = cellPx / 3;
        for (const item of boundarySubCells) {
          const { neighbor } = item;
          if (view === 'dori') {
            const fill = DORI_COLOR[neighbor.dori];
            if (fill !== lastFill) {
              ctx.setAttr('fillStyle', fill);
              lastFill = fill;
            }
          } else {
            const band = priorityBand(neighbor.w);
            const alpha = riskFilter && band !== riskFilter ? 0.12 : 1;
            if (alpha !== lastAlpha) {
              ctx.setAttr('globalAlpha', alpha);
              lastAlpha = alpha;
            }
            const fill = riskColor(neighbor.w);
            if (fill !== lastFill) {
              ctx.setAttr('fillStyle', fill);
              lastFill = fill;
            }
          }
          ctx.fillRect(item.gridC * cellPx, item.gridR * cellPx, subStepPx + 0.4, subStepPx + 0.4);
        }
        if (lastAlpha !== 1) ctx.setAttr('globalAlpha', 1);
        drawMsRef.current = performance.now() - t0;
      }} /></Group>
      </Group>
      <Group clipFunc={ctx => traceOutline(ctx, floorOutline(layout), layout.pixelsPerMeter)}>
        <Shape
          ref={waveShapeRef}
          visible={false}
          listening={false}
          sceneFunc={(ctx) => {
            const { radius, t, elapsed, view: activeView } = waveStateRef.current;
            if (radius <= 2 || t >= 1 || activeView === 'off') return;
            const fade = Math.min(1, t * 4.5) * (1 - Math.pow(t, 2.4));
            if (fade <= 0.01) return;
            const isRisk = activeView === 'risk';
            const glowRgb = isRisk ? '245, 178, 72' : '52, 211, 153';
            const coreRgb = isRisk ? '255, 240, 190' : '187, 255, 224';
            const leafRgb = isRisk ? '253, 214, 120' : '110, 231, 183';
            const nativeCtx = (ctx as unknown as { _context?: CanvasRenderingContext2D })._context;
            if (nativeCtx && typeof nativeCtx.createRadialGradient === 'function') {
              const innerR = Math.max(0, radius - 58);
              const outerR = radius + 22;
              const grad = nativeCtx.createRadialGradient(0, 0, innerR, 0, 0, outerR);
              grad.addColorStop(0, `rgba(${glowRgb}, 0)`);
              grad.addColorStop(0.58, `rgba(${glowRgb}, ${(0.42 * fade).toFixed(3)})`);
              grad.addColorStop(0.78, `rgba(${coreRgb}, ${(0.76 * fade).toFixed(3)})`);
              grad.addColorStop(1, `rgba(${glowRgb}, 0)`);
              nativeCtx.save();
              nativeCtx.beginPath();
              nativeCtx.arc(0, 0, outerR, 0, Math.PI * 0.55);
              nativeCtx.arc(0, 0, innerR, Math.PI * 0.55, 0, true);
              nativeCtx.closePath();
              nativeCtx.fillStyle = grad;
              nativeCtx.fill();
              nativeCtx.restore();
            }
            ctx.beginPath();
            ctx.arc(0, 0, radius, 0, Math.PI * 0.55);
            ctx.setAttr('strokeStyle', `rgba(${coreRgb}, ${(0.88 * fade).toFixed(3)})`);
            ctx.setAttr('lineWidth', 2.8);
            ctx.stroke();

            if (nativeCtx) {
              for (const p of WAVE_PARTICLES) {
                const pr = radius + p.rOffset + Math.sin(elapsed * 0.005 + p.phase) * 5;
                if (pr <= 4) continue;
                const px = Math.cos(p.angle) * pr;
                const py = Math.sin(p.angle) * pr;
                const pAlpha = (0.55 + 0.45 * (0.5 + 0.5 * Math.sin(elapsed * 0.007 + p.phase))) * fade;
                const rot = p.angle + p.tilt + Math.sin(elapsed * 0.0045 + p.phase) * 0.45;
                const s = p.size;
                nativeCtx.save();
                nativeCtx.translate(px, py);
                nativeCtx.rotate(rot);
                // Soft glow halo around leaf
                nativeCtx.beginPath();
                nativeCtx.arc(0, 0, s * 1.45, 0, Math.PI * 2);
                nativeCtx.fillStyle = `rgba(${glowRgb}, ${(pAlpha * 0.28).toFixed(3)})`;
                nativeCtx.fill();
                // Leaf silhouette
                nativeCtx.beginPath();
                nativeCtx.moveTo(-s, 0);
                nativeCtx.quadraticCurveTo(0, -s * 0.72, s, 0);
                nativeCtx.quadraticCurveTo(0, s * 0.72, -s, 0);
                nativeCtx.closePath();
                nativeCtx.fillStyle = `rgba(${leafRgb}, ${pAlpha.toFixed(3)})`;
                nativeCtx.fill();
                // Delicate center vein
                nativeCtx.beginPath();
                nativeCtx.moveTo(-s * 0.75, 0);
                nativeCtx.lineTo(s * 0.75, 0);
                nativeCtx.strokeStyle = `rgba(${coreRgb}, ${(pAlpha * 0.85).toFixed(3)})`;
                nativeCtx.lineWidth = 0.9;
                nativeCtx.stroke();
                nativeCtx.restore();
              }
            }
          }}
        />
      </Group>
      <PlanAnnotationsLayer layout={layout} showWalkways={view === 'off'} />
    </Layer>
  );
});
