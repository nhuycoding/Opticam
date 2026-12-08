import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { BrickWall, Camera, ChevronLeft, ChevronRight, Crop, Eraser, FileUp, HelpCircle, Layers, MousePointer2, PenTool, RotateCw, Ruler, Sparkles, X } from 'lucide-react';
import { importBlueprintStream, importPhotosLayout, previewBlueprintFile, type ImportProgressEvent, type ImportedLayoutResponse } from '../core/api';
import { buildCustomLayout, type CustomRoomShape } from '../core/editor';
import { floorArea, floorOutline, footprintFits, pointInFloor, projectToSegment } from '../core/footprint';
import { clamp, obstacleFitsRoom, round2, type Pt } from '../core/geometry';
import { normalizeLayout } from '../core/io';
import { applyRoomKind, effectiveRoomRisk, mergeRooms, ROOM_KIND_LIST, ROOM_KIND_SPECS, splitRoomPolygon } from '../core/rooms';
import type { Layout, Obstacle, Person, RoomKind, RoomZone } from '../types';
import { NumberField } from './NumberField';
import { SpotlightOverlay } from './SpotlightOverlay';

export type CustomBuilderMode = CustomRoomShape | 'draw';
type ModalTab = 'shapes' | 'blueprint' | 'photos';
type CalUnit = 'm' | 'ft' | 'in';
type BlueprintPreviewTool = 'cal' | 'crop';
export interface BlueprintCropBox { x0: number; y0: number; x1: number; y1: number; }

export interface CustomBuilderDraft {
  modalTab: ModalTab;
  name: string;
  shape: CustomBuilderMode;
  widthM: number;
  heightM: number;
  ceilingHeight: number;
  gridM: number;
  turns90: number;
  starterKit: 'empty' | 'basic';
  bpFile: File | null;
  bpWidthOpt: string;
  bpHeightOpt: string;
  bpCalPts: Array<[number, number]>;
  bpCalMeters: string;
  bpCalUnit: CalUnit;
  bpPageCount?: number;
  bpRecommendedPage?: number;
  bpPageIndex?: number | null;
  bpCropBox?: BlueprintCropBox | null;
  bpPreviewUrl?: string | null;
  keepUnderlay: boolean;
  photoFiles: File[];
  activePhotoIdx: number;
  phWidthOpt: string;
  phHeightOpt: string;
  phCalPts: Array<[number, number]>;
  phCalMeters: string;
  phCalUnit: CalUnit;
  importedResult: ImportedLayoutResponse | null;
  selectedWizardRoomId: string | null;
}

function toMeters(value: number, unit: CalUnit): number {
  if (unit === 'ft') return value * 0.3048;
  if (unit === 'in') return value * 0.0254;
  return value;
}

export function createContainedWizardWall(
  layout: Pick<Layout, 'widthM' | 'heightM' | 'ceilingHeight' | 'floorPolygon' | 'obstacles'>,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  fallbackCeilingHeight = 3.2,
  wallId?: string,
): Obstacle | null {
  const thick = 0.16;
  const wRoom = layout.widthM;
  const hRoom = layout.heightM;
  if (!Number.isFinite(wRoom) || !Number.isFinite(hRoom) || wRoom < 3 || hRoom < 3) return null;
  const rawElev = Number.isFinite(layout.ceilingHeight) ? layout.ceilingHeight! : fallbackCeilingHeight;
  const elev = round2(Math.min(6, Math.max(2.4, rawElev)));

  let p1: Pt = [clamp(x1, 0, wRoom), clamp(y1, 0, hRoom)];
  let p2: Pt = [clamp(x2, 0, wRoom), clamp(y2, 0, hRoom)];
  const poly = layout.floorPolygon && layout.floorPolygon.length >= 3 ? layout.floorPolygon : undefined;

  if (poly) {
    const clipSegmentToPoly = (start: Pt, end: Pt): [Pt, Pt] | null => {
      const dx = end[0] - start[0];
      const dy = end[1] - start[1];
      const times = [0, 1];
      for (let i = 0; i < poly.length; i++) {
        const c = poly[i];
        const d = poly[(i + 1) % poly.length];
        const ex = d[0] - c[0];
        const ey = d[1] - c[1];
        const denom = dx * ey - dy * ex;
        if (Math.abs(denom) < 1e-10) continue;
        const t = ((c[0] - start[0]) * ey - (c[1] - start[1]) * ex) / denom;
        const u = ((c[0] - start[0]) * dy - (c[1] - start[1]) * dx) / denom;
        if (t > 1e-6 && t < 1 - 1e-6 && u >= -1e-6 && u <= 1 + 1e-6) {
          times.push(clamp(t, 0, 1));
        }
      }
      times.sort((a, b) => a - b);

      let bestSpan: [number, number] | null = null;
      let curStart: number | null = null;
      for (let i = 0; i < times.length - 1; i++) {
        const t0 = times[i];
        const t1 = times[i + 1];
        if (t1 - t0 <= 1e-6) continue;
        const midT = (t0 + t1) / 2;
        const inside = pointInFloor([start[0] + midT * dx, start[1] + midT * dy], poly);
        if (inside) {
          if (curStart === null) curStart = t0;
          if (!bestSpan || t1 - curStart > bestSpan[1] - bestSpan[0]) {
            bestSpan = [curStart, t1];
          }
        } else {
          curStart = null;
        }
      }
      if (!bestSpan) return null;
      return [
        [start[0] + bestSpan[0] * dx, start[1] + bestSpan[0] * dy],
        [start[0] + bestSpan[1] * dx, start[1] + bestSpan[1] * dy],
      ];
    };

    let clipped = clipSegmentToPoly(p1, p2);
    if (!clipped) {
      const snapNearBoundary = (pt: Pt): Pt | null => {
        if (pointInFloor(pt, poly)) return pt;
        let best: { point: Pt; distance: number } = { point: poly[0], distance: Infinity };
        for (let i = 0; i < poly.length; i++) {
          const proj = projectToSegment(pt, poly[i], poly[(i + 1) % poly.length]);
          if (proj.distance < best.distance) best = proj;
        }
        return best.distance <= 0.16 ? best.point : null;
      };
      const sp1 = snapNearBoundary(p1);
      const sp2 = snapNearBoundary(p2);
      if (sp1 && sp2) clipped = clipSegmentToPoly(sp1, sp2);
    }
    if (!clipped) return null;
    [p1, p2] = clipped;
  }

  const totalLen = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
  if (totalLen < 0.35) return null;

  const id = wallId || `WIZ-WALL-${Date.now()}-${layout.obstacles.length + 1}`;
  const makeBox = (pa: Pt, pb: Pt): Obstacle | null => {
    const dx = pb[0] - pa[0];
    const dy = pb[1] - pa[1];
    const len = Math.hypot(dx, dy);
    if (len < 0.35) return null;
    const deg = Math.round((((Math.atan2(dy, dx) * 180) / Math.PI) % 360 + 360) % 360 * 10) / 10;
    const cx = (pa[0] + pb[0]) / 2;
    const cy = (pa[1] + pb[1]) / 2;
    const wVal = round2(len);
    const xVal = round2(cx - wVal / 2);
    const yVal = round2(cy - thick / 2);
    return {
      id,
      type: 'shelf',
      fixture: 'partition',
      label: 'Tường vách',
      x: xVal,
      y: yVal,
      w: wVal,
      h: thick,
      elev,
      angle: deg,
    };
  };

  const fits = (cand: Obstacle | null): cand is Obstacle =>
    cand !== null
    && cand.w >= 0.35
    && obstacleFitsRoom(cand, wRoom, hRoom)
    && footprintFits(cand, poly);

  const direct = makeBox(p1, p2);
  if (fits(direct)) return direct;

  const ux = (p2[0] - p1[0]) / totalLen;
  const uy = (p2[1] - p1[1]) / totalLen;
  const nx = -uy;
  const ny = ux;
  const normalOffsets = [0, 0.09, -0.09, 0.12, -0.12];
  const trims = [0, 0.04, 0.09, 0.14, 0.22, 0.32];

  for (const nOff of normalOffsets) {
    for (const trimSum of trims) {
      for (const tA of trims) {
        if (tA > trimSum) continue;
        const tB = trimSum - tA;
        if (tA + tB >= totalLen - 0.35) continue;
        const ca: Pt = [
          clamp(p1[0] + ux * tA + nx * nOff, 0, wRoom),
          clamp(p1[1] + uy * tA + ny * nOff, 0, hRoom),
        ];
        const cb: Pt = [
          clamp(p2[0] - ux * tB + nx * nOff, 0, wRoom),
          clamp(p2[1] - uy * tB + ny * nOff, 0, hRoom),
        ];
        const cand = makeBox(ca, cb);
        if (fits(cand)) return cand;
      }
    }
  }

  return null;
}

const SHAPE_OPTIONS: Array<{ id: CustomBuilderMode; label: string; hint: string }> = [
  { id: 'rect', label: 'Chữ nhật', hint: 'Phổ thông' },
  { id: 'l-shape', label: 'Chữ L', hint: 'Khuyết góc' },
  { id: 'chamfer', label: 'Vát góc', hint: 'Góc phố' },
  { id: 'trapezoid', label: 'Hình thang', hint: 'Mặt tiền xéo' },
  { id: 'draw', label: 'Tự vẽ tường bao', hint: 'Chấm đỉnh trên lưới' },
];

const BUILDER_TOUR_STEPS: Array<{
  id: number;
  tag: string;
  tab: ModalTab;
  title: string;
  selector: string;
  side: 'left' | 'right' | 'top' | 'bottom';
  icon: typeof PenTool;
  body: ReactNode;
  visual?: ReactNode;
}> = [
  {
    id: 0,
    tag: 'Bước 1/4',
    tab: 'shapes',
    title: '2 cách tạo mặt bằng',
    selector: '[data-layout-tour="modes"]',
    side: 'bottom',
    icon: Sparkles,
    body: <>Chọn vẽ dáng tay hoặc tải bản vẽ CAD/PDF để tạo mặt bằng.</>,
    visual: (
      <div className="tour-flow">
        <span className="tour-flow-step"><PenTool size={12} /> Dáng mẫu / Vẽ</span>
        <span className="tour-flow-arrow">+</span>
        <span className="tour-flow-step"><FileUp size={12} /> PNG · PDF · DXF</span>
      </div>
    ),
  },
  {
    id: 1,
    tag: 'Bước 2/4',
    tab: 'shapes',
    title: '4 khuôn mẫu & Tự vẽ đỉnh',
    selector: '[data-layout-tour="shapes"]',
    side: 'right',
    icon: PenTool,
    body: <>Chọn nhanh dáng cửa hàng hoặc chấm góc tường bất kỳ trên lưới.</>,
    visual: (
      <div className="tour-mini-shapes" aria-hidden="true">
        <span className="tour-shape-pill">
          <svg viewBox="0 0 28 22"><rect x="3" y="4" width="22" height="14" rx="1.5" /></svg>
          Chữ nhật
        </span>
        <span className="tour-shape-pill">
          <svg viewBox="0 0 28 22"><polygon points="3,4 16,4 16,11 25,11 25,18 3,18" /></svg>
          Chữ L
        </span>
        <span className="tour-shape-pill">
          <svg viewBox="0 0 28 22"><polygon points="3,4 19,4 25,10 25,18 3,18" /></svg>
          Vát góc
        </span>
        <span className="tour-shape-pill">
          <svg viewBox="0 0 28 22"><polygon points="6,4 22,4 26,18 2,18" /></svg>
          Hình thang
        </span>
      </div>
    ),
  },
  {
    id: 2,
    tag: 'Bước 3/4',
    tab: 'shapes',
    title: 'Xoay 90° & Chọn gói khởi tạo',
    selector: '[data-layout-tour="preview"]',
    side: 'left',
    icon: Layers,
    body: <>Đảo hướng cửa / góc khuyết bằng <b>Xoay 90°</b> rồi chọn gói nội thất ban đầu.</>,
    visual: (
      <div className="tour-flow">
        <span className="tour-flow-step"><RotateCw size={12} /> Xoay 90°</span>
        <span className="tour-flow-arrow">→</span>
        <span className="tour-flow-step">Trống / 4 Cam + POS</span>
        <span className="tour-flow-arrow">→</span>
        <span className="tour-flow-step">Tạo mặt bằng</span>
      </div>
    ),
  },
  {
    id: 3,
    tag: 'Bước 4/4',
    tab: 'blueprint',
    title: 'Nhập Bản vẽ PNG / PDF / DXF',
    selector: '[data-layout-tour="blueprint-panel"]',
    side: 'right',
    icon: FileUp,
    body: <>Thả file bản vẽ, chấm 2 điểm đo tỉ lệ (m/ft/in) — DXF tự giữ nguyên kích thước.</>,
    visual: (
      <div className="tour-flow">
        <span className="tour-flow-step"><FileUp size={12} /> Tải tệp</span>
        <span className="tour-flow-arrow">→</span>
        <span className="tour-flow-step"><Ruler size={12} /> 2 điểm chuẩn</span>
        <span className="tour-flow-arrow">→</span>
        <span className="tour-flow-step">Tách · Ghép phòng</span>
      </div>
    ),
  },
];

type PreviewEditTool = 'room' | 'edit-obs' | 'delete-obs' | 'draw-wall' | 'stamp-pos' | 'stamp-shelf' | 'stamp-door';

function LayoutPreviewSvg({
  layout,
  underlayDataUrl,
  showUnderlay = false,
  editTool = 'room',
  selectedRoomId,
  selectedObsId,
  onSelectRoom,
  onSelectObs,
  onUpdateObstacle,
  onDeleteObstacle,
  onAddWall,
  onStampObstacle,
}: {
  layout: Layout;
  underlayDataUrl?: string | null;
  showUnderlay?: boolean;
  editTool?: PreviewEditTool;
  selectedRoomId?: string | null;
  selectedObsId?: string | null;
  onSelectRoom?: (roomId: string) => void;
  onSelectObs?: (obsId: string | null) => void;
  onUpdateObstacle?: (obsId: string, patch: Partial<Obstacle>) => void;
  onDeleteObstacle?: (obsId: string) => void;
  onAddWall?: (x1: number, y1: number, x2: number, y2: number) => void;
  onStampObstacle?: (kind: 'pos' | 'shelf' | 'entrance', cx: number, cy: number) => void;
}) {
  const svgRef = useRef<SVGSVGElement>(null);
  const [wallDraft, setWallDraft] = useState<{ a: [number, number]; b: [number, number] } | null>(null);
  const [obsDrag, setObsDrag] = useState<{
    id: string;
    mode: 'move' | 'n' | 's' | 'e' | 'w' | 'nw' | 'ne' | 'sw' | 'se';
    startPt: [number, number];
    origX: number;
    origY: number;
    origW: number;
    origH: number;
  } | null>(null);
  const outline = floorOutline(layout);
  const pad = 1.4;
  const vbW = layout.widthM + pad * 2;
  const vbH = layout.heightM + pad * 2;
  const polyPoints = outline.map(([x, y]) => `${x + pad},${y + pad}`).join(' ');

  const toMetersPoint = (clientX: number, clientY: number): [number, number] | null => {
    const svg = svgRef.current;
    if (!svg) return null;
    const ctm = svg.getScreenCTM?.();
    if (ctm) {
      const pt = svg.createSVGPoint();
      pt.x = clientX;
      pt.y = clientY;
      const mapped = pt.matrixTransform(ctm.inverse());
      return [
        Math.round(Math.max(0, Math.min(layout.widthM, mapped.x - pad)) * 100) / 100,
        Math.round(Math.max(0, Math.min(layout.heightM, mapped.y - pad)) * 100) / 100,
      ];
    }
    const rect = svg.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    const vx = ((clientX - rect.left) / rect.width) * vbW - pad;
    const vy = ((clientY - rect.top) / rect.height) * vbH - pad;
    return [
      Math.round(Math.max(0, Math.min(layout.widthM, vx)) * 100) / 100,
      Math.round(Math.max(0, Math.min(layout.heightM, vy)) * 100) / 100,
    ];
  };

  const isStampTool = editTool === 'stamp-pos' || editTool === 'stamp-shelf' || editTool === 'stamp-door';

  return (
    <svg
      ref={svgRef}
      viewBox={`0 0 ${vbW} ${vbH}`}
      className={`custom-preview-svg${editTool === 'draw-wall' || isStampTool ? ' tool-draw' : editTool === 'delete-obs' ? ' tool-erase' : ''}`}
      aria-label="Xem trước mặt bằng"
      onPointerDown={(e) => {
        if (isStampTool && onStampObstacle) {
          const pt = toMetersPoint(e.clientX, e.clientY);
          if (!pt) return;
          const kind = editTool === 'stamp-pos' ? 'pos' : editTool === 'stamp-door' ? 'entrance' : 'shelf';
          onStampObstacle(kind, pt[0], pt[1]);
          return;
        }
        if (editTool === 'edit-obs' && onSelectObs) {
          onSelectObs(null);
          return;
        }
        if (editTool !== 'draw-wall' || !onAddWall) return;
        const pt = toMetersPoint(e.clientX, e.clientY);
        if (!pt) return;
        e.currentTarget.setPointerCapture?.(e.pointerId);
        setWallDraft({ a: pt, b: pt });
      }}
      onPointerMove={(e) => {
        if (obsDrag && onUpdateObstacle) {
          const pt = toMetersPoint(e.clientX, e.clientY);
          if (!pt) return;
          const dx = pt[0] - obsDrag.startPt[0];
          const dy = pt[1] - obsDrag.startPt[1];
          const step = e.altKey ? 0.01 : 0.05;
          const snapV = (v: number) => round2(Math.round(v / step) * step);
          if (obsDrag.mode === 'move') {
            const nx = round2(clamp(snapV(obsDrag.origX + dx), 0, Math.max(0, layout.widthM - obsDrag.origW)));
            const ny = round2(clamp(snapV(obsDrag.origY + dy), 0, Math.max(0, layout.heightM - obsDrag.origH)));
            onUpdateObstacle(obsDrag.id, { x: nx, y: ny });
          } else {
            const m = obsDrag.mode;
            let x0 = obsDrag.origX;
            let y0 = obsDrag.origY;
            let x1 = obsDrag.origX + obsDrag.origW;
            let y1 = obsDrag.origY + obsDrag.origH;
            if (m.includes('e')) x1 = clamp(snapV(x1 + dx), x0 + 0.2, layout.widthM);
            if (m.includes('w')) x0 = clamp(snapV(x0 + dx), 0, x1 - 0.2);
            if (m.includes('s')) y1 = clamp(snapV(y1 + dy), y0 + 0.15, layout.heightM);
            if (m.includes('n')) y0 = clamp(snapV(y0 + dy), 0, y1 - 0.15);
            if (m.length === 2 && e.shiftKey && obsDrag.origH > 1e-4) {
              const aspect = obsDrag.origW / obsDrag.origH;
              const nw = x1 - x0;
              const nh = Math.max(0.15, round2(nw / aspect));
              if (m.includes('n')) y0 = clamp(round2(y1 - nh), 0, y1 - 0.15);
              else y1 = clamp(round2(y0 + nh), y0 + 0.15, layout.heightM);
            }
            onUpdateObstacle(obsDrag.id, {
              x: round2(x0),
              y: round2(y0),
              w: round2(Math.max(0.2, x1 - x0)),
              h: round2(Math.max(0.15, y1 - y0)),
            });
          }
          return;
        }
        if (editTool !== 'draw-wall' || !wallDraft) return;
        const pt = toMetersPoint(e.clientX, e.clientY);
        if (pt) setWallDraft({ ...wallDraft, b: pt });
      }}
      onPointerUp={() => {
        if (obsDrag) {
          setObsDrag(null);
          return;
        }
        if (editTool !== 'draw-wall' || !wallDraft) return;
        const len = Math.hypot(wallDraft.b[0] - wallDraft.a[0], wallDraft.b[1] - wallDraft.a[1]);
        if (len >= 0.35 && onAddWall) {
          onAddWall(wallDraft.a[0], wallDraft.a[1], wallDraft.b[0], wallDraft.b[1]);
        }
        setWallDraft(null);
      }}
      onPointerCancel={() => {
        setWallDraft(null);
        setObsDrag(null);
      }}
    >
      <polygon
        points={polyPoints}
        fill={showUnderlay && underlayDataUrl ? 'rgba(243, 243, 233, 0.38)' : '#f3f3e9'}
        stroke="#647156"
        strokeWidth={Math.max(0.12, Math.max(vbW, vbH) * 0.015)}
        strokeLinejoin="round"
      />
      {showUnderlay && underlayDataUrl && (
        <image
          href={underlayDataUrl}
          x={pad}
          y={pad}
          width={layout.widthM}
          height={layout.heightM}
          preserveAspectRatio="none"
          opacity={0.48}
          style={{ pointerEvents: 'none' }}
        />
      )}
      {layout.rooms?.map((rm) => {
        const active = selectedRoomId === rm.id;
        return (
          <polygon
            key={rm.id}
            points={rm.polygon.map(([x, y]) => `${x + pad},${y + pad}`).join(' ')}
            fill={active ? 'rgba(100, 145, 72, 0.16)' : rm.monitor ? 'rgba(100, 113, 86, 0.06)' : 'rgba(120, 120, 120, 0.22)'}
            stroke={active ? '#3d6329' : '#7b876d'}
            strokeDasharray={rm.monitor ? undefined : '0.25 0.18'}
            strokeWidth={Math.max(0.05, Math.max(vbW, vbH) * (active ? 0.012 : 0.006))}
            style={{ cursor: editTool === 'room' && onSelectRoom ? 'pointer' : undefined }}
            onClick={(e) => {
              if (editTool !== 'room' || !onSelectRoom) return;
              e.stopPropagation();
              onSelectRoom(rm.id);
            }}
          />
        );
      })}
      {layout.obstacles.map((obs) => {
        const canDelete = editTool === 'delete-obs' && Boolean(onDeleteObstacle);
        const canEdit = editTool === 'edit-obs' && Boolean(onUpdateObstacle);
        const isSel = canEdit && selectedObsId === obs.id;
        const fill = obs.fixture === 'partition' ? '#8b7355' : obs.type === 'pos' ? '#d6c4a5' : obs.type === 'entrance' ? '#b7d4c0' : '#fffefb';
        const onObsClick = (e: React.MouseEvent) => {
          if (canDelete) {
            e.stopPropagation();
            onDeleteObstacle?.(obs.id);
          } else if (canEdit) {
            e.stopPropagation();
            onSelectObs?.(obs.id);
          }
        };
        const onObsPointerDown = (e: React.PointerEvent) => {
          if (!canEdit || !onUpdateObstacle) return;
          e.stopPropagation();
          onSelectObs?.(obs.id);
          const pt = toMetersPoint(e.clientX, e.clientY);
          if (!pt) return;
          svgRef.current?.setPointerCapture?.(e.pointerId);
          setObsDrag({
            id: obs.id,
            mode: 'move',
            startPt: pt,
            origX: obs.x,
            origY: obs.y,
            origW: obs.w,
            origH: obs.h,
          });
        };
        const strokeCol = isSel ? '#2d6cdf' : '#765d42';
        const strokeW = Math.max(0.06, Math.max(vbW, vbH) * (isSel ? 0.013 : 0.008));
        const rotTransform = `rotate(${obs.angle} ${obs.x + obs.w / 2 + pad} ${obs.y + obs.h / 2 + pad})`;
        const handleSize = Math.max(0.24, Math.max(vbW, vbH) * 0.025);
        return (
          <g key={obs.id}>
            {obs.polygon && obs.polygon.length >= 3 ? (
              <polygon
                points={obs.polygon.map(([px, py]) => `${obs.x + px + pad},${obs.y + py + pad}`).join(' ')}
                fill={fill}
                stroke={strokeCol}
                strokeWidth={strokeW}
                strokeLinejoin="round"
                transform={rotTransform}
                className={canDelete ? 'preview-obs-deletable' : canEdit ? 'preview-obs-editable' : undefined}
                onClick={onObsClick}
                onPointerDown={onObsPointerDown}
              />
            ) : (
              <rect
                x={obs.x + pad}
                y={obs.y + pad}
                width={obs.w}
                height={obs.h}
                fill={fill}
                stroke={strokeCol}
                strokeWidth={strokeW}
                transform={rotTransform}
                className={canDelete ? 'preview-obs-deletable' : canEdit ? 'preview-obs-editable' : undefined}
                onClick={onObsClick}
                onPointerDown={onObsPointerDown}
              />
            )}
            {isSel && (() => {
              const pillThick = Math.max(0.14, Math.max(vbW, vbH) * 0.015);
              const hPillW = Math.min(Math.max(0.45, Math.max(vbW, vbH) * 0.048), obs.w * 0.52);
              const vPillH = Math.min(Math.max(0.45, Math.max(vbW, vbH) * 0.048), obs.h * 0.52);
              const cornerR = Math.max(0.11, Math.max(vbW, vbH) * 0.013);
              const startDrag = (mode: 'n' | 's' | 'e' | 'w' | 'nw' | 'ne' | 'sw' | 'se') => (e: React.PointerEvent) => {
                e.stopPropagation();
                const pt = toMetersPoint(e.clientX, e.clientY);
                if (!pt) return;
                svgRef.current?.setPointerCapture?.(e.pointerId);
                setObsDrag({
                  id: obs.id,
                  mode,
                  startPt: pt,
                  origX: obs.x,
                  origY: obs.y,
                  origW: obs.w,
                  origH: obs.h,
                });
              };
              const edges: Array<{ id: 'n' | 's' | 'e' | 'w'; cx: number; cy: number; w: number; h: number; cur: string }> = [
                { id: 'n', cx: obs.x + obs.w / 2 + pad, cy: obs.y + pad, w: hPillW, h: pillThick, cur: 'ns-resize' },
                { id: 's', cx: obs.x + obs.w / 2 + pad, cy: obs.y + obs.h + pad, w: hPillW, h: pillThick, cur: 'ns-resize' },
                { id: 'w', cx: obs.x + pad, cy: obs.y + obs.h / 2 + pad, w: pillThick, h: vPillH, cur: 'ew-resize' },
                { id: 'e', cx: obs.x + obs.w + pad, cy: obs.y + obs.h / 2 + pad, w: pillThick, h: vPillH, cur: 'ew-resize' },
              ];
              const corners: Array<{ id: 'nw' | 'ne' | 'sw' | 'se'; cx: number; cy: number; cur: string }> = [
                { id: 'nw', cx: obs.x + pad, cy: obs.y + pad, cur: 'nwse-resize' },
                { id: 'ne', cx: obs.x + obs.w + pad, cy: obs.y + pad, cur: 'nesw-resize' },
                { id: 'sw', cx: obs.x + pad, cy: obs.y + obs.h + pad, cur: 'nesw-resize' },
                { id: 'se', cx: obs.x + obs.w + pad, cy: obs.y + obs.h + pad, cur: 'nwse-resize' },
              ];
              const isActivelyResizing = obsDrag && obsDrag.id === obs.id && obsDrag.mode !== 'move';
              const badgeFont = Math.max(0.32, Math.max(vbW, vbH) * 0.036);
              const badgeText = `${obs.w.toFixed(2)} × ${obs.h.toFixed(2)} m`;
              const badgeW = badgeText.length * badgeFont * 0.58 + badgeFont * 0.9;
              const badgeH = badgeFont * 1.55;
              return (
                <>
                  {edges.map((ed) => (
                    <rect
                      key={ed.id}
                      x={ed.cx - ed.w / 2}
                      y={ed.cy - ed.h / 2}
                      width={ed.w}
                      height={ed.h}
                      rx={pillThick / 2}
                      fill="#fffef8"
                      stroke="#2d6cdf"
                      strokeWidth={strokeW * 0.65}
                      style={{ cursor: ed.cur }}
                      onPointerDown={startDrag(ed.id)}
                    />
                  ))}
                  {corners.map((cn) => (
                    <circle
                      key={cn.id}
                      cx={cn.cx}
                      cy={cn.cy}
                      r={cornerR}
                      fill="#fffef8"
                      stroke="#2d6cdf"
                      strokeWidth={strokeW * 0.65}
                      style={{ cursor: cn.cur }}
                      onPointerDown={startDrag(cn.id)}
                    />
                  ))}
                  {isActivelyResizing && (
                    <g style={{ pointerEvents: 'none' }}>
                      <rect
                        x={obs.x + obs.w / 2 + pad - badgeW / 2}
                        y={Math.max(0.1, obs.y + pad - badgeH - 0.18)}
                        width={badgeW}
                        height={badgeH}
                        rx={badgeH * 0.25}
                        fill="#2b3326"
                        opacity={0.94}
                      />
                      <text
                        x={obs.x + obs.w / 2 + pad}
                        y={Math.max(0.1, obs.y + pad - badgeH - 0.18) + badgeH * 0.68}
                        textAnchor="middle"
                        fontSize={badgeFont}
                        fontWeight="bold"
                        fill="#ffffff"
                      >
                        {badgeText}
                      </text>
                    </g>
                  )}
                </>
              );
            })()}
          </g>
        );
      })}
      {layout.windows?.map((win) => (
        <g key={win.id} style={{ pointerEvents: 'none' }}>
          <line
            x1={win.x1 + pad}
            y1={win.y1 + pad}
            x2={win.x2 + pad}
            y2={win.y2 + pad}
            stroke="#e4f5fc"
            strokeWidth={Math.max(0.18, Math.max(vbW, vbH) * 0.02)}
          />
          <line
            x1={win.x1 + pad}
            y1={win.y1 + pad}
            x2={win.x2 + pad}
            y2={win.y2 + pad}
            stroke="#3c8dad"
            strokeWidth={Math.max(0.09, Math.max(vbW, vbH) * 0.01)}
          />
        </g>
      ))}
      {wallDraft && (
        <line
          x1={wallDraft.a[0] + pad}
          y1={wallDraft.a[1] + pad}
          x2={wallDraft.b[0] + pad}
          y2={wallDraft.b[1] + pad}
          stroke="#b94828"
          strokeWidth={Math.max(0.14, Math.max(vbW, vbH) * 0.015)}
          strokeLinecap="round"
        />
      )}
      {layout.cameras.map((cam) => (
        <circle key={cam.id} cx={cam.x + pad} cy={cam.y + pad} r={Math.max(0.18, Math.max(vbW, vbH) * 0.022)} fill="#765d42" />
      ))}
      <text x={vbW / 2} y={pad * 0.55} textAnchor="middle" fontSize={Math.max(0.45, vbH * 0.055)} fill="#59634f">
        {layout.widthM} m
      </text>
      <text x={pad * 0.45} y={vbH / 2} textAnchor="middle" fontSize={Math.max(0.45, vbH * 0.055)} fill="#59634f" transform={`rotate(-90 ${pad * 0.45} ${vbH / 2})`}>
        {layout.heightM} m
      </text>
    </svg>
  );
}

function ImportedPreviewWizard({
  importedResult,
  placeholder,
  editTool,
  selectedRoomId,
  selectedObsId,
  showUnderlay,
  onEditTool,
  onSelectRoom,
  onSelectObs,
  onToggleUnderlay,
  onUpdateRooms,
  onUpdateObstacle,
  onDeleteObstacle,
  onAddWall,
  onStampObstacle,
  onRetryPremium,
  importing,
}: {
  importedResult: ImportedLayoutResponse | null;
  placeholder: React.ReactNode;
  editTool: PreviewEditTool;
  selectedRoomId: string | null;
  selectedObsId: string | null;
  showUnderlay: boolean;
  onEditTool: (t: PreviewEditTool) => void;
  onSelectRoom: (id: string | null) => void;
  onSelectObs: (id: string | null) => void;
  onToggleUnderlay: (checked: boolean) => void;
  onUpdateRooms: (updater: (rooms: RoomZone[]) => RoomZone[]) => void;
  onUpdateObstacle: (obsId: string, patch: Partial<Obstacle>) => void;
  onDeleteObstacle: (obsId: string) => void;
  onAddWall: (x1: number, y1: number, x2: number, y2: number) => void;
  onStampObstacle: (kind: 'pos' | 'shelf' | 'entrance', cx: number, cy: number) => void;
  onRetryPremium?: () => void;
  importing?: boolean;
}) {
  const rooms = importedResult?.layout.rooms ?? [];
  const selectedRoom = rooms.find((r) => r.id === selectedRoomId) ?? rooms[0] ?? null;
  const selectedObs = importedResult?.layout.obstacles.find((o) => o.id === selectedObsId) ?? null;

  return (
    <div className="custom-layout-preview">
      <div className="custom-preview-head">
        <strong>
          {importedResult
            ? `${importedResult.layout.widthM} × ${importedResult.layout.heightM} m · ${importedResult.layout.obstacles.length} vật thể`
            : 'Xem trước kết quả tách bản vẽ'}
        </strong>
        {importedResult && (
          <div className="import-preview-badges">
            <span className="import-mode-badge">
              {(() => {
                const m = importedResult.meta.mode || '';
                if (m.includes('gemini-4-hydrogen') || m.includes('gemini-3.8-flash')) return 'AI Pro';
                if (m.startsWith('vision-first')) return 'Vision AI';
                if (m.includes('dxf')) return 'DXF';
                if (m.includes('pdf')) return 'Vector PDF';
                if (m.includes('svg')) return 'SVG';
                if (m.includes('photo')) return 'AI Ảnh chụp';
                return 'Tự động';
              })()}
            </span>
            {onRetryPremium &&
              !importedResult.meta.mode.includes('gemini-4-hydrogen') &&
              !importedResult.meta.mode.includes('gemini-3.8-flash') && (
                <button
                  type="button"
                  className="import-pro-rerun-btn"
                  disabled={importing}
                  onClick={onRetryPremium}
                  title="Chạy lại bước tách chi tiết bằng AI Pro"
                >
                  <Sparkles size={12} /> Chạy lại AI Pro
                </button>
              )}
          </div>
        )}
      </div>

      {importedResult && (
        <div className="wizard-toolbar" role="toolbar" aria-label="Công cụ tinh chỉnh bản vẽ">
          <button
            type="button"
            className={`wizard-tool-btn${editTool === 'room' ? ' active' : ''}`}
            onClick={() => onEditTool('room')}
            title="Chọn hoặc nhấn phòng để sửa tên, loại và mức giám sát"
          >
            <MousePointer2 size={12} /> Chọn phòng
          </button>
          <button
            type="button"
            className={`wizard-tool-btn${editTool === 'edit-obs' ? ' active' : ''}`}
            onClick={() => onEditTool('edit-obs')}
            title="Kéo thả để dời hoặc kéo góc để đổi kích thước vật thể"
          >
            <Crop size={12} /> Di chuyển / Cỡ
          </button>
          <button
            type="button"
            className={`wizard-tool-btn${editTool === 'delete-obs' ? ' active' : ''}`}
            onClick={() => onEditTool('delete-obs')}
            title="Nhấp vào vật thể thừa trên bản vẽ để xóa nhanh"
          >
            <Eraser size={12} /> Xóa vật thể
          </button>
          <button
            type="button"
            className={`wizard-tool-btn${editTool === 'draw-wall' ? ' active' : ''}`}
            onClick={() => onEditTool('draw-wall')}
            title="Kéo thả trên bản vẽ để vẽ thêm tường / vách mọi góc độ"
          >
            <BrickWall size={12} /> Vẽ tường
          </button>
          <button
            type="button"
            className={`wizard-tool-btn${editTool === 'stamp-pos' ? ' active' : ''}`}
            onClick={() => onEditTool('stamp-pos')}
            title="Bấm lên bản vẽ để đặt nhanh Quầy thu ngân (POS)"
          >
            + POS
          </button>
          <button
            type="button"
            className={`wizard-tool-btn${editTool === 'stamp-shelf' ? ' active' : ''}`}
            onClick={() => onEditTool('stamp-shelf')}
            title="Bấm lên bản vẽ để đặt nhanh Kệ hàng"
          >
            + Kệ
          </button>
          <button
            type="button"
            className={`wizard-tool-btn${editTool === 'stamp-door' ? ' active' : ''}`}
            onClick={() => onEditTool('stamp-door')}
            title="Bấm lên bản vẽ để đặt nhanh Cửa ra vào"
          >
            + Cửa
          </button>
        </div>
      )}

      <div className="custom-preview-stage">
        {importedResult ? (
          <LayoutPreviewSvg
            layout={importedResult.layout}
            underlayDataUrl={importedResult.meta.underlayDataUrl}
            showUnderlay={showUnderlay}
            editTool={editTool}
            selectedRoomId={selectedRoom?.id ?? null}
            selectedObsId={selectedObs?.id ?? null}
            onSelectRoom={(id) => onSelectRoom(id)}
            onSelectObs={onSelectObs}
            onUpdateObstacle={onUpdateObstacle}
            onDeleteObstacle={onDeleteObstacle}
            onAddWall={onAddWall}
            onStampObstacle={onStampObstacle}
          />
        ) : (
          placeholder
        )}
      </div>

      {importedResult && editTool === 'edit-obs' && (
        selectedObs ? (
          <div className="wizard-room-card" style={{ marginTop: 6 }}>
            <div className="wizard-room-actions">
              <strong style={{ fontSize: 12 }}>
                {selectedObs.label || (selectedObs.type === 'pos' ? 'POS' : selectedObs.type === 'entrance' ? 'Cửa' : selectedObs.fixture || 'Kệ')} ({selectedObs.w}×{selectedObs.h}m)
              </strong>
              <label className="wizard-risk-inline">
                <span>Cao (m)</span>
                <input
                  type="number"
                  min={0.3}
                  max={6}
                  step={0.1}
                  value={selectedObs.elev}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    if (Number.isFinite(v)) onUpdateObstacle(selectedObs.id, { elev: round2(clamp(v, 0.3, 6)) });
                  }}
                />
              </label>
              <button
                type="button"
                onClick={() => {
                  if (selectedObs.type === 'entrance') {
                    onUpdateObstacle(selectedObs.id, { angle: (selectedObs.angle + 90) % 180 });
                  } else {
                    const cx = selectedObs.x + selectedObs.w * 0.5;
                    const cy = selectedObs.y + selectedObs.h * 0.5;
                    const nw = selectedObs.h;
                    const nh = selectedObs.w;
                    onUpdateObstacle(selectedObs.id, {
                      w: nw,
                      h: nh,
                      x: round2(clamp(cx - nw * 0.5, 0, Math.max(0, importedResult.layout.widthM - nw))),
                      y: round2(clamp(cy - nh * 0.5, 0, Math.max(0, importedResult.layout.heightM - nh))),
                    });
                  }
                }}
                title="Xoay 90°"
              >
                <RotateCw size={12} /> Xoay 90°
              </button>
              <button
                type="button"
                className="wizard-del-btn"
                onClick={() => {
                  onDeleteObstacle(selectedObs.id);
                  onSelectObs(null);
                }}
              >
                Xóa
              </button>
            </div>
          </div>
        ) : (
          <p className="custom-preview-note">Bấm vào vật thể bất kỳ để kéo dời, kéo góc xanh để đổi kích thước, hoặc xoay 90°.</p>
        )
      )}
      {importedResult && (editTool === 'stamp-pos' || editTool === 'stamp-shelf' || editTool === 'stamp-door') && (
        <p className="custom-preview-note">Bấm trực tiếp lên vị trí trên bản vẽ để đặt nhanh vật thể mới.</p>
      )}
      {importedResult && editTool === 'delete-obs' && (
        <p className="custom-preview-note">Nhấp trực tiếp lên kệ, cột hoặc khối thừa trên khung xem trước để xóa bỏ.</p>
      )}
      {importedResult && editTool === 'draw-wall' && (
        <p className="custom-preview-note">Nhấn giữ và kéo từ điểm đầu đến điểm cuối trên bản vẽ để dựng vách ngăn (kể cả tường xéo).</p>
      )}

      {importedResult?.meta.warnings.map((w, i) => (
        <p key={i} className="import-warn">{w}</p>
      ))}

      {rooms.length > 0 && (
        <div className="import-rooms-list">
          <span className="import-rooms-title">Phòng / Khu vực ({rooms.length}) · bấm để chọn &amp; tinh chỉnh:</span>
          <div className="import-rooms-pills">
            {rooms.map((rm) => {
              const isSel = selectedRoom?.id === rm.id;
              return (
                <button
                  key={rm.id}
                  type="button"
                  className={`import-room-pill${rm.monitor ? ' active' : ''}${isSel ? ' selected' : ''}`}
                  onClick={() => onSelectRoom(rm.id)}
                  onDoubleClick={() => onUpdateRooms((list) => list.map((it) => (it.id === rm.id ? { ...it, monitor: !it.monitor } : it)))}
                  title="Bấm để chỉnh chi tiết phòng; nhấp đúp để bật/tắt giám sát"
                >
                  {rm.monitor ? rm.name : `${rm.name} · Không cam`}
                </button>
              );
            })}
          </div>

          {selectedRoom && (
            <div className="wizard-room-card">
              <div className="wizard-room-row">
                <input
                  type="text"
                  className="wizard-room-name"
                  aria-label="Tên phòng"
                  value={selectedRoom.name}
                  maxLength={40}
                  onChange={(e) => {
                    const val = e.target.value;
                    onUpdateRooms((list) => list.map((it) => (it.id === selectedRoom.id ? { ...it, name: val } : it)));
                  }}
                />
                <select
                  className="wizard-room-kind"
                  aria-label="Loại phòng"
                  value={selectedRoom.kind ?? 'retail'}
                  onChange={(e) => {
                    const kind = e.target.value as RoomKind;
                    onUpdateRooms((list) => list.map((it) => (it.id === selectedRoom.id ? applyRoomKind(it, kind) : it)));
                  }}
                >
                  {ROOM_KIND_LIST.map((k) => (
                    <option key={k} value={k}>
                      {ROOM_KIND_SPECS[k].label}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className={`wizard-mon-btn${selectedRoom.monitor ? ' on' : ''}`}
                  onClick={() =>
                    onUpdateRooms((list) =>
                      list.map((it) =>
                        it.id === selectedRoom.id
                          ? {
                              ...it,
                              monitor: !it.monitor,
                              riskWeight: !it.monitor ? Math.max(1, it.riskWeight || 1.5) : 0,
                            }
                          : it
                      )
                    )
                  }
                >
                  {selectedRoom.monitor ? 'Giám sát' : 'Không cam'}
                </button>
              </div>

              <div className="wizard-room-actions">
                {selectedRoom.monitor && (
                  <label className="wizard-risk-inline">
                    <span>Ưu tiên W</span>
                    <input
                      type="number"
                      min={1}
                      max={5}
                      step={0.5}
                      value={effectiveRoomRisk(selectedRoom)}
                      onChange={(e) => {
                        const v = Number(e.target.value);
                        if (!Number.isFinite(v)) return;
                        const clamped = Math.max(1, Math.min(5, v));
                        onUpdateRooms((list) =>
                          list.map((it) => (it.id === selectedRoom.id ? { ...it, riskWeight: clamped } : it))
                        );
                      }}
                    />
                  </label>
                )}
                <button
                  type="button"
                  onClick={() => {
                    const split = splitRoomPolygon(selectedRoom, 'vertical');
                    if (!split) return;
                    onUpdateRooms((list) => list.flatMap((it) => (it.id === selectedRoom.id ? split : [it])));
                    onSelectRoom(split[0].id);
                  }}
                  title="Tách phòng làm 2 theo chiều dọc"
                >
                  Tách dọc
                </button>
                <button
                  type="button"
                  onClick={() => {
                    const split = splitRoomPolygon(selectedRoom, 'horizontal');
                    if (!split) return;
                    onUpdateRooms((list) => list.flatMap((it) => (it.id === selectedRoom.id ? split : [it])));
                    onSelectRoom(split[0].id);
                  }}
                  title="Tách phòng làm 2 theo chiều ngang"
                >
                  Tách ngang
                </button>
                {rooms.length >= 2 && (
                  <select
                    className="wizard-merge-select"
                    aria-label="Ghép với phòng"
                    value=""
                    onChange={(e) => {
                      const targetId = e.target.value;
                      if (!targetId) return;
                      const target = rooms.find((r) => r.id === targetId);
                      if (!target) return;
                      const merged = mergeRooms(selectedRoom, target);
                      onUpdateRooms((list) =>
                        list
                          .filter((it) => it.id !== target.id)
                          .map((it) => (it.id === selectedRoom.id ? merged : it))
                      );
                    }}
                  >
                    <option value="">+ Ghép với phòng…</option>
                    {rooms
                      .filter((r) => r.id !== selectedRoom.id)
                      .map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.name}
                        </option>
                      ))}
                  </select>
                )}
                <button
                  type="button"
                  className="wizard-del-btn"
                  onClick={() => {
                    onUpdateRooms((list) => list.filter((it) => it.id !== selectedRoom.id));
                    onSelectRoom(null);
                  }}
                >
                  Xóa vùng
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {importedResult?.meta.underlayDataUrl && (
        <label className="import-underlay-check">
          <input type="checkbox" checked={showUnderlay} onChange={(e) => onToggleUnderlay(e.target.checked)} />
          <span>Giữ &amp; hiển thị bản vẽ nền đối chiếu</span>
        </label>
      )}
    </div>
  );
}

export function CustomLayoutModal({
  initialShowTour = false,
  draft = null,
  onSaveDraft,
  onCancel,
  onCreate,
  onStartPolygonDraw,
}: {
  initialShowTour?: boolean;
  draft?: CustomBuilderDraft | null;
  onSaveDraft?: (draft: CustomBuilderDraft | null) => void;
  onCancel: () => void;
  onCreate: (built: { layout: Layout; people: Person[]; underlayDataUrl?: string }) => void;
  onStartPolygonDraw: (seed: { name: string; widthM: number; heightM: number; ceilingHeight: number; gridM: number }) => void;
}) {
  const [modalTab, setModalTab] = useState<ModalTab>(draft?.modalTab === 'photos' ? 'shapes' : (draft?.modalTab ?? 'shapes'));
  const [name, setName] = useState(draft?.name ?? 'Mặt bằng tự thiết kế');
  const [shape, setShape] = useState<CustomBuilderMode>(draft?.shape ?? 'rect');
  const [widthM, setWidthM] = useState(draft?.widthM ?? 10);
  const [heightM, setHeightM] = useState(draft?.heightM ?? 6);
  const [ceilingHeight, setCeilingHeight] = useState(draft?.ceilingHeight ?? 3.2);
  const [gridM, setGridM] = useState(draft?.gridM ?? 0.5);
  const [turns90, setTurns90] = useState(draft?.turns90 ?? 0);
  const [starterKit, setStarterKit] = useState<'empty' | 'basic'>(draft?.starterKit ?? 'basic');
  const [tourStep, setTourStep] = useState<number | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement>(null);

  // Blueprint & Photo import state
  const [bpFile, setBpFile] = useState<File | null>(draft?.bpFile ?? null);
  const bpBlobUrlRef = useRef<string | null>(null);
  const [bpPreviewUrl, setBpPreviewUrl] = useState<string | null>(() => {
    if (draft?.bpPreviewUrl) return draft.bpPreviewUrl;
    if (draft?.bpFile && draft.bpFile.type.startsWith('image/') && !/\.tiff?$/i.test(draft.bpFile.name) && typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
      const url = URL.createObjectURL(draft.bpFile);
      bpBlobUrlRef.current = url;
      return url;
    }
    return null;
  });
  const [bpPageCount, setBpPageCount] = useState<number>(draft?.bpPageCount ?? 1);
  const [bpRecommendedPage, setBpRecommendedPage] = useState<number>(draft?.bpRecommendedPage ?? 0);
  const [bpPageIndex, setBpPageIndex] = useState<number | null>(draft?.bpPageIndex ?? null);
  const [bpPreviewTool, setBpPreviewTool] = useState<BlueprintPreviewTool>('cal');
  const [bpCropBox, setBpCropBox] = useState<BlueprintCropBox | null>(draft?.bpCropBox ?? null);
  const [bpCropDrag, setBpCropDrag] = useState<{ startX: number; startY: number; curX: number; curY: number } | null>(null);
  const [bpPreviewLoading, setBpPreviewLoading] = useState(false);
  const [bpPreviewError, setBpPreviewError] = useState('');
  const [bpWidthOpt, setBpWidthOpt] = useState(draft?.bpWidthOpt ?? '');
  const [bpHeightOpt, setBpHeightOpt] = useState(draft?.bpHeightOpt ?? '');
  const [bpCalPts, setBpCalPts] = useState<Array<[number, number]>>(draft?.bpCalPts ?? []);
  const [bpCalMeters, setBpCalMeters] = useState(draft?.bpCalMeters ?? '5');
  const [bpCalUnit, setBpCalUnit] = useState<CalUnit>(draft?.bpCalUnit ?? 'm');
  const [bpVisionTier, setBpVisionTier] = useState<'standard' | 'premium'>('standard');
  const [keepUnderlay, setKeepUnderlay] = useState(draft?.keepUnderlay ?? true);

  const [photoFiles, setPhotoFiles] = useState<File[]>(draft?.photoFiles ?? []);
  const [photoPreviews, setPhotoPreviews] = useState<string[]>(() => (
    draft?.photoFiles?.length && typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function'
      ? draft.photoFiles.map((f) => URL.createObjectURL(f))
      : []
  ));
  const [activePhotoIdx, setActivePhotoIdx] = useState(draft?.activePhotoIdx ?? 0);
  const [phWidthOpt, setPhWidthOpt] = useState(draft?.phWidthOpt ?? '');
  const [phHeightOpt, setPhHeightOpt] = useState(draft?.phHeightOpt ?? '');
  const [phCalPts, setPhCalPts] = useState<Array<[number, number]>>(draft?.phCalPts ?? []);
  const [phCalMeters, setPhCalMeters] = useState(draft?.phCalMeters ?? '3');
  const [phCalUnit, setPhCalUnit] = useState<CalUnit>(draft?.phCalUnit ?? 'm');

  const [importing, setImporting] = useState(false);
  const [importProgress, setImportProgress] = useState<ImportProgressEvent | null>(null);
  const [importError, setImportError] = useState('');
  const [importedResult, setImportedResult] = useState<ImportedLayoutResponse | null>(draft?.importedResult ?? null);
  const [previewTool, setPreviewTool] = useState<PreviewEditTool>('room');
  const [selectedWizardRoomId, setSelectedWizardRoomId] = useState<string | null>(draft?.selectedWizardRoomId ?? null);
  const [selectedWizardObsId, setSelectedWizardObsId] = useState<string | null>(null);
  const [bpDragOver, setBpDragOver] = useState(false);
  const [phDragOver, setPhDragOver] = useState(false);
  const bpAbortRef = useRef<AbortController | null>(null);
  const bpPreviewAbortRef = useRef<AbortController | null>(null);
  const wizWallSeqRef = useRef(1);
  const handleClosePreserveDraft = () => {
    onSaveDraft?.({
      modalTab, name, shape, widthM, heightM, ceilingHeight, gridM, turns90, starterKit,
      bpFile, bpWidthOpt, bpHeightOpt, bpCalPts, bpCalMeters, bpCalUnit,
      bpPageCount, bpRecommendedPage, bpPageIndex, bpCropBox,
      bpPreviewUrl: bpPreviewUrl?.startsWith('data:') ? bpPreviewUrl : null,
      keepUnderlay,
      photoFiles, activePhotoIdx, phWidthOpt, phHeightOpt, phCalPts, phCalMeters, phCalUnit,
      importedResult, selectedWizardRoomId,
    });
    onCancel();
  };
  const escStateRef = useRef({ tourStep, handleClosePreserveDraft });
  escStateRef.current = { tourStep, handleClosePreserveDraft };

  const goToTourStep = (nextIdx: number | null) => {
    setTourStep(nextIdx);
    if (nextIdx !== null) {
      const targetTab = BUILDER_TOUR_STEPS[nextIdx]?.tab;
      if (targetTab) {
        setModalTab(targetTab);
        setImportError('');
      }
    }
  };

  useEffect(() => {
    if (!initialShowTour) return;
    if (typeof window === 'undefined') {
      goToTourStep(0);
      return;
    }
    const timer = window.setTimeout(() => goToTourStep(0), 60);
    return () => window.clearTimeout(timer);
  }, [initialShowTour]);

  useEffect(() => {
    closeBtnRef.current?.focus();
    if (typeof window === 'undefined') return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        if (escStateRef.current.tourStep !== null) setTourStep(null);
        else escStateRef.current.handleClosePreserveDraft();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  useEffect(() => {
    return () => {
      bpAbortRef.current?.abort();
      bpPreviewAbortRef.current?.abort();
      if (bpBlobUrlRef.current && typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
        URL.revokeObjectURL(bpBlobUrlRef.current);
      }
    };
  }, []);

  useEffect(() => {
    return () => {
      photoPreviews.forEach((u) => URL.revokeObjectURL(u));
    };
  }, [photoPreviews]);

  const previewBuilt = useMemo(() => {
    if (shape === 'draw') return null;
    return buildCustomLayout({
      name,
      shape,
      widthM,
      heightM,
      gridM,
      ceilingHeight,
      turns90,
      starterKit,
    });
  }, [name, shape, widthM, heightM, gridM, ceilingHeight, turns90, starterKit]);

  const rotatePreview90 = () => {
    setTurns90((t) => (t + 1) % 4);
  };

  const submitBuilder = () => {
    onSaveDraft?.(null);
    if (modalTab !== 'shapes') {
      if (!importedResult) return;
      const rawLay = importedResult.layout;
      const seenObsIds = new Set<string>();
      const preparedObstacles = (rawLay.obstacles ?? []).map((o: any, idx: number) => {
        let id = String(o.id || `IMP-${idx + 1}`);
        while (seenObsIds.has(id)) id = `${id}-${idx + 1}`;
        seenObsIds.add(id);
        return {
          ...o,
          id,
          label: o.label || o.name || (o.type === 'pos' ? 'POS' : o.type === 'entrance' ? 'Cửa' : 'Kệ'),
        };
      });
      const builtLayout = normalizeLayout({
        ...rawLay,
        ceilingHeight: rawLay.ceilingHeight ?? ceilingHeight,
        pixelsPerMeter: rawLay.pixelsPerMeter || 68,
        risk: rawLay.risk ?? {},
        riskStrokes: rawLay.riskStrokes ?? [],
        cameras: rawLay.cameras ?? [],
        obstacles: preparedObstacles,
      });
      onCreate({
        layout: builtLayout,
        people: [],
        underlayDataUrl: keepUnderlay ? importedResult.meta.underlayDataUrl : undefined,
      });
      return;
    }
    if (shape === 'draw') {
      const rotatedW = turns90 % 2 === 1 ? heightM : widthM;
      const rotatedH = turns90 % 2 === 1 ? widthM : heightM;
      onStartPolygonDraw({ name, widthM: rotatedW, heightM: rotatedH, ceilingHeight, gridM });
      return;
    }
    if (previewBuilt) onCreate(previewBuilt);
  };

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    submitBuilder();
  };

  const loadBlueprintPreview = async (file: File, requestedPage?: number) => {
    bpPreviewAbortRef.current?.abort();
    const ctl = new AbortController();
    bpPreviewAbortRef.current = ctl;
    setBpPreviewLoading(true);
    setBpPreviewError('');
    try {
      const res = await previewBlueprintFile(file, requestedPage, ctl.signal);
      if (ctl.signal.aborted) return;
      if (bpBlobUrlRef.current && typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
        URL.revokeObjectURL(bpBlobUrlRef.current);
        bpBlobUrlRef.current = null;
      }
      setBpPreviewUrl(res.previewDataUrl);
      setBpPageCount(res.pageCount);
      setBpRecommendedPage(res.recommendedPage);
      setBpPageIndex(res.pageIndex);
    } catch (err: any) {
      if (err?.name !== 'AbortError' && !ctl.signal.aborted) {
        setBpPreviewError(err?.message || 'Không thể tải bản xem trước.');
      }
    } finally {
      if (bpPreviewAbortRef.current === ctl) {
        bpPreviewAbortRef.current = null;
        setBpPreviewLoading(false);
      }
    }
  };

  const onSelectBlueprint = (file: File | null) => {
    bpPreviewAbortRef.current?.abort();
    if (bpBlobUrlRef.current && typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
      URL.revokeObjectURL(bpBlobUrlRef.current);
      bpBlobUrlRef.current = null;
    }
    setBpFile(file);
    setBpCalPts([]);
    setBpCropBox(null);
    setBpCropDrag(null);
    setBpPageCount(1);
    setBpRecommendedPage(0);
    setBpPageIndex(null);
    setBpPreviewTool('cal');
    setBpPreviewError('');
    setImportedResult(null);
    setImportError('');
    if (!file) {
      setBpPreviewUrl(null);
      return;
    }
    const lowerName = file.name.toLowerCase();
    const isStandardRaster = /\.(png|jpe?g|webp)$/i.test(lowerName) || (file.type.startsWith('image/') && !/\.(tiff?|bmp)$/i.test(lowerName) && !/svg/i.test(file.type));
    if (isStandardRaster && typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
      const url = URL.createObjectURL(file);
      bpBlobUrlRef.current = url;
      setBpPreviewUrl(url);
      return;
    }
    setBpPreviewUrl(null);
    if (/\.(pdf|dxf|svg|tiff?|bmp)$/i.test(lowerName)) {
      void loadBlueprintPreview(file);
    }
  };

  const switchBlueprintPage = (nextPage: number) => {
    if (!bpFile || nextPage < 0 || nextPage >= bpPageCount || nextPage === bpPageIndex) return;
    setBpCalPts([]);
    setBpCropBox(null);
    setBpCropDrag(null);
    setBpPageIndex(nextPage);
    void loadBlueprintPreview(bpFile, nextPage);
  };

  const normalizedImgPt = (e: React.PointerEvent<HTMLDivElement>): [number, number] | null => {
    const imgEl = e.currentTarget.querySelector('img');
    const rect = (imgEl ?? e.currentTarget).getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    return [
      Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)),
      Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height)),
    ];
  };

  const onSelectPhotos = (files: FileList | null) => {
    photoPreviews.forEach((u) => URL.revokeObjectURL(u));
    const list = files ? Array.from(files).slice(0, 20) : [];
    setPhotoFiles(list);
    setPhotoPreviews(list.map((f) => URL.createObjectURL(f)));
    setActivePhotoIdx(0);
    setPhCalPts([]);
    setImportedResult(null);
    setImportError('');
  };

  const handleClickCalPoint = (
    e: React.MouseEvent<HTMLDivElement>,
    setter: React.Dispatch<React.SetStateAction<Array<[number, number]>>>
  ) => {
    const imgEl = e.currentTarget.querySelector('img');
    const rect = (imgEl ?? e.currentTarget).getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    setter((prev) => (prev.length >= 2 ? [[nx, ny]] : [...prev, [nx, ny]]));
  };

  const cancelBlueprintImport = () => {
    bpAbortRef.current?.abort();
    bpAbortRef.current = null;
    setImporting(false);
    setImportProgress(null);
  };

  const updateImportedRooms = (updater: (rooms: RoomZone[]) => RoomZone[]) => {
    setImportedResult((cur) => {
      if (!cur) return cur;
      return {
        ...cur,
        layout: {
          ...cur.layout,
          rooms: updater(cur.layout.rooms ?? []),
        },
      };
    });
  };

  const deleteImportedObstacle = (obsId: string) => {
    setImportedResult((cur) => {
      if (!cur) return cur;
      return {
        ...cur,
        layout: {
          ...cur.layout,
          obstacles: cur.layout.obstacles.filter((o) => o.id !== obsId),
        },
      };
    });
  };

  const updateImportedObstacle = (obsId: string, patch: Partial<Obstacle>) => {
    setImportedResult((cur) => {
      if (!cur) return cur;
      return {
        ...cur,
        layout: {
          ...cur.layout,
          obstacles: cur.layout.obstacles.map((o) => (o.id === obsId ? { ...o, ...patch } : o)),
        },
      };
    });
  };

  const stampImportedObstacle = (kind: 'pos' | 'shelf' | 'entrance', cx: number, cy: number) => {
    setImportedResult((cur) => {
      if (!cur) return cur;
      const seq = wizWallSeqRef.current;
      wizWallSeqRef.current = seq + 1;
      const id = `WIZ-OBS-${Date.now()}-${seq}`;
      const w = kind === 'pos' ? 1.2 : kind === 'entrance' ? 1.0 : 1.6;
      const h = kind === 'pos' ? 0.7 : kind === 'entrance' ? 0.28 : 0.55;
      const elev = kind === 'pos' ? 1.05 : kind === 'entrance' ? 2.2 : 1.45;
      const newObs: Obstacle = {
        id,
        type: kind,
        ...(kind === 'shelf' ? { fixture: 'gondola' as const } : {}),
        label: kind === 'pos' ? 'Quầy thu ngân' : kind === 'entrance' ? 'Cửa ra vào' : 'Kệ hàng',
        x: round2(clamp(cx - w * 0.5, 0, Math.max(0, cur.layout.widthM - w))),
        y: round2(clamp(cy - h * 0.5, 0, Math.max(0, cur.layout.heightM - h))),
        w,
        h,
        elev,
        angle: 0,
      };
      setSelectedWizardObsId(id);
      setPreviewTool('edit-obs');
      return {
        ...cur,
        layout: {
          ...cur.layout,
          obstacles: [...cur.layout.obstacles, newObs],
        },
      };
    });
  };

  const addImportedWall = (x1: number, y1: number, x2: number, y2: number) => {
    setImportedResult((cur) => {
      if (!cur) return cur;
      const existingIds = new Set(cur.layout.obstacles.map((o) => o.id));
      let seq = wizWallSeqRef.current;
      let wallId = `WIZ-WALL-${Date.now()}-${seq}`;
      while (existingIds.has(wallId)) {
        seq += 1;
        wallId = `WIZ-WALL-${Date.now()}-${seq}`;
      }
      wizWallSeqRef.current = seq + 1;

      const wall = createContainedWizardWall(cur.layout, x1, y1, x2, y2, ceilingHeight, wallId);
      if (!wall) return cur;
      return {
        ...cur,
        layout: {
          ...cur.layout,
          obstacles: [
            ...cur.layout.obstacles,
            wall,
          ],
        },
      };
    });
  };

  const runBlueprintImport = async (tierOverride?: 'standard' | 'premium') => {
    if (!bpFile) return;
    const activeTier = tierOverride ?? bpVisionTier;
    if (tierOverride) setBpVisionTier(tierOverride);
    bpAbortRef.current?.abort();
    const ctl = new AbortController();
    bpAbortRef.current = ctl;
    setImporting(true);
    setImportProgress({ stage: 'init', pct: 4, message: 'Đang gửi bản vẽ tới bộ phân tích…' });
    setImportError('');
    try {
      const fd = new FormData();
      fd.append('file', bpFile);
      fd.append('ceilingHeight', String(ceilingHeight));
      fd.append('visionTier', activeTier);
      if (bpWidthOpt.trim()) fd.append('widthM', bpWidthOpt.trim());
      if (bpHeightOpt.trim()) fd.append('heightM', bpHeightOpt.trim());
      if (bpPageIndex !== null && Number.isInteger(bpPageIndex) && bpPageIndex >= 0) {
        fd.append('pageIndex', String(bpPageIndex));
      }
      if (bpCropBox) {
        fd.append('cropBox', JSON.stringify(bpCropBox));
      }
      if (bpCalPts.length === 2 && Number(bpCalMeters) > 0) {
        fd.append('calibrationLine', JSON.stringify({
          x1: bpCalPts[0][0], y1: bpCalPts[0][1],
          x2: bpCalPts[1][0], y2: bpCalPts[1][1],
          meters: toMeters(Number(bpCalMeters), bpCalUnit),
        }));
      }
      const res = await importBlueprintStream(fd, (ev) => setImportProgress(ev), ctl.signal);
      setImportedResult(res);
      setSelectedWizardRoomId(res.layout.rooms?.[0]?.id ?? null);
      setPreviewTool('room');
    } catch (err: any) {
      if (err?.name === 'AbortError' || ctl.signal.aborted) {
        setImportError('');
      } else {
        setImportError(err?.message || 'Không thể phân tích bản vẽ.');
      }
    } finally {
      if (bpAbortRef.current === ctl) bpAbortRef.current = null;
      setImporting(false);
    }
  };

  const runPhotosImport = async () => {
    if (!photoFiles.length) return;
    setImporting(true);
    setImportError('');
    const stages: Array<[number, string]> = [
      [15, `Đang gửi ${photoFiles.length} ảnh chụp cửa hàng…`],
      [42, 'Đang nhận dạng phối cảnh tường, trần & sàn…'],
      [72, 'Đang khớp góc quay và dựng nội thất 2.5D…'],
      [90, 'Đang hoàn tất bản nháp mặt bằng…'],
    ];
    let stageIdx = 0;
    setImportProgress({ stage: 'photos', pct: stages[0][0], message: stages[0][1] });
    const progressTimer = setInterval(() => {
      stageIdx = Math.min(stages.length - 1, stageIdx + 1);
      setImportProgress({ stage: 'photos', pct: stages[stageIdx][0], message: stages[stageIdx][1] });
    }, 850);
    try {
      const fd = new FormData();
      photoFiles.forEach((f) => fd.append('files', f));
      fd.append('ceilingHeight', String(ceilingHeight));
      if (phWidthOpt.trim()) fd.append('widthM', phWidthOpt.trim());
      if (phHeightOpt.trim()) fd.append('heightM', phHeightOpt.trim());
      if (phCalPts.length === 2 && Number(phCalMeters) > 0) {
        fd.append('photoScaleLine', JSON.stringify({
          imageIndex: activePhotoIdx,
          x1: phCalPts[0][0], y1: phCalPts[0][1],
          x2: phCalPts[1][0], y2: phCalPts[1][1],
          meters: toMeters(Number(phCalMeters), phCalUnit),
        }));
      }
      const res = await importPhotosLayout(fd);
      setImportProgress({ stage: 'done', pct: 100, message: 'Hoàn tất tái tạo mô hình!' });
      setImportedResult(res);
      setSelectedWizardRoomId(res.layout.rooms?.[0]?.id ?? null);
      setPreviewTool('room');
    } catch (err: any) {
      setImportError(err?.message || 'Không thể tái tạo mô hình từ ảnh.');
    } finally {
      clearInterval(progressTimer);
      setImporting(false);
    }
  };

  const activeTour = tourStep !== null ? BUILDER_TOUR_STEPS[tourStep] : null;
  const TourIcon = activeTour?.icon ?? HelpCircle;

  return (
    <div
      className="modal"
      role="dialog"
      aria-modal="true"
      aria-labelledby="custom-layout-title"
      onClick={(event) => { if (event.target === event.currentTarget && tourStep === null) handleClosePreserveDraft(); }}
    >
      <form className="modal-box custom-layout-modal" onSubmit={handleSubmit}>
        <div className="tutorial-header">
          <div>
            <span className="eyebrow">TRÌNH TẠO MẶT BẰNG MỚI</span>
            <h2 id="custom-layout-title">Tự tạo layout &amp; khung tường cửa hàng</h2>
          </div>
          <div className="custom-modal-head-actions">
            <button
              type="button"
              className="custom-tour-trigger"
              aria-label="Hướng dẫn tạo layout"
              onClick={() => goToTourStep(0)}
            >
              <Sparkles size={13} /> Hướng dẫn 4 bước
            </button>
            <button ref={closeBtnRef} type="button" className="tutorial-close" aria-label="Đóng trình tạo layout" onClick={handleClosePreserveDraft}>
              <X size={16} />
            </button>
          </div>
        </div>

        <div className="import-mode-tabs" role="tablist" aria-label="Phương thức tạo mặt bằng" data-layout-tour="modes">
          <button
            type="button"
            role="tab"
            aria-selected={modalTab === 'shapes'}
            className={`import-mode-tab${modalTab === 'shapes' ? ' active' : ''}`}
            onClick={() => setModalTab('shapes')}
          >
            <PenTool size={14} /> Tự chọn dáng &amp; vẽ tay
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={modalTab === 'blueprint'}
            className={`import-mode-tab${modalTab === 'blueprint' ? ' active' : ''}`}
            title="Hỗ trợ PNG, JPG, WebP, BMP, TIFF, PDF, DXF, SVG"
            onClick={() => { setModalTab('blueprint'); setImportError(''); }}
          >
            <FileUp size={14} /> Từ Bản vẽ (PNG/PDF/DXF)
          </button>
        </div>

        {modalTab === 'shapes' && (
          <div key="shapes" className="custom-layout-grid">
            <div className="custom-layout-form">
              <label className="field">
                <span>Tên cửa hàng</span>
                <input
                  type="text"
                  value={name}
                  maxLength={60}
                  placeholder="Ví dụ: Cửa hàng 24h"
                  onChange={(e) => setName(e.target.value)}
                />
              </label>

              <div className="field" data-layout-tour="shapes">
                <span>Dáng mặt bằng tường bao</span>
                <div className="shape-option-grid" role="radiogroup" aria-label="Dáng mặt bằng tường bao">
                  {SHAPE_OPTIONS.map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      className={`shape-option-btn${shape === opt.id ? ' active' : ''}`}
                      aria-pressed={shape === opt.id}
                      onClick={() => setShape(opt.id)}
                    >
                      <strong>{opt.label}</strong>
                      <small>{opt.hint}</small>
                    </button>
                  ))}
                </div>
              </div>

              <div className="custom-dims-block" data-layout-tour="dims">
                <div className="row room-dim-pair">
                  <NumberField
                    label={shape === 'draw' ? 'Khung lưới rộng (m)' : 'Rộng gốc (m)'}
                    stepName="Rộng mẫu mới"
                    value={widthM}
                    min={3}
                    max={150}
                    step={0.5}
                    unit="m"
                    stepButtons
                    onChange={setWidthM}
                  />
                  <NumberField
                    label={shape === 'draw' ? 'Khung lưới dài (m)' : 'Dài gốc (m)'}
                    stepName="Dài mẫu mới"
                    value={heightM}
                    min={3}
                    max={150}
                    step={0.5}
                    unit="m"
                    stepButtons
                    onChange={setHeightM}
                  />
                </div>

                <div className="row room-dim-pair">
                  <NumberField
                    label="Chiều cao trần (m)"
                    stepName="Trần mẫu mới"
                    value={ceilingHeight}
                    min={2.4}
                    max={6}
                    step={0.1}
                    unit="m"
                    stepButtons
                    onChange={setCeilingHeight}
                  />
                  <NumberField
                    label="Độ mịn lưới (m)"
                    stepName="Lưới mẫu mới"
                    value={gridM}
                    min={0.1}
                    max={2}
                    step={0.05}
                    buttonStep={0.1}
                    unit="m"
                    stepButtons
                    onChange={setGridM}
                  />
                </div>
              </div>

              {shape !== 'draw' && (
                <div className="field">
                  <span>Khởi tạo nội thất ban đầu</span>
                  <div className="segmented-pills segmented-2" role="group" aria-label="Khởi tạo nội thất ban đầu">
                    <button type="button" className={starterKit === 'basic' ? 'active' : ''} onClick={() => setStarterKit('basic')}>
                      Cửa + Quầy POS + 4 Cam
                    </button>
                    <button type="button" className={starterKit === 'empty' ? 'active' : ''} onClick={() => setStarterKit('empty')}>
                      Tường bao trống
                    </button>
                  </div>
                </div>
              )}
            </div>

            <div className="custom-layout-preview" data-layout-tour="preview">
              <div className="custom-preview-head">
                <strong>
                  {shape === 'draw'
                    ? 'Vẽ đường bao trên sơ đồ'
                    : `${previewBuilt!.layout.widthM} × ${previewBuilt!.layout.heightM} m · ${floorArea(previewBuilt!.layout)} m²`}
                </strong>
                {shape !== 'draw' && (
                  <button type="button" className="preview-rotate-btn" onClick={rotatePreview90} title="Xoay toàn bộ khung & nội thất 90°">
                    <RotateCw size={12} /> Xoay 90° ({turns90 * 90}°)
                  </button>
                )}
              </div>

              <div className="custom-preview-stage">
                {shape === 'draw' ? (
                  <div className="custom-draw-placeholder">
                    <PenTool size={26} />
                    <strong>Chế độ vẽ đường bao tự do</strong>
                    <p>Nhấp các góc tường trực tiếp trên mặt bằng {widthM}×{heightM} m rồi nhấn <b>Hoàn tất khung</b> để dựng tường bao đa giác bất kỳ.</p>
                  </div>
                ) : <LayoutPreviewSvg layout={previewBuilt!.layout} />}
              </div>
              <p className="custom-preview-note">
                Sau khi tạo, bạn có thể dùng công cụ <b>Dựng vách (W)</b> ở thanh bên trái để ngăn kho hoặc dựng vách bất kỳ.
              </p>
            </div>
          </div>
        )}

        {modalTab === 'blueprint' && (
          <div key="blueprint" className="custom-layout-grid">
            <div className="custom-layout-form" data-layout-tour="blueprint-panel">
              <label
                className={`import-dropzone${bpDragOver ? ' dragging' : ''}`}
                onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); setBpDragOver(true); }}
                onDragLeave={(e) => { e.preventDefault(); e.stopPropagation(); setBpDragOver(false); }}
                onDrop={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  setBpDragOver(false);
                  const file = e.dataTransfer.files?.[0] ?? null;
                  if (file) onSelectBlueprint(file);
                }}
              >
                <FileUp size={20} />
                <span>{bpFile ? bpFile.name : 'Kéo thả hoặc bấm để chọn bản vẽ (.png, .jpg, .pdf, .dxf, .svg)'}</span>
                <input
                  type="file"
                  accept=".png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff,.pdf,.dxf,.svg"
                  hidden
                  onChange={(e) => onSelectBlueprint(e.target.files?.[0] ?? null)}
                />
              </label>

              <div className="row room-dim-pair">
                <label className="field">
                  <span>Rộng (m, tùy chọn)</span>
                  <input type="number" step="0.1" min="3" max="150" placeholder="Tự nhận diện" value={bpWidthOpt} onChange={(e) => setBpWidthOpt(e.target.value)} />
                </label>
                <label className="field">
                  <span>Dài (m, tùy chọn)</span>
                  <input type="number" step="0.1" min="3" max="150" placeholder="Tự nhận diện" value={bpHeightOpt} onChange={(e) => setBpHeightOpt(e.target.value)} />
                </label>
              </div>

              {bpFile && (bpPreviewUrl || bpPreviewLoading || bpPreviewError || bpPageCount > 1) && (
                <div className="import-cal-wrap">
                  {bpPageCount > 1 && (
                    <div className="import-page-bar">
                      <button
                        type="button"
                        disabled={bpPreviewLoading || (bpPageIndex ?? 0) <= 0}
                        onClick={() => switchBlueprintPage((bpPageIndex ?? 0) - 1)}
                        aria-label="Trang PDF trước"
                      >
                        <ChevronLeft size={14} />
                      </button>
                      <select
                        value={bpPageIndex ?? 0}
                        disabled={bpPreviewLoading}
                        onChange={(e) => switchBlueprintPage(Number(e.target.value))}
                        aria-label="Chọn trang PDF"
                      >
                        {Array.from({ length: bpPageCount }, (_, idx) => (
                          <option key={idx} value={idx}>
                            Trang {idx + 1}/{bpPageCount}{idx === bpRecommendedPage ? ' (Đề xuất)' : ''}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        disabled={bpPreviewLoading || (bpPageIndex ?? 0) >= bpPageCount - 1}
                        onClick={() => switchBlueprintPage((bpPageIndex ?? 0) + 1)}
                        aria-label="Trang PDF sau"
                      >
                        <ChevronRight size={14} />
                      </button>
                    </div>
                  )}

                  {bpPreviewUrl && (
                    <>
                      <div className="import-cal-head">
                        <div className="import-preview-mode-pills" role="group" aria-label="Chế độ xem trước bản vẽ">
                          <button
                            type="button"
                            className={bpPreviewTool === 'cal' ? 'active' : ''}
                            onClick={() => setBpPreviewTool('cal')}
                          >
                            <Ruler size={12} /> Đo 2 điểm ({bpCalPts.length}/2)
                          </button>
                          <button
                            type="button"
                            className={bpPreviewTool === 'crop' ? 'active' : ''}
                            onClick={() => setBpPreviewTool('crop')}
                          >
                            <Crop size={12} /> Cắt vùng
                          </button>
                        </div>
                        {bpPreviewTool === 'cal' ? (
                          <>
                            <input type="number" step="0.1" min="0.5" max="1500" value={bpCalMeters} onChange={(e) => setBpCalMeters(e.target.value)} aria-label="Chiều dài chuẩn" />
                            <div className="import-unit-pills" role="group" aria-label="Đơn vị hiệu chuẩn bản vẽ">
                              {(['m', 'ft', 'in'] as CalUnit[]).map((u) => (
                                <button key={u} type="button" className={bpCalUnit === u ? 'active' : ''} onClick={() => setBpCalUnit(u)}>{u}</button>
                              ))}
                            </div>
                            {bpCalPts.length > 0 && (
                              <button type="button" className="import-clear-mini" onClick={() => setBpCalPts([])}>Xóa điểm</button>
                            )}
                          </>
                        ) : (
                          <>
                            <span className="import-crop-hint">{bpCropBox ? 'Đã chọn vùng cắt' : 'Kéo trên ảnh để cắt vùng'}</span>
                            {bpCropBox && (
                              <button type="button" className="import-clear-mini" onClick={() => setBpCropBox(null)}>Xóa cắt</button>
                            )}
                          </>
                        )}
                      </div>

                      {(() => {
                        const activeBox = bpCropDrag
                          ? {
                              x0: Math.min(bpCropDrag.startX, bpCropDrag.curX),
                              y0: Math.min(bpCropDrag.startY, bpCropDrag.curY),
                              x1: Math.max(bpCropDrag.startX, bpCropDrag.curX),
                              y1: Math.max(bpCropDrag.startY, bpCropDrag.curY),
                            }
                          : bpCropBox;
                        return (
                          <div
                            className={`import-cal-canvas${bpPreviewTool === 'crop' ? ' crop-mode' : ''}`}
                            onClick={(e) => { if (bpPreviewTool === 'cal') handleClickCalPoint(e, setBpCalPts); }}
                            onPointerDown={(e) => {
                              if (bpPreviewTool !== 'crop') return;
                              const pt = normalizedImgPt(e);
                              if (!pt) return;
                              e.currentTarget.setPointerCapture?.(e.pointerId);
                              setBpCropDrag({ startX: pt[0], startY: pt[1], curX: pt[0], curY: pt[1] });
                            }}
                            onPointerMove={(e) => {
                              if (bpPreviewTool !== 'crop' || !bpCropDrag) return;
                              const pt = normalizedImgPt(e);
                              if (!pt) return;
                              setBpCropDrag((cur) => (cur ? { ...cur, curX: pt[0], curY: pt[1] } : null));
                            }}
                            onPointerUp={(e) => {
                              if (bpPreviewTool !== 'crop' || !bpCropDrag) return;
                              e.currentTarget.releasePointerCapture?.(e.pointerId);
                              const x0 = Math.min(bpCropDrag.startX, bpCropDrag.curX);
                              const y0 = Math.min(bpCropDrag.startY, bpCropDrag.curY);
                              const x1 = Math.max(bpCropDrag.startX, bpCropDrag.curX);
                              const y1 = Math.max(bpCropDrag.startY, bpCropDrag.curY);
                              setBpCropDrag(null);
                              if (x1 - x0 >= 0.03 && y1 - y0 >= 0.03) {
                                setBpCropBox({
                                  x0: Math.round(x0 * 1000) / 1000,
                                  y0: Math.round(y0 * 1000) / 1000,
                                  x1: Math.round(x1 * 1000) / 1000,
                                  y1: Math.round(y1 * 1000) / 1000,
                                });
                              }
                            }}
                            onPointerCancel={() => setBpCropDrag(null)}
                          >
                            <img src={bpPreviewUrl} alt="Bản vẽ tải lên" draggable={false} />
                            <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="import-cal-overlay">
                              {activeBox && (
                                <>
                                  <rect
                                    x={activeBox.x0 * 100}
                                    y={activeBox.y0 * 100}
                                    width={(activeBox.x1 - activeBox.x0) * 100}
                                    height={(activeBox.y1 - activeBox.y0) * 100}
                                    fill="rgba(79, 121, 66, 0.14)"
                                    stroke="#3d6329"
                                    strokeWidth="1.2"
                                    strokeDasharray="3 2"
                                  />
                                </>
                              )}
                              {bpCalPts.map(([px, py], i) => <circle key={i} cx={px * 100} cy={py * 100} r="1.8" fill="#c94b2d" />)}
                              {bpCalPts.length === 2 && (
                                <line x1={bpCalPts[0][0] * 100} y1={bpCalPts[0][1] * 100} x2={bpCalPts[1][0] * 100} y2={bpCalPts[1][1] * 100} stroke="#c94b2d" strokeWidth="1.2" />
                              )}
                            </svg>
                          </div>
                        );
                      })()}
                    </>
                  )}

                  {bpPreviewLoading && !bpPreviewUrl && (
                    <p className="import-preview-status">Đang tạo ảnh xem trước…</p>
                  )}
                  {bpPreviewError && !bpPreviewUrl && (
                    <p className="import-warn">{bpPreviewError}</p>
                  )}
                </div>
              )}

              <div className="import-tier-box" role="group" aria-label="Chế độ phân tích Vision AI">
                <div className="import-tier-head">
                  <span className="import-tier-label">
                    <Sparkles size={13} /> Chế độ Vision AI
                  </span>
                  <div className="import-tier-switch">
                    <button
                      type="button"
                      className={bpVisionTier === 'standard' ? 'active' : ''}
                      disabled={importing}
                      onClick={() => setBpVisionTier('standard')}
                    >
                      Tiêu chuẩn
                    </button>
                    <button
                      type="button"
                      className={`pro${bpVisionTier === 'premium' ? ' active' : ''}`}
                      disabled={importing}
                      onClick={() => setBpVisionTier('premium')}
                      title="Dùng AI Pro cho bước tách tường & nội thất chi tiết hơn"
                    >
                      <Sparkles size={11} /> AI Pro
                    </button>
                  </div>
                </div>
                <span className="import-tier-hint">
                  {bpVisionTier === 'premium'
                    ? 'Chính xác cao hơn cho bản vẽ phức tạp (tự động dự phòng nếu quá tải).'
                    : 'Nhanh, phù hợp cho đa số bản vẽ mặt bằng.'}
                </span>
              </div>

              <div className="import-action-row">
                <button type="button" className="primary" disabled={!bpFile || importing} onClick={() => runBlueprintImport()}>
                  {importing ? `Đang phân tích (${importProgress?.pct ?? 0}%)…` : 'Phân tích bản vẽ'}
                </button>
                {importing && (
                  <button type="button" className="import-cancel-btn" onClick={cancelBlueprintImport}>
                    Hủy
                  </button>
                )}
              </div>
              {importing && (
                <div className="import-progress-box" role="status" aria-live="polite">
                  <div className="import-progress-head">
                    <span>{importProgress?.message || 'Đang xử lý bản vẽ chi tiết…'}</span>
                    <strong>{importProgress?.pct ?? 5}%</strong>
                  </div>
                  <div className="import-progress-bar">
                    <div className="import-progress-fill" style={{ width: `${Math.max(5, Math.min(100, importProgress?.pct ?? 5))}%` }} />
                  </div>
                </div>
              )}
              {importError && <p className="import-error" role="alert">{importError}</p>}
            </div>

            <ImportedPreviewWizard
              importedResult={importedResult}
              editTool={previewTool}
              selectedRoomId={selectedWizardRoomId}
              selectedObsId={selectedWizardObsId}
              showUnderlay={keepUnderlay}
              onEditTool={setPreviewTool}
              onSelectRoom={setSelectedWizardRoomId}
              onSelectObs={setSelectedWizardObsId}
              onToggleUnderlay={setKeepUnderlay}
              onUpdateRooms={updateImportedRooms}
              onUpdateObstacle={updateImportedObstacle}
              onDeleteObstacle={deleteImportedObstacle}
              onAddWall={addImportedWall}
              onStampObstacle={stampImportedObstacle}
              onRetryPremium={bpFile ? () => runBlueprintImport('premium') : undefined}
              importing={importing}
              placeholder={
                <div className="custom-draw-placeholder">
                  <FileUp size={24} />
                  <strong>Chưa có dữ liệu phân tích</strong>
                  <p>Tải bản vẽ DXF, PDF, SVG hoặc PNG/JPG rồi bấm <b>Phân tích bản vẽ</b>.</p>
                </div>
              }
            />
          </div>
        )}

        {modalTab === 'photos' && (
          <div key="photos" className="custom-layout-grid">
            <div className="custom-layout-form" data-layout-tour="photos-panel">
              <label
                className={`import-dropzone${phDragOver ? ' dragging' : ''}`}
                onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); setPhDragOver(true); }}
                onDragLeave={(e) => { e.preventDefault(); e.stopPropagation(); setPhDragOver(false); }}
                onDrop={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  setPhDragOver(false);
                  if (e.dataTransfer.files?.length) onSelectPhotos(e.dataTransfer.files);
                }}
              >
                <Camera size={20} />
                <span>{photoFiles.length ? `Đã chọn ${photoFiles.length} ảnh chụp` : 'Kéo thả hoặc bấm để chọn 2–20 ảnh chụp cửa hàng'}</span>
                <input
                  type="file"
                  accept="image/*"
                  multiple
                  hidden
                  onChange={(e) => onSelectPhotos(e.target.files)}
                />
              </label>

              <div className="row room-dim-pair">
                <label className="field">
                  <span>Rộng ước lượng (m)</span>
                  <input type="number" step="0.1" min="3" max="150" placeholder="Theo trần / đường chuẩn" value={phWidthOpt} onChange={(e) => setPhWidthOpt(e.target.value)} />
                </label>
                <label className="field">
                  <span>Dài ước lượng (m)</span>
                  <input type="number" step="0.1" min="3" max="150" placeholder="Theo trần / đường chuẩn" value={phHeightOpt} onChange={(e) => setPhHeightOpt(e.target.value)} />
                </label>
              </div>

              {photoPreviews.length > 0 && (
                <div className="import-cal-wrap">
                  <div className="import-thumbs">
                    {photoPreviews.map((url, idx) => (
                      <button key={idx} type="button" className={idx === activePhotoIdx ? 'active' : ''} onClick={() => { setActivePhotoIdx(idx); setPhCalPts([]); }}>
                        <img src={url} alt={`Ảnh ${idx + 1}`} />
                      </button>
                    ))}
                  </div>
                  <div className="import-cal-head">
                    <span>Đánh dấu 1 đoạn chuẩn (tùy chọn): {phCalPts.length}/2 điểm</span>
                    <input type="number" step="0.1" min="0.5" max="1500" value={phCalMeters} onChange={(e) => setPhCalMeters(e.target.value)} aria-label="Chiều dài chuẩn trên ảnh" />
                    <div className="import-unit-pills" role="group" aria-label="Đơn vị hiệu chuẩn ảnh">
                      {(['m', 'ft', 'in'] as CalUnit[]).map((u) => (
                        <button key={u} type="button" className={phCalUnit === u ? 'active' : ''} onClick={() => setPhCalUnit(u)}>{u}</button>
                      ))}
                    </div>
                  </div>
                  <div className="import-cal-canvas" onClick={(e) => handleClickCalPoint(e, setPhCalPts)}>
                    <img src={photoPreviews[activePhotoIdx]} alt={`Ảnh chọn ${activePhotoIdx + 1}`} />
                    <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="import-cal-overlay">
                      {phCalPts.map(([px, py], i) => <circle key={i} cx={px * 100} cy={py * 100} r="1.8" fill="#c94b2d" />)}
                      {phCalPts.length === 2 && (
                        <line x1={phCalPts[0][0] * 100} y1={phCalPts[0][1] * 100} x2={phCalPts[1][0] * 100} y2={phCalPts[1][1] * 100} stroke="#c94b2d" strokeWidth="1.2" />
                      )}
                    </svg>
                  </div>
                </div>
              )}

              <button type="button" className="primary" disabled={!photoFiles.length || importing} onClick={runPhotosImport}>
                {importing ? `Đang tái tạo mô hình (${importProgress?.pct ?? 15}%)…` : 'Tái tạo mô hình từ ảnh'}
              </button>
              {importing && (
                <div className="import-progress-box" role="status" aria-live="polite">
                  <div className="import-progress-head">
                    <span>{importProgress?.message || 'Đang xử lý ảnh chụp cửa hàng…'}</span>
                    <strong>{importProgress?.pct ?? 15}%</strong>
                  </div>
                  <div className="import-progress-bar">
                    <div className="import-progress-fill" style={{ width: `${Math.max(5, Math.min(100, importProgress?.pct ?? 15))}%` }} />
                  </div>
                </div>
              )}
              {importError && <p className="import-error" role="alert">{importError}</p>}
            </div>

            <ImportedPreviewWizard
              importedResult={importedResult}
              editTool={previewTool}
              selectedRoomId={selectedWizardRoomId}
              selectedObsId={selectedWizardObsId}
              showUnderlay={keepUnderlay}
              onEditTool={setPreviewTool}
              onSelectRoom={setSelectedWizardRoomId}
              onSelectObs={setSelectedWizardObsId}
              onToggleUnderlay={setKeepUnderlay}
              onUpdateRooms={updateImportedRooms}
              onUpdateObstacle={updateImportedObstacle}
              onDeleteObstacle={deleteImportedObstacle}
              onAddWall={addImportedWall}
              onStampObstacle={stampImportedObstacle}
              placeholder={
                <div className="custom-draw-placeholder">
                  <Camera size={24} />
                  <strong>Chưa có dữ liệu tái tạo</strong>
                  <p>Chọn ảnh chụp góc cửa hàng (ưu tiên kèm Rộng/Dài hoặc 1 đoạn chuẩn) rồi bấm <b>Tái tạo mô hình</b>.</p>
                </div>
              }
            />
          </div>
        )}

        <div className="confirm-actions">
          <button type="button" onClick={handleClosePreserveDraft}>Hủy</button>
          <button
            type="button"
            className="primary"
            disabled={modalTab !== 'shapes' && !importedResult}
            onClick={submitBuilder}
          >
            {modalTab === 'shapes'
              ? (shape === 'draw' ? 'Bắt đầu vẽ tường bao' : 'Tạo mặt bằng')
              : 'Áp dụng vào mặt bằng'}
          </button>
        </div>
      </form>

      {activeTour && (
        <SpotlightOverlay
          targetSelector={activeTour.selector}
          preferredSide={activeTour.side}
          zIndex={60}
          ariaLabel={`Hướng dẫn tạo layout · ${activeTour.tag}`}
          onBackdropClick={() => goToTourStep(null)}
        >
          <div className="tour-card-inner">
            <div className="tour-card-header">
              <span className="tour-step-pill">{activeTour.tag}</span>
              <div className="tour-dots">
                {BUILDER_TOUR_STEPS.map((s, idx) => (
                  <button
                    key={s.id}
                    type="button"
                    className={`tour-dot${idx === tourStep ? ' active' : idx < (tourStep ?? 0) ? ' done' : ''}`}
                    onClick={() => goToTourStep(idx)}
                  >
                    0{idx + 1}
                  </button>
                ))}
              </div>
              <button type="button" className="tour-close-btn" aria-label="Đóng hướng dẫn tạo layout" onClick={() => goToTourStep(null)}>
                <X size={14} />
              </button>
            </div>
            <div className="tour-title-row">
              <span className="tour-title-icon"><TourIcon size={18} /></span>
              <div>
                <h3>{activeTour.title}</h3>
                <p className="tour-desc">{activeTour.body}</p>
              </div>
            </div>
            {activeTour.visual && (
              <div className="tour-visual">
                {activeTour.visual}
              </div>
            )}
            <div className="tour-footer">
              <span className="tour-sub-label">Bấm trực tiếp vùng sáng để thử</span>
              <div className="tour-nav-actions">
                {tourStep! > 0 && (
                  <button type="button" onClick={() => goToTourStep(Math.max(0, (tourStep ?? 0) - 1))}>Quay lại</button>
                )}
                {tourStep! < BUILDER_TOUR_STEPS.length - 1 ? (
                  <button type="button" className="primary" onClick={() => goToTourStep(Math.min(BUILDER_TOUR_STEPS.length - 1, (tourStep ?? 0) + 1))}>
                    Tiếp theo
                  </button>
                ) : (
                  <button type="button" className="primary" onClick={() => goToTourStep(null)}>Đã hiểu</button>
                )}
              </div>
            </div>
          </div>
        </SpotlightOverlay>
      )}
    </div>
  );
}
