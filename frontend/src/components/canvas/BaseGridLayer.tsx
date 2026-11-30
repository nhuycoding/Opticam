import { floorOutline } from '../../core/footprint';
import { traceOutline } from './planDrawing';
import { useEffect, useState } from 'react';
import { Circle, Group, Image as KImage, Layer, Shape } from 'react-konva';
import type { Layout } from '../../types';
import type { Pt } from '../../core/geometry';
import { PAD } from './shared';

const ZONE_FILL: Record<string, string> = {
  restroom: 'rgba(176, 202, 212, 0.24)',
  cashier: 'rgba(218, 198, 162, 0.16)',
  storage: 'rgba(176, 184, 168, 0.22)',
  backroom: 'rgba(176, 184, 168, 0.22)',
  office: 'rgba(196, 200, 178, 0.18)',
};

function useImg(src?: string) {
  const [img, set] = useState<HTMLImageElement>();
  useEffect(() => {
    set(undefined);
    if (!src) return;
    const image = new Image();
    image.onload = () => set(image);
    image.src = src;
    return () => { image.onload = null; image.onerror = null; };
  }, [src]);
  return img;
}

/** LAYER 1 — nền tĩnh (listening=false): ảnh nền theo mét, lưới 0.5 m, tường bao, điểm neo. */
export function BaseGridLayer({ layout: L, showGrid, showAnchors, anchors, hasUnderlay }: { layout: Layout; showGrid: boolean; showAnchors: boolean; anchors: Pt[]; hasUnderlay?: boolean }) {
  const ppm = L.pixelsPerMeter, px = (m: number) => m * ppm, W = px(L.widthM), H = px(L.heightM);
  const outline = floorOutline(L);
  const bg = useImg(L.background?.dataUrl), g = px(L.gridM);
  return (
    <Layer x={PAD} y={PAD} listening={false}>
      <Shape sceneFunc={(ctx, shape) => { traceOutline(ctx, outline, ppm); ctx.fillStrokeShape(shape); }} fill={hasUnderlay ? 'rgba(243,243,233,0.18)' : '#f3f3e9'} />
      <Group clipFunc={ctx => traceOutline(ctx, outline, ppm)}>
      <Shape sceneFunc={(ctx) => {
        const tile = ppm;
        ctx.setAttr('fillStyle', 'rgba(152,156,125,.025)');
        for (let row = 0, y = 0; y < H; row++, y += tile) {
          for (let col = 0, x = 0; x < W; col++, x += tile) {
            if ((row + col) % 2 === 0) ctx.fillRect(x, y, tile, tile);
          }
        }
      }} />
      {(L.rooms ?? []).map((room) => {
        const zoneFill = ZONE_FILL[room.kind ?? ''];
        if (!zoneFill || room.polygon.length < 3) return null;
        return (
          <Shape
            key={room.id}
            sceneFunc={(ctx, shape) => { traceOutline(ctx, room.polygon, ppm); ctx.fillStrokeShape(shape); }}
            fill={zoneFill}
            stroke="rgba(116, 128, 104, 0.22)"
            strokeWidth={0.8}
          />
        );
      })}
      {bg && L.background?.visible && <Group clipX={0} clipY={0} clipWidth={W} clipHeight={H}><KImage image={bg} width={px(L.background.widthM)} height={(px(L.background.widthM) * bg.height) / bg.width} opacity={L.background.opacity} /></Group>}
      {showGrid && <Shape sceneFunc={(ctx) => {
        ctx.beginPath();
        for (let i = 0; i <= Math.floor(L.widthM / L.gridM); i++) { ctx.moveTo(i * g, 0); ctx.lineTo(i * g, H); }
        for (let j = 0; j <= Math.floor(L.heightM / L.gridM); j++) { ctx.moveTo(0, j * g); ctx.lineTo(W, j * g); }
        ctx.setAttr('strokeStyle', 'rgba(104,115,89,.13)'); ctx.setAttr('lineWidth', 0.5); ctx.stroke();
      }} />}
      {showGrid && L.obstacles.length > 0 && <Shape sceneFunc={(ctx) => {
        const sub = L.gridM / 2;
        if (sub * ppm < 6) return;
        ctx.beginPath();
        for (const o of L.obstacles) {
          if (o.type === 'entrance') continue;
          const x0 = Math.max(0, Math.floor((o.x - sub) / sub) * sub);
          const x1 = Math.min(L.widthM, Math.ceil((o.x + o.w + sub) / sub) * sub);
          const y0 = Math.max(0, Math.floor((o.y - sub) / sub) * sub);
          const y1 = Math.min(L.heightM, Math.ceil((o.y + o.h + sub) / sub) * sub);
          for (let x = x0; x <= x1 + 1e-6; x += sub) { ctx.moveTo(px(x), px(y0)); ctx.lineTo(px(x), px(y1)); }
          for (let y = y0; y <= y1 + 1e-6; y += sub) { ctx.moveTo(px(x0), px(y)); ctx.lineTo(px(x1), px(y)); }
        }
        ctx.setAttr('strokeStyle', 'rgba(118,93,66,.12)'); ctx.setAttr('lineWidth', 0.45); ctx.stroke();
      }} />}
      {showGrid && <Shape sceneFunc={(ctx) => {
        ctx.beginPath();
        for (let x = 1; x < L.widthM; x++) { ctx.moveTo(px(x), 0); ctx.lineTo(px(x), H); }
        for (let y = 1; y < L.heightM; y++) { ctx.moveTo(0, px(y)); ctx.lineTo(W, px(y)); }
        ctx.setAttr('strokeStyle', 'rgba(104,115,89,.18)'); ctx.setAttr('lineWidth', 0.9); ctx.stroke();
      }} />}
      </Group>
      <Shape sceneFunc={(ctx, shape) => { traceOutline(ctx, outline, ppm); ctx.strokeShape(shape); }} stroke="#c3c6b7" strokeWidth={9} lineJoin="miter" />
      <Shape sceneFunc={(ctx, shape) => { traceOutline(ctx, outline, ppm); ctx.strokeShape(shape); }} stroke="#647156" strokeWidth={1.4} />
      <Shape sceneFunc={ctx => {
        ctx.beginPath();
        outline.forEach((a, i) => {
          const b = outline[(i + 1) % outline.length];
          const length = Math.hypot(b[0] - a[0], b[1] - a[1]) * ppm;
          const ux = (b[0] - a[0]) * ppm / length, uy = (b[1] - a[1]) * ppm / length;
          for (let t = 0; t < length; t += 8) {
            const x = a[0] * ppm + ux * t, y = a[1] * ppm + uy * t;
            ctx.moveTo(x - uy * 3 - ux * 2, y + ux * 3 - uy * 2);
            ctx.lineTo(x + uy * 3 + ux * 2, y - ux * 3 + uy * 2);
          }
        });
        ctx.setAttr('strokeStyle', '#8f9780'); ctx.setAttr('lineWidth', .5); ctx.stroke();
      }} />
      {showAnchors && anchors.map(([x, y]) => <Circle key={`${x}_${y}`} x={px(x)} y={px(y)} radius={3} fill="#fff" stroke="#765d42" strokeWidth={1} />)}
    </Layer>
  );
}
