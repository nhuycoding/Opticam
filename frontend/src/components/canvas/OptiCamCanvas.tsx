import { floorOutline, pointInFloor, projectToSegment } from '../../core/footprint';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Circle, Group, Image as KonvaImage, Layer, Line, Rect, Stage, Text } from 'react-konva';
import type Konva from 'konva';
import type { Camera, Cell, Layout, Obstacle, Person, RiskStroke, Weight } from '../../types';
import { buildObstacleFromDraft, buildWallObstacle, type PlacementDraft } from '../../core/editor';
import { clamp, distToObs, round2, wallAnchors, type Pt } from '../../core/geometry';
import { assessPersonAt, obstacleRiskWmax, riskWeightAt, RISK_DEFAULTS } from '../../core/optics';
import { canPlacePerson } from '../../core/person';
import { BaseGridLayer } from './BaseGridLayer';
import { CameraNode } from './CameraNode';
import { HeatmapLayer } from './HeatmapLayer';
import { ObstacleNode } from './ObstacleNode';
import { PersonNode } from './PersonNode';
import { PersonInfo } from './PersonInfo';
import { HANDLE, PAD, priorityColor, riskColor, type PriorityBand, type Segment, type Selection, type Tool, type ViewMode } from './shared';
import { RiskLegend } from './RiskLegend';
import { cameraNumber, ceilingHeightFor } from '../../core/camera';
import { publishLoadingSlot } from '../SmoothLoadingOverlay';

export interface CanvasProps {
  readOnly?: boolean;
  layout: Layout; cells: Cell[]; view: ViewMode; tool: Tool; brush: Weight | null; selected: Selection;
  riskFilter: PriorityBand | null; focusCell: { r: number; c: number } | null;
  onRiskFilter: (filter: PriorityBand | null) => void;
  showGrid: boolean; showAnchors: boolean; measure: Segment; stageRef: React.RefObject<Konva.Stage>; drawMsRef: { current: number };
  onCamera: (c: Camera) => void; onObstacle: (o: Obstacle) => void; onPaint: (strokes: RiskStroke[]) => void;
  people: Person[]; onAddPerson: (x: number, y: number) => void; onPerson: (person: Person) => void; onInvalidPerson: () => void;
  onSelect: (s: Selection) => void; onRotate: (dir: 1 | -1) => void; onMeasure: (s: Segment) => void;
  placing?: PlacementDraft | null;
  onPlaceObstacle?: (obstacle: Obstacle) => void;
  onCancelPlacing?: () => void;
  onAutoPlace?: () => void;
  onRotatePlacing?: (dir: 1 | -1) => void;
  onBuildWall?: (obstacle: Obstacle) => void;
  onCompletePolygon?: (points: Pt[]) => void;
  onExitTool?: () => void;
  underlayUrl?: string | null;
  highlightedRoomId?: string | null;
}

/** Ghép 4 Konva Layer + công cụ cọ rủi ro, đo khoảng cách, tooltip PPM. */
export function OptiCamCanvas(p: CanvasProps) {
  const { layout: L } = p, ppm = L.pixelsPerMeter, cellPx = L.gridM * ppm, cols = Math.round(L.widthM / L.gridM);
  const [hover, setHover] = useState<{
    cell: Cell; x: number; y: number; worldX: number; worldY: number;
    source: string; distance: number | null;
  } | null>(null);
  const painting = useRef(false), measuring = useRef(false);
  const panStart = useRef<{ x: number; y: number; panX: number; panY: number; dx: number; dy: number } | null>(null);
  const zoomSyncTimer = useRef<number | null>(null);
  const zoomLabelRef = useRef<HTMLSpanElement>(null);
  const stageWrapRef = useRef<HTMLDivElement>(null);
  const zoomPreviewRef = useRef<{ absZoom: number; absPanX: number; absPanY: number } | null>(null);
  const lastPaintPoint = useRef<[number, number] | null>(null);
  const viewportRef = useRef<HTMLDivElement>(null);
  const [stage25d, setStage25d] = useState(4);
  const prevHeavyLayoutRef = useRef<string>('');
  const prevHeavyOverlayRef = useRef<string>('');
  const isHeavyLayout = p.cells.length > 2000 || L.obstacles.length > 40 || L.cameras.length > 25;

  useEffect(() => {
    const layoutKey = `${L.name}:${L.widthM}:${L.heightM}:${L.obstacles.length}:${p.showGrid}`;
    const overlayKey = `${p.view}:${L.cameras.length}:${p.cells.length}`;
    const layoutChanged = prevHeavyLayoutRef.current !== '' && prevHeavyLayoutRef.current !== layoutKey;
    const overlayChanged = prevHeavyOverlayRef.current !== '' && prevHeavyOverlayRef.current !== overlayKey;
    prevHeavyLayoutRef.current = layoutKey;
    prevHeavyOverlayRef.current = overlayKey;
    if (!isHeavyLayout || (!layoutChanged && !overlayChanged) || import.meta.env.MODE === 'test') {
      setStage25d(4);
      publishLoadingSlot('canvas25d', null);
      return;
    }
    let cancelled = false;
    const timers: number[] = [];
    const rafs: number[] = [];
    const schedule = (fn: () => void, ms = 16) => {
      const rafId = window.requestAnimationFrame(() => {
        if (cancelled) return;
        const id = window.setTimeout(() => { if (!cancelled) fn(); }, ms);
        timers.push(id);
      });
      rafs.push(rafId);
    };
    if (layoutChanged) {
      setStage25d(1);
      publishLoadingSlot('canvas25d', { label: 'Đang dựng nền & phân khu 2.5D…', pct: 25 });
      schedule(() => {
        setStage25d(2);
        publishLoadingSlot('canvas25d', { label: 'Đang bố trí kệ & nội thất 2.5D…', pct: 52 });
        schedule(() => {
          setStage25d(3);
          publishLoadingSlot('canvas25d', { label: 'Đang nạp vùng phủ DORI & camera…', pct: 78 });
          schedule(() => {
            setStage25d(4);
            publishLoadingSlot('canvas25d', { label: 'Hoàn tất sơ đồ 2.5D…', pct: 85 });
            schedule(() => publishLoadingSlot('canvas25d', null), 90);
          }, 18);
        }, 18);
      }, 18);
    } else {
      const overlayLabel = p.view === 'dori'
        ? 'Đang phủ vùng DORI lên 2.5D…'
        : p.view === 'risk'
          ? 'Đang cập nhật bản đồ rủi ro 2.5D…'
          : 'Đang hiển thị camera lên 2.5D…';
      setStage25d(2);
      publishLoadingSlot('canvas25d', { label: overlayLabel, pct: 45 });
      schedule(() => {
        setStage25d(3);
        publishLoadingSlot('canvas25d', { label: overlayLabel, pct: 78 });
        schedule(() => {
          setStage25d(4);
          publishLoadingSlot('canvas25d', { label: 'Hoàn tất hiển thị 2.5D…', pct: 85 });
          schedule(() => publishLoadingSlot('canvas25d', null), 80);
        }, 18);
      }, 18);
    }
    return () => {
      cancelled = true;
      timers.forEach((id) => window.clearTimeout(id));
      rafs.forEach((id) => window.cancelAnimationFrame(id));
      publishLoadingSlot('canvas25d', null);
    };
  }, [isHeavyLayout, L.name, L.widthM, L.heightM, L.obstacles.length, L.cameras.length, p.cells.length, p.view, p.showGrid]);
  const [viewport, setViewport] = useState({ width: 640, height: 440 });
  const worldWidth = L.widthM * ppm + PAD * 2, worldHeight = L.heightM * ppm + PAD * 2;
  const [zoom, setZoom] = useState(1), [pan, setPan] = useState({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState(false);
  const [placeCursor, setPlaceCursor] = useState<[number, number] | null>(null);
  const [wallStart, setWallStart] = useState<Pt | null>(null);
  const [wallCursor, setWallCursor] = useState<Pt | null>(null);
  const [wallHeight, setWallHeight] = useState<number>(() => ceilingHeightFor(L));
  const [wallOrtho, setWallOrtho] = useState(false);
  const [wallChain, setWallChain] = useState(true);
  const [polyPts, setPolyPts] = useState<Pt[]>([]);
  const [polyCursor, setPolyCursor] = useState<Pt | null>(null);
  const [personCursor, setPersonCursor] = useState<Pt | null>(null);
  const [underlayImg, setUnderlayImg] = useState<HTMLImageElement | null>(null);
  const ceilingH = ceilingHeightFor(L);

  useEffect(() => {
    if (!p.underlayUrl || typeof window === 'undefined') {
      setUnderlayImg(null);
      return;
    }
    let active = true;
    const img = new window.Image();
    img.onload = () => { if (active) setUnderlayImg(img); };
    img.onerror = () => { if (active) setUnderlayImg(null); };
    img.src = p.underlayUrl;
    return () => { active = false; };
  }, [p.underlayUrl]);

  useEffect(() => { if (!p.placing) setPlaceCursor(null); }, [p.placing]);
  useEffect(() => {
    setWallHeight((prev) => Math.min(ceilingH, Math.max(0.4, prev)));
  }, [ceilingH]);
  useEffect(() => {
    if (p.tool !== 'wall') { setWallStart(null); setWallCursor(null); }
    if (p.tool !== 'polygon') { setPolyPts([]); setPolyCursor(null); }
    if (p.tool !== 'person') setPersonCursor(null);
  }, [p.tool]);

  const { snapEndpoints, snapSegments } = useMemo(() => {
    const outline = floorOutline(L);
    const pts: Pt[] = [...outline];
    const segs: [Pt, Pt][] = outline.map((pt, i) => [pt, outline[(i + 1) % outline.length]]);
    for (const obs of L.obstacles) {
      if (obs.fixture !== 'partition') continue;
      const radAngle = (obs.angle * Math.PI) / 180;
      const cx = obs.x + obs.w / 2;
      const cy = obs.y + obs.h / 2;
      const half = obs.w / 2;
      const p1: Pt = [cx - half * Math.cos(radAngle), cy - half * Math.sin(radAngle)];
      const p2: Pt = [cx + half * Math.cos(radAngle), cy + half * Math.sin(radAngle)];
      pts.push(p1, p2);
      segs.push([p1, p2]);
    }
    return { snapEndpoints: pts, snapSegments: segs };
  }, [L]);

  const snapWallPoint = useCallback((raw: Pt, anchor: Pt | null): Pt => {
    let x = round2(clamp(Math.round(raw[0] * 10) / 10, 0, L.widthM));
    let y = round2(clamp(Math.round(raw[1] * 10) / 10, 0, L.heightM));
    if (anchor && wallOrtho) {
      const dx = x - anchor[0];
      const dy = y - anchor[1];
      const len = Math.hypot(dx, dy);
      if (len >= 0.15) {
        const snappedAngle = (Math.round((Math.atan2(dy, dx) * 180) / Math.PI / 45) * 45 * Math.PI) / 180;
        x = round2(clamp(anchor[0] + len * Math.cos(snappedAngle), 0, L.widthM));
        y = round2(clamp(anchor[1] + len * Math.sin(snappedAngle), 0, L.heightM));
      }
    }
    let bestDist = 0.24;
    let snappedToEndpoint = false;
    for (const pt of snapEndpoints) {
      const d = Math.hypot(x - pt[0], y - pt[1]);
      if (d < bestDist) {
        bestDist = d;
        x = round2(pt[0]);
        y = round2(pt[1]);
        snappedToEndpoint = true;
      }
    }
    if (!snappedToEndpoint) {
      let bestSegDist = 0.28;
      for (const [sa, sb] of snapSegments) {
        const vx = sb[0] - sa[0], vy = sb[1] - sa[1];
        const len2 = vx * vx + vy * vy;
        if (len2 < 1e-9) continue;
        const t = clamp(((raw[0] - sa[0]) * vx + (raw[1] - sa[1]) * vy) / len2, 0, 1);
        const px = sa[0] + t * vx, py = sa[1] + t * vy;
        const d = Math.hypot(raw[0] - px, raw[1] - py);
        if (d < bestSegDist) {
          bestSegDist = d;
          x = round2(px);
          y = round2(py);
        }
      }
    }
    return [x, y];
  }, [L.widthM, L.heightM, snapEndpoints, snapSegments, wallOrtho]);

  const snapPolyPoint = useCallback((raw: Pt): Pt => {
    const step = Math.max(0.25, Math.min(L.gridM, 0.5));
    return [
      round2(clamp(Math.round(raw[0] / step) * step, 0, L.widthM)),
      round2(clamp(Math.round(raw[1] / step) * step, 0, L.heightM)),
    ];
  }, [L.gridM, L.widthM, L.heightM]);

  const anchors = useMemo(() => wallAnchors(L.widthM, L.heightM, L.gridM, L.floorPolygon), [L.widthM, L.heightM, L.gridM, L.floorPolygon]);
  const labelScale = 1 / Math.max(.55, zoom);
  const ghost = useMemo(() => {
    if (!p.placing || !placeCursor) return null;
    const built = buildObstacleFromDraft(L, p.placing, placeCursor[0], placeCursor[1]);
    const obs = built.obstacle;
    const cx = obs.x + obs.w / 2;
    const cy = obs.y + obs.h / 2;
    const centerToWall = Math.min(...snapSegments.map(([a, b]) => projectToSegment([cx, cy], a, b).distance));
    const wallGap = Math.max(0, round2(centerToWall - Math.min(obs.w, obs.h) / 2));
    return { ...built, wallGap };
  }, [p.placing, placeCursor, L, snapSegments]);
  const wallPreview = useMemo(
    () => (p.tool === 'wall' && wallStart && wallCursor ? buildWallObstacle(L, wallStart, wallCursor, { elev: wallHeight }) : null),
    [p.tool, wallStart, wallCursor, L, wallHeight]
  );
  const numberMasks = useMemo(() => {
    const masks = L.cameras.map(camera => ({ x: camera.x * ppm - 24 * labelScale, y: camera.y * ppm - 24 * labelScale, width: 48 * labelScale, height: 48 * labelScale }));
    const camera = p.selected?.kind === 'cam' ? L.cameras.find(camera => camera.id === p.selected?.id) : undefined;
    if (camera) {
      const angle = camera.pan * Math.PI / 180;
      masks.push({ x: camera.x * ppm + HANDLE * Math.cos(angle) - 9 * labelScale, y: camera.y * ppm + HANDLE * Math.sin(angle) - 9 * labelScale, width: 18 * labelScale, height: 18 * labelScale });
    }
    return masks;
  }, [L.cameras, ppm, p.selected, labelScale]);
  const lock = p.readOnly || p.tool === 'measure' || p.tool === 'wall' || p.tool === 'polygon' || p.brush !== null || Boolean(p.placing); // khoá kéo thả khi đang cọ/đo/đặt đồ/dựng tường

  useEffect(() => {
    const element = viewportRef.current;
    if (!element) return;
    let timer = 0;
    let hasMeasured = false;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width <= 0 || entry.contentRect.height <= 0) return;
      const nextW = Math.floor(entry.contentRect.width);
      const nextH = Math.floor(entry.contentRect.height);
      if (!hasMeasured) {
        hasMeasured = true;
        setViewport({ width: nextW, height: nextH });
        return;
      }
      if (timer) window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        timer = 0;
        setViewport({ width: nextW, height: nextH });
      }, 60);
    });
    observer.observe(element);
    return () => {
      if (timer) window.clearTimeout(timer);
      observer.disconnect();
    };
  }, []);

  const fitView = useCallback(() => {
    const fitScale = Math.min(1.35, (viewport.width - 84) / worldWidth, (viewport.height - 64) / worldHeight);
    setZoom(fitScale);
    setPan({ x: 32 + (viewport.width - worldWidth * fitScale) / 2, y: (viewport.height - worldHeight * fitScale) / 2 });
  }, [viewport.width, viewport.height, worldWidth, worldHeight]);

  useEffect(() => { fitView(); setHover(null); }, [fitView, L.name]);

  useEffect(() => {
    if (!p.focusCell || !p.stageRef.current) return;
    const stage = p.stageRef.current, nextZoom = Math.max(zoom, 1.35);
    const targetX = PAD + (p.focusCell.c + 0.5) * cellPx, targetY = PAD + (p.focusCell.r + 0.5) * cellPx;
    setZoom(nextZoom);
    setPan({ x: viewport.width / 2 - targetX * nextZoom, y: viewport.height / 2 - targetY * nextZoom });
  }, [p.focusCell, cellPx, viewport.width, viewport.height]);

  useEffect(() => () => {
    if (zoomSyncTimer.current !== null) window.clearTimeout(zoomSyncTimer.current);
  }, []);

  const bufX = viewport.width > 0 ? Math.round(viewport.width * 0.5) : 0;
  const bufY = viewport.height > 0 ? Math.round(viewport.height * 0.5) : 0;

  const zoomAt = (factor: number, anchor?: { x: number; y: number }) => {
    const stage = p.stageRef.current;
    if (!stage) return;
    const position = anchor ?? { x: viewport.width / 2, y: viewport.height / 2 };
    const curAbsZoom = zoomPreviewRef.current?.absZoom ?? zoom;
    const curAbsPanX = zoomPreviewRef.current?.absPanX ?? pan.x;
    const curAbsPanY = zoomPreviewRef.current?.absPanY ?? pan.y;
    const absZoom = Math.max(0.05, Math.min(2.5, curAbsZoom * factor));
    const worldX = (position.x - curAbsPanX) / curAbsZoom;
    const worldY = (position.y - curAbsPanY) / curAbsZoom;
    const absPanX = position.x - worldX * absZoom;
    const absPanY = position.y - worldY * absZoom;
    zoomPreviewRef.current = { absZoom, absPanX, absPanY };

    if (stageWrapRef.current) {
      const s = absZoom / zoom;
      const tx = absPanX - s * pan.x;
      const ty = absPanY - s * pan.y;
      stageWrapRef.current.style.transform = `translate3d(${tx}px, ${ty}px, 0) scale(${s})`;
    }
    if (zoomLabelRef.current) zoomLabelRef.current.textContent = `${Math.round(absZoom * 100)}%`;
    if (zoomSyncTimer.current !== null) window.clearTimeout(zoomSyncTimer.current);
    zoomSyncTimer.current = window.setTimeout(() => {
      zoomSyncTimer.current = null;
      const pending = zoomPreviewRef.current;
      zoomPreviewRef.current = null;
      if (stageWrapRef.current) stageWrapRef.current.style.transform = '';
      if (!pending) return;
      setZoom(pending.absZoom);
      setPan({ x: pending.absPanX, y: pending.absPanY });
    }, 120);
  };

  const resetView = () => { setZoom(1); setPan({ x: (viewport.width - worldWidth) / 2, y: (viewport.height - worldHeight) / 2 }); };

  const stagePosition = (e: Konva.KonvaEventObject<PointerEvent>) => {
    const stage = e.target.getStage(), pointer = stage?.getPointerPosition();
    if (!stage || !pointer) return null;
    return { x: (pointer.x - stage.x()) / stage.scaleX(), y: (pointer.y - stage.y()) / stage.scaleY() };
  };

  const meters = (e: Konva.KonvaEventObject<PointerEvent>): [number, number] | null => {
    const pos = stagePosition(e);
    return pos ? [round2((pos.x - PAD) / ppm), round2((pos.y - PAD) / ppm)] : null;
  };
  const cellAt = (e: Konva.KonvaEventObject<PointerEvent>) => {
    const m = meters(e), world = stagePosition(e), rect = viewportRef.current?.getBoundingClientRect();
    if (!m || !world || !rect || (L.floorPolygon && !pointInFloor(m, L.floorPolygon))) return null;
    const c = Math.floor(m[0] / L.gridM), r = Math.floor(m[1] / L.gridM);
    return c < 0 || r < 0 || c >= cols || r * cols + c >= p.cells.length ? null : {
      r, c, world, x: e.evt.clientX - rect.left, y: e.evt.clientY - rect.top, cell: p.cells[r * cols + c]
    };
  };
  const paintAt = (e: Konva.KonvaEventObject<PointerEvent>) => {
    if (p.readOnly || !p.brush) return;
    const point = meters(e);
    if (!point || (L.floorPolygon && !pointInFloor(point, L.floorPolygon)) || point[0] < 0 || point[1] < 0 || point[0] > L.widthM || point[1] > L.heightM) return;
    const radius = Math.max(0.05, L.gridM / Math.SQRT2);
    const previous = lastPaintPoint.current;
    const distance = previous ? Math.hypot(point[0] - previous[0], point[1] - previous[1]) : 0;
    const steps = previous ? Math.max(1, Math.ceil(distance / radius)) : 0;
    const strokes: RiskStroke[] = [];
    if (!previous) strokes.push({ x: point[0], y: point[1], radius, weight: p.brush });
    else for (let i = 1; i <= steps; i++) {
      const t = i / steps;
      const x = previous[0] + (point[0] - previous[0]) * t;
      const y = previous[1] + (point[1] - previous[1]) * t;
      if (x >= 0 && y >= 0 && x <= L.widthM && y <= L.heightM) strokes.push({ x, y, radius, weight: p.brush });
    }
    if (strokes.length) p.onPaint(strokes);
    lastPaintPoint.current = point;
  };
  const onDown = (e: Konva.KonvaEventObject<PointerEvent>) => {
    if (p.placing && !p.readOnly) return;
    if (e.target === e.target.getStage()) {
      p.onSelect(null);
      if (p.tool === 'select' && p.brush === null) {
        if (zoomSyncTimer.current !== null) {
          window.clearTimeout(zoomSyncTimer.current);
          zoomSyncTimer.current = null;
        }
        if (zoomPreviewRef.current) {
          const pending = zoomPreviewRef.current;
          zoomPreviewRef.current = null;
          if (stageWrapRef.current) stageWrapRef.current.style.transform = '';
          setZoom(pending.absZoom);
          setPan({ x: pending.absPanX, y: pending.absPanY });
          panStart.current = { x: e.evt.clientX, y: e.evt.clientY, panX: pending.absPanX, panY: pending.absPanY, dx: 0, dy: 0 };
        } else {
          panStart.current = { x: e.evt.clientX, y: e.evt.clientY, panX: pan.x, panY: pan.y, dx: 0, dy: 0 };
        }
        setIsPanning(true);
      }
    }
    if (p.tool === 'measure') { const m = meters(e); if (m) { measuring.current = true; p.onMeasure({ a: m, b: m }); } return; }
    if (p.brush) { painting.current = true; lastPaintPoint.current = null; paintAt(e); }
  };
  const onClick = (e: Konva.KonvaEventObject<PointerEvent>) => {
    if (p.placing && !p.readOnly) {
      const point = meters(e);
      if (!point) return;
      const preview = buildObstacleFromDraft(L, p.placing, point[0], point[1]);
      if (preview.valid) p.onPlaceObstacle?.(preview.obstacle);
      return;
    }
    if (p.tool === 'wall' && !p.readOnly) {
      const raw = meters(e);
      if (!raw) return;
      const snapped = snapWallPoint(raw, wallStart);
      if (!wallStart) {
        setWallStart(snapped);
        setWallCursor(snapped);
        return;
      }
      const preview = buildWallObstacle(L, wallStart, snapped, { elev: wallHeight });
      if (preview.valid) {
        p.onBuildWall?.(preview.obstacle);
        if (wallChain) {
          setWallStart(snapped);
          setWallCursor(snapped);
        } else {
          setWallStart(null);
          setWallCursor(null);
        }
      }
      return;
    }
    if (p.tool === 'polygon' && !p.readOnly) {
      const raw = meters(e);
      if (!raw) return;
      const pt = snapPolyPoint(raw);
      if (polyPts.length >= 3 && Math.hypot(pt[0] - polyPts[0][0], pt[1] - polyPts[0][1]) < 0.35) {
        p.onCompletePolygon?.(polyPts);
        return;
      }
      if (!polyPts.length || Math.hypot(pt[0] - polyPts[polyPts.length - 1][0], pt[1] - polyPts[polyPts.length - 1][1]) >= 0.2) {
        setPolyPts((cur) => [...cur, pt]);
      }
      return;
    }
    if (p.readOnly || p.tool !== 'person' || e.target.findAncestor('.person-node', true)) return;
    const point = meters(e);
    if (!point || (L.floorPolygon && !pointInFloor(point, L.floorPolygon)) || point[0] < 0 || point[1] < 0 || point[0] > L.widthM || point[1] > L.heightM) return;
    if (canPlacePerson(point[0], point[1], L.widthM, L.heightM, L.obstacles, L.floorPolygon)) p.onAddPerson(point[0], point[1]);
    else p.onInvalidPerson();
  };
  const hoverRafRef = useRef<number | null>(null);
  const hoverCacheRef = useRef<{ key: string; r: number; c: number; source: string; distance: number | null } | null>(null);
  useEffect(() => () => { if (hoverRafRef.current !== null) window.cancelAnimationFrame(hoverRafRef.current); }, []);
  const onMove = (e: Konva.KonvaEventObject<PointerEvent>) => {
    if (p.placing && !p.readOnly) {
      const m = meters(e);
      if (m) setPlaceCursor(m);
      if (hover) setHover(null);
      return;
    }
    if (p.tool === 'wall' && !p.readOnly) {
      const raw = meters(e);
      if (raw) setWallCursor(snapWallPoint(raw, wallStart));
      if (hover) setHover(null);
      return;
    }
    if (p.tool === 'polygon' && !p.readOnly) {
      const raw = meters(e);
      if (raw) setPolyCursor(snapPolyPoint(raw));
      if (hover) setHover(null);
      return;
    }
    if (p.tool === 'person' && !p.readOnly) {
      const raw = meters(e);
      if (raw) setPersonCursor(raw);
      if (hover) setHover(null);
      return;
    }
    if (panStart.current) {
      const start = panStart.current;
      const dx = e.evt.clientX - start.x, dy = e.evt.clientY - start.y;
      start.dx = dx;
      start.dy = dy;
      if (stageWrapRef.current) stageWrapRef.current.style.transform = `translate3d(${dx}px, ${dy}px, 0)`;
      if (hover) setHover(null);
      return;
    }
    const h = cellAt(e);
    if (measuring.current && p.measure) { const m = meters(e); if (m) p.onMeasure({ a: p.measure.a, b: m }); }
    if (painting.current && p.brush) paintAt(e);
    if (hoverRafRef.current !== null) window.cancelAnimationFrame(hoverRafRef.current);
    hoverRafRef.current = window.requestAnimationFrame(() => {
      hoverRafRef.current = null;
      if (!h) {
        setHover((cur) => (cur ? null : cur));
        return;
      }
      const cacheKey = `${L.name}:${L.obstacles.length}:${L.riskStrokes.length}`;
      const cached = hoverCacheRef.current;
      let source: string;
      let distance: number | null;
      if (cached && cached.key === cacheKey && cached.r === h.r && cached.c === h.c) {
        source = cached.source;
        distance = cached.distance;
      } else {
        const activeStroke = [...L.riskStrokes].reverse().find((stroke) =>
          Math.hypot(h.cell.cx - stroke.x, h.cell.cy - stroke.y) <= stroke.radius
        );
        source = activeStroke ? 'Cọ thủ công' : 'Trọng số nền';
        distance = null;
        if (!activeStroke) {
          let contribution = 1;
          for (const obstacle of L.obstacles) {
            const defaults = RISK_DEFAULTS[obstacle.type];
            const obstacleDistance = distToObs(h.cell.cx, h.cell.cy, obstacle);
            const weight = riskWeightAt(
              obstacleDistance,
              obstacleRiskWmax(obstacle),
              obstacle.riskR0 ?? defaults.r0,
              obstacle.riskR ?? defaults.radius
            );
            if (weight > contribution) {
              contribution = weight;
              source = obstacle.label;
              distance = obstacleDistance;
            }
          }
        }
        hoverCacheRef.current = { key: cacheKey, r: h.r, c: h.c, source, distance };
      }
      setHover({ cell: h.cell, x: h.x, y: h.y, worldX: h.world.x, worldY: h.world.y, source, distance });
    });
  };
  const m = p.measure, mLen = m ? Math.hypot(m.b[0] - m.a[0], m.b[1] - m.a[1]) : 0;
  const miniMaxW = 148, miniMaxH = 104;
  const miniScale = Math.min(miniMaxW / Math.max(1, L.widthM), miniMaxH / Math.max(1, L.heightM));
  const miniW = Math.max(48, Math.round(L.widthM * miniScale));
  const miniH = Math.max(36, Math.round(L.heightM * miniScale));
  const curZoom = zoomPreviewRef.current?.absZoom ?? zoom;
  const curPanX = zoomPreviewRef.current?.absPanX ?? pan.x;
  const curPanY = zoomPreviewRef.current?.absPanY ?? pan.y;
  const viewRectX = ((-curPanX / curZoom - PAD) / ppm) * miniScale;
  const viewRectY = ((-curPanY / curZoom - PAD) / ppm) * miniScale;
  const viewRectW = (viewport.width / curZoom / ppm) * miniScale;
  const viewRectH = (viewport.height / curZoom / ppm) * miniScale;
  const jumpToMini = (clientX: number, clientY: number, el: SVGSVGElement) => {
    const r = el.getBoundingClientRect();
    const mx = clamp((clientX - r.left) / miniScale, 0, L.widthM);
    const my = clamp((clientY - r.top) / miniScale, 0, L.heightM);
    const targetX = PAD + mx * ppm;
    const targetY = PAD + my * ppm;
    setPan({ x: viewport.width / 2 - targetX * zoom, y: viewport.height / 2 - targetY * zoom });
  };

  return (
    <div className="canvas-stack">
    <div className="canvas-view-controls" role="group" aria-label="Thu phóng sơ đồ">
      <button title="Thu nhỏ" aria-label="Thu nhỏ" onClick={() => zoomAt(0.85)}>−</button>
      <span ref={zoomLabelRef}>{Math.round(zoom * 100)}%</span>
      <button title="Phóng to" aria-label="Phóng to" onClick={() => zoomAt(1.18)}>+</button>
      <button onClick={fitView}>Vừa khung</button>
      <button onClick={resetView}>100%</button>
    </div>
    <div ref={viewportRef} className="stage-wrap" aria-label="Sơ đồ bố trí camera và mặt bằng cửa hàng" style={{ cursor: isPanning ? 'grabbing' : p.placing || p.tool === 'wall' || p.tool === 'polygon' || p.tool === 'measure' || p.tool === 'person' && !p.readOnly || p.brush !== null ? 'crosshair' : 'grab' }}>
      {viewport.width > 0 && viewport.height > 0 && (
        <div
          aria-label="Bản đồ thu nhỏ"
          style={{
            position: 'absolute', right: 12, bottom: 52, zIndex: 4,
            background: 'rgba(255, 253, 245, 0.92)', border: '1px solid rgba(118, 93, 66, 0.28)',
            borderRadius: 8, padding: 5, boxShadow: '0 4px 14px rgba(32, 38, 28, 0.14)',
            backdropFilter: 'blur(4px)', lineHeight: 0, cursor: 'pointer',
          }}
        >
          <svg
            width={miniW}
            height={miniH}
            viewBox={`0 0 ${miniW} ${miniH}`}
            onPointerDown={(e) => { e.stopPropagation(); jumpToMini(e.clientX, e.clientY, e.currentTarget); }}
            onPointerMove={(e) => { if (e.buttons === 1) { e.stopPropagation(); jumpToMini(e.clientX, e.clientY, e.currentTarget); } }}
          >
            {L.floorPolygon?.length ? (
              <polygon
                points={L.floorPolygon.map(([x, y]) => `${x * miniScale},${y * miniScale}`).join(' ')}
                fill="#f3efe0"
                stroke="#5c694e"
                strokeWidth={1}
              />
            ) : (
              <rect x={0} y={0} width={miniW} height={miniH} fill="#f3efe0" stroke="#5c694e" strokeWidth={1} />
            )}
            {L.obstacles.map((o) => (
              <rect
                key={o.id}
                x={o.x * miniScale}
                y={o.y * miniScale}
                width={Math.max(1.5, o.w * miniScale)}
                height={Math.max(1.5, o.h * miniScale)}
                fill={o.type === 'pos' ? '#b38b59' : 'rgba(92, 105, 78, 0.42)'}
              />
            ))}
            {L.cameras.map((c) => (
              <circle key={c.id} cx={c.x * miniScale} cy={c.y * miniScale} r={2} fill="#1f6f50" />
            ))}
            <rect
              x={viewRectX}
              y={viewRectY}
              width={Math.max(6, viewRectW)}
              height={Math.max(6, viewRectH)}
              fill="rgba(185, 72, 40, 0.14)"
              stroke="#b94828"
              strokeWidth={1.5}
            />
          </svg>
        </div>
      )}
      {p.placing && !p.readOnly && (
        <div className="placement-banner" role="status">
          <span>Đang đặt: <strong>{p.placing.label}</strong> ({p.placing.w}×{p.placing.h} m) · Di chuột &amp; bấm mặt bằng</span>
          <div className="placement-banner-actions">
            {p.placing.type !== 'entrance' && p.onRotatePlacing && (
              <button type="button" onClick={() => p.onRotatePlacing?.(1)} title="Xoay 15° (R)">↻ Xoay</button>
            )}
            {p.onAutoPlace && (
              <button type="button" className="primary" onClick={p.onAutoPlace}>Đặt tự động</button>
            )}
            {p.onCancelPlacing && (
              <button type="button" onClick={p.onCancelPlacing}>Hủy</button>
            )}
          </div>
        </div>
      )}
      {p.tool === 'wall' && !p.readOnly && (
        <div className="placement-banner wall-banner" role="status">
          <span>
            <strong>Dựng tường</strong> · {wallStart ? 'Chọn điểm cuối' : 'Chấm điểm đầu'}
          </span>
          <div className="placement-banner-actions">
            {([
              [ceilingH, `Kịch trần ${ceilingH}m`],
              [Math.min(1.5, ceilingH), 'Lửng 1.5m'],
              [Math.min(1.1, ceilingH), 'Quầy 1.1m'],
            ] as const).map(([hVal, lbl]) => (
              <button
                key={lbl}
                type="button"
                className={Math.abs(wallHeight - hVal) < 0.05 ? 'primary' : ''}
                onClick={() => setWallHeight(hVal)}
              >
                {lbl}
              </button>
            ))}
            <button type="button" className={wallOrtho ? 'on' : ''} onClick={() => setWallOrtho((v) => !v)} title="Khóa góc 45° / 90°">
              Thẳng 45°/90°
            </button>
            <button type="button" className={wallChain ? 'on' : ''} onClick={() => setWallChain((v) => !v)} title="Tự nối tiếp tường mới từ điểm cuối">
              Nối tiếp
            </button>
            {wallStart && (
              <button type="button" onClick={() => setWallStart(null)}>Ngắt đoạn</button>
            )}
            <button type="button" onClick={() => p.onExitTool?.()}>Xong</button>
          </div>
        </div>
      )}
      {p.tool === 'polygon' && !p.readOnly && (
        <div className="placement-banner wall-banner" role="status">
          <span>
            <strong>Vẽ tường bao</strong> · Đã chấm {polyPts.length} đỉnh {polyPts.length >= 3 ? '(chấm điểm đầu hoặc bấm Hoàn tất)' : '(cần ≥ 3 đỉnh)'}
          </span>
          <div className="placement-banner-actions">
            {polyPts.length > 0 && (
              <button type="button" onClick={() => setPolyPts((cur) => cur.slice(0, -1))}>Lùi 1 đỉnh</button>
            )}
            <button
              type="button"
              className="primary"
              disabled={polyPts.length < 3}
              onClick={() => p.onCompletePolygon?.(polyPts)}
            >
              Hoàn tất khung
            </button>
            <button type="button" onClick={() => p.onExitTool?.()}>Hủy</button>
          </div>
        </div>
      )}
      <div ref={stageWrapRef} style={{ position: 'absolute', left: -bufX, top: -bufY, width: viewport.width + 2 * bufX, height: viewport.height + 2 * bufY, transformOrigin: `${bufX}px ${bufY}px`, willChange: 'transform' }}>
      <Stage ref={p.stageRef} width={viewport.width + 2 * bufX} height={viewport.height + 2 * bufY}
        x={pan.x + bufX} y={pan.y + bufY} scaleX={zoom} scaleY={zoom}
        onPointerDown={onDown} onPointerMove={onMove} onPointerClick={onClick}
        onPointerUp={() => { if (panStart.current) { const s = panStart.current; if (stageWrapRef.current) stageWrapRef.current.style.transform = ''; setPan({ x: s.panX + s.dx, y: s.panY + s.dy }); } painting.current = false; measuring.current = false; panStart.current = null; setIsPanning(false); lastPaintPoint.current = null; }}
        onPointerLeave={() => { if (panStart.current) { const s = panStart.current; if (stageWrapRef.current) stageWrapRef.current.style.transform = ''; setPan({ x: s.panX + s.dx, y: s.panY + s.dy }); } painting.current = false; measuring.current = false; panStart.current = null; setIsPanning(false); lastPaintPoint.current = null; setHover(null); }}
        onWheel={(e) => {
          e.evt.preventDefault();
          if (e.evt.altKey && !p.readOnly) p.onRotate(e.evt.deltaY < 0 ? 1 : -1);
          else {
            const rect = stageWrapRef.current?.parentElement?.getBoundingClientRect();
            const pointer = rect ? { x: e.evt.clientX - rect.left, y: e.evt.clientY - rect.top } : e.target.getStage()?.getPointerPosition();
            zoomAt(e.evt.deltaY < 0 ? 1.1 : 0.9, pointer ?? undefined);
          }
        }}>
        {underlayImg && (
          <Layer listening={false}>
            <KonvaImage x={PAD} y={PAD} width={L.widthM * ppm} height={L.heightM * ppm} image={underlayImg} opacity={0.55} />
          </Layer>
        )}
        <BaseGridLayer layout={L} showGrid={p.showGrid && p.view !== 'risk'} showAnchors={p.showAnchors} anchors={anchors} hasUnderlay={Boolean(underlayImg)} />
        {L.rooms && L.rooms.length > 0 && (
          <Layer listening={false}>
            {L.rooms.map((rm) => {
              const pts = rm.polygon.flatMap(([rx, ry]) => [PAD + rx * ppm, PAD + ry * ppm]);
              const cx = rm.polygon.reduce((s, pt) => s + pt[0], 0) / rm.polygon.length;
              const cy = rm.polygon.reduce((s, pt) => s + pt[1], 0) / rm.polygon.length;
              const xs = rm.polygon.map((pt) => pt[0]);
              const roomW = Math.max(...xs) - Math.min(...xs);
              const rmScale = Math.min(1.2, labelScale);
              const textW = Math.max(48, (roomW * ppm * 0.9) / rmScale);
              const highlighted = Boolean(p.highlightedRoomId && p.highlightedRoomId === rm.id);
              return (
                <Group key={rm.id}>
                  <Line
                    points={pts}
                    closed
                    fill={
                      highlighted
                        ? 'rgba(185, 72, 40, 0.16)'
                        : rm.monitor
                          ? 'rgba(130, 160, 110, 0.04)'
                          : 'rgba(120, 120, 120, 0.14)'
                    }
                    stroke={highlighted ? '#b94828' : rm.monitor ? 'rgba(100, 113, 86, 0.34)' : 'rgba(120, 90, 60, 0.45)'}
                    strokeWidth={(highlighted ? 2.4 : 1.2) * labelScale}
                    dash={rm.monitor ? undefined : [6, 4]}
                  />
                  <Text
                    x={PAD + cx * ppm}
                    y={PAD + cy * ppm}
                    offsetX={textW / 2}
                    offsetY={6}
                    width={textW}
                    scaleX={rmScale}
                    scaleY={rmScale}
                    align="center"
                    text={rm.monitor ? rm.name : `${rm.name} (Không cam)`}
                    fontSize={9.5}
                    fontStyle="bold"
                    opacity={highlighted ? 1 : 0.72}
                    fill={highlighted ? '#9c3416' : rm.monitor ? '#5b6650' : '#7b5e42'}
                  />
                </Group>
              );
            })}
          </Layer>
        )}
        {stage25d >= 3 && (
          <HeatmapLayer layout={L} cells={p.cells} cellPx={cellPx} view={p.view} drawMsRef={p.drawMsRef}
            riskFilter={p.riskFilter}
            focusCell={p.focusCell} showBoundaries={p.showGrid} zoom={p.view === 'risk' ? zoom : 1} numberMasks={numberMasks} />
        )}
        <Layer x={PAD} y={PAD} listening={!lock && p.tool === 'select'}>
          {(stage25d >= 3 ? L.obstacles : stage25d === 2 ? L.obstacles.slice(0, Math.ceil(L.obstacles.length / 2)) : []).map((o) => (
            <ObstacleNode floorPolygon={L.floorPolygon} key={o.id} obs={o} all={L.obstacles} ppm={ppm} roomW={L.widthM} roomH={L.heightM} grid={L.gridM}
              labelScale={labelScale} onRotate={p.onRotate}
              selected={p.selected?.kind === 'obs' && p.selected.id === o.id} onSelect={p.onSelect} onObstacle={p.onObstacle} />
          ))}
        </Layer>
        <Layer x={PAD} y={PAD} listening={!lock && p.tool === 'select'}>
          {p.view === 'risk' && hover && (
            <Rect x={hover.cell.c * cellPx} y={hover.cell.r * cellPx} width={cellPx} height={cellPx}
              stroke="#091217" strokeWidth={2.5} listening={false} />
          )}
          {p.brush !== null && hover && (
            <Circle x={hover.worldX - PAD} y={hover.worldY - PAD} radius={Math.max(4, cellPx / Math.SQRT2)}
              stroke={priorityColor(p.brush)} strokeWidth={2} fill={riskColor(p.brush)} listening={false} />
          )}
          {stage25d >= 3 && L.cameras.map((c, index) => (
            <CameraNode floorPolygon={L.floorPolygon} targetHeight={L.targetHeight} ceilingHeight={L.ceilingHeight} obstacles={L.obstacles} key={c.id} labelScale={labelScale} number={cameraNumber(index)} cam={c} ppm={ppm} roomW={L.widthM} roomH={L.heightM} grid={L.gridM}
              selected={p.selected?.kind === 'cam' && p.selected.id === c.id} onSelect={p.onSelect} onCamera={p.onCamera} />
          ))}
          {m && <>
            <Line points={[m.a[0] * ppm, m.a[1] * ppm, m.b[0] * ppm, m.b[1] * ppm]} stroke="#9333ea" strokeWidth={2} dash={[6, 4]} listening={false} />
            <Text x={((m.a[0] + m.b[0]) / 2) * ppm + 6} y={((m.a[1] + m.b[1]) / 2) * ppm - 16} text={`${mLen.toFixed(2)} m`} fontSize={15} fontStyle="bold" fill="#9333ea" listening={false} />
          </>}
        </Layer>
        <Layer x={PAD} y={PAD} listening={false}>
          {ghost && p.placing && (
            <Group
              x={(ghost.obstacle.x + ghost.obstacle.w / 2) * ppm}
              y={(ghost.obstacle.y + ghost.obstacle.h / 2) * ppm}
              offsetX={(ghost.obstacle.w * ppm) / 2}
              offsetY={(ghost.obstacle.h * ppm) / 2}
              rotation={ghost.obstacle.angle}
            >
              <Rect
                width={ghost.obstacle.w * ppm}
                height={ghost.obstacle.h * ppm}
                fill={ghost.valid ? 'rgba(53,109,80,0.22)' : 'rgba(199,71,71,0.22)'}
                stroke={ghost.valid ? '#356d50' : '#c74747'}
                strokeWidth={2}
                dash={[6, 4]}
                cornerRadius={2}
              />
              <Text
                x={0}
                y={0}
                width={ghost.obstacle.w * ppm}
                height={ghost.obstacle.h * ppm}
                text={`${p.placing.label}\n${ghost.obstacle.w}×${ghost.obstacle.h}m`}
                align="center"
                verticalAlign="middle"
                fontSize={10}
                fontStyle="bold"
                fill={ghost.valid ? '#1f4d35' : '#992a20'}
              />
              <Text
                x={-36}
                y={-18}
                width={ghost.obstacle.w * ppm + 72}
                text={ghost.valid ? `Cách tường ${ghost.wallGap.toFixed(2)} m · R xoay` : 'Vướng tường / chồng vật cản'}
                align="center"
                fontSize={9.5}
                fontStyle="bold"
                fill={ghost.valid ? '#24583c' : '#b22c20'}
              />
            </Group>
          )}
          {p.tool === 'person' && personCursor && (() => {
            const validPerson = !(L.floorPolygon && !pointInFloor(personCursor, L.floorPolygon))
              && personCursor[0] >= 0 && personCursor[1] >= 0 && personCursor[0] <= L.widthM && personCursor[1] <= L.heightM
              && canPlacePerson(personCursor[0], personCursor[1], L.widthM, L.heightM, L.obstacles, L.floorPolygon);
            return <Group x={personCursor[0] * ppm} y={personCursor[1] * ppm} listening={false}>
              <Circle radius={Math.max(9, 0.25 * ppm)} fill={validPerson ? 'rgba(53,109,80,0.22)' : 'rgba(199,71,71,0.22)'} stroke={validPerson ? '#356d50' : '#c74747'} strokeWidth={1.8} dash={[4, 3]} />
              <Text x={-52} y={-24} width={104} align="center" fontSize={9.5} fontStyle="bold" fill={validPerson ? '#24583c' : '#b22c20'} text={validPerson ? 'Đặt người (bấm)' : 'Vướng vật cản / tường'} />
            </Group>;
          })()}
          {p.tool === 'wall' && wallCursor && !wallStart && (
            <Circle x={wallCursor[0] * ppm} y={wallCursor[1] * ppm} radius={5} fill="#765d42" stroke="#fffefb" strokeWidth={1.5} />
          )}
          {p.tool === 'wall' && wallStart && wallPreview && (
            <>
              <Group
                x={(wallPreview.obstacle.x + wallPreview.obstacle.w / 2) * ppm}
                y={(wallPreview.obstacle.y + wallPreview.obstacle.h / 2) * ppm}
                offsetX={(wallPreview.obstacle.w * ppm) / 2}
                offsetY={(wallPreview.obstacle.h * ppm) / 2}
                rotation={wallPreview.obstacle.angle}
              >
                {wallPreview.obstacle.polygon && wallPreview.obstacle.polygon.length >= 3 ? (
                  <Line
                    points={wallPreview.obstacle.polygon.flatMap(([px, py]) => [px * ppm, py * ppm])}
                    closed
                    fill={wallPreview.valid ? 'rgba(53,109,80,0.28)' : 'rgba(199,71,71,0.28)'}
                    stroke={wallPreview.valid ? '#356d50' : '#c74747'}
                    strokeWidth={2}
                    dash={[5, 3]}
                  />
                ) : (
                  <Rect
                    width={wallPreview.obstacle.w * ppm}
                    height={wallPreview.obstacle.h * ppm}
                    fill={wallPreview.valid ? 'rgba(53,109,80,0.28)' : 'rgba(199,71,71,0.28)'}
                    stroke={wallPreview.valid ? '#356d50' : '#c74747'}
                    strokeWidth={2}
                    dash={[5, 3]}
                  />
                )}
              </Group>
              <Circle x={wallStart[0] * ppm} y={wallStart[1] * ppm} radius={4.5} fill="#356d50" stroke="#fffefb" strokeWidth={1.5} />
              {wallCursor && (
                <>
                  <Circle x={wallCursor[0] * ppm} y={wallCursor[1] * ppm} radius={4.5} fill={wallPreview.valid ? '#356d50' : '#c74747'} stroke="#fffefb" strokeWidth={1.5} />
                  <Text
                    x={((wallStart[0] + wallCursor[0]) / 2) * ppm + 8}
                    y={((wallStart[1] + wallCursor[1]) / 2) * ppm - 18}
                    text={`${wallPreview.length.toFixed(2)} m · ${wallPreview.angle}°`}
                    fontSize={11}
                    fontStyle="bold"
                    fill={wallPreview.valid ? '#1f4d35' : '#992a20'}
                  />
                </>
              )}
            </>
          )}
          {p.tool === 'polygon' && (
            <>
              {polyPts.length >= 2 && (
                <Line
                  points={polyPts.flatMap(([px, py]) => [px * ppm, py * ppm])}
                  stroke="#647156"
                  strokeWidth={4}
                  lineJoin="round"
                />
              )}
              {polyPts.length >= 1 && polyCursor && (
                <>
                  <Line
                    points={[
                      polyPts[polyPts.length - 1][0] * ppm,
                      polyPts[polyPts.length - 1][1] * ppm,
                      polyCursor[0] * ppm,
                      polyCursor[1] * ppm,
                    ]}
                    stroke="#765d42"
                    strokeWidth={2.5}
                    dash={[6, 4]}
                  />
                  <Text
                    x={((polyPts[polyPts.length - 1][0] + polyCursor[0]) / 2) * ppm + 8}
                    y={((polyPts[polyPts.length - 1][1] + polyCursor[1]) / 2) * ppm - 16}
                    text={`${Math.hypot(polyCursor[0] - polyPts[polyPts.length - 1][0], polyCursor[1] - polyPts[polyPts.length - 1][1]).toFixed(2)} m`}
                    fontSize={11}
                    fontStyle="bold"
                    fill="#765d42"
                  />
                </>
              )}
              {polyPts.map(([px, py], i) => (
                <Circle
                  key={`${px}_${py}_${i}`}
                  x={px * ppm}
                  y={py * ppm}
                  radius={i === 0 ? 6 : 4.5}
                  fill={i === 0 ? '#356d50' : '#765d42'}
                  stroke="#fffefb"
                  strokeWidth={1.5}
                />
              ))}
              {polyCursor && <Circle x={polyCursor[0] * ppm} y={polyCursor[1] * ppm} radius={4} fill="#765d42" opacity={0.7} />}
            </>
          )}
        </Layer>
        <Layer x={PAD} y={PAD} listening={!lock}>
          {stage25d >= 4 && p.people.map((person) => (
            <PersonNode key={person.id} person={person} ppm={ppm} roomW={L.widthM} roomH={L.heightM} obstacles={L.obstacles} floorPolygon={L.floorPolygon}
              selected={p.selected?.kind === 'person' && p.selected.id === person.id}
              onSelect={p.onSelect} onMove={p.onPerson} />
          ))}
        </Layer>
      </Stage>
      </div>
      {hover && p.tool === 'select' && p.brush === null && (
        <div className="tip" role="tooltip" style={{ left: Math.max(8, Math.min(hover.x + 14, viewport.width - 236)), top: Math.max(8, Math.min(hover.y + 14, viewport.height - 134)) }}>
          <b>{hover.cell.cx.toFixed(2)} m, {hover.cell.cy.toFixed(2)} m</b><br />
          W {hover.cell.w.toFixed(1)} · {hover.cell.w >= 4 ? 'Cao' : hover.cell.w >= 2 ? 'Vừa' : 'Thấp'}{hover.cell.solid ? ' · ô bị vật cản' : ''}<br />
          {hover.cell.solid ? 'Không tính vùng phủ' : hover.cell.ppm > 0 ? 'Được camera phủ' : 'Chưa được camera phủ'} · {Math.round(hover.cell.ppm)} PPM<br />
          Ô ({hover.cell.r}, {hover.cell.c}) · {hover.source}
          {hover.distance !== null && <> · cách {hover.distance.toFixed(2)} m</>}
        </div>
      )}
      {p.selected?.kind === 'person' && (() => {
        const person = p.people.find((item) => item.id === p.selected?.id);
        if (!person) return null;
        const popupWidth = Math.min(258, viewport.width - 16);
        const personX = pan.x + (person.x * ppm + PAD) * zoom;
        const personY = pan.y + (person.y * ppm + PAD) * zoom;
        const preferredLeft = personX + 24 + popupWidth <= viewport.width ? personX + 24 : personX - popupWidth - 24;
        const popupLeft = Math.max(8, Math.min(preferredLeft, viewport.width - popupWidth - 8));
        const top = Math.max(8, Math.min(personY - 145, viewport.height - 290));
        return <PersonInfo person={person} readings={assessPersonAt(L, person.x, person.y)} left={popupLeft} top={top} onClose={() => p.onSelect(null)} />;
      })()}
    </div>
    {p.view === 'risk' && <RiskLegend cells={p.cells} filter={p.riskFilter} onFilter={p.onRiskFilter} />}
    </div>
  );
}
