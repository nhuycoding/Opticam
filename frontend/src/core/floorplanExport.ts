import type { Camera, Layout, Obstacle, RoomZone, WallWindow } from '../types';
import { cameraMount, cameraNumber } from './camera';
import { floorArea, floorOutline } from './footprint';
import { rad, type Pt } from './geometry';

export interface FloorplanExportOptions {
  /** Output device pixel ratio (2 = crisp retina / print quality). */
  pixelRatio?: number;
  /** Show subtle dashed FOV indicator cones on each camera (default true). */
  showFovCones?: boolean;
  /** Show camera model tag next to each camera badge on the floor plan (default true). */
  showModelTagsOnPlan?: boolean;
}

const FONT_SANS = '"Be Vietnam Pro", "Inter", system-ui, -apple-system, "Segoe UI", sans-serif';
const FONT_MONO = '"JetBrains Mono", "Consolas", monospace';

export function resolveCameraModelLabel(cam: Camera): string {
  const explicit = cam.model?.trim();
  if (explicit) return explicit;
  const mp =
    cam.res >= 3840 ? '8MP' :
    cam.res >= 2800 ? '5MP' :
    cam.res >= 2400 ? '4MP' :
    cam.res >= 1900 ? '2MP' : `${cam.res}px`;
  return cameraMount(cam) === 'ceiling' ? `Dome IP ${mp} (Trần)` : `Dome IP ${mp}`;
}

export function sanitizeExportFilename(name: string): string {
  const ascii = (name || 'opticam')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/đ/gi, 'd')
    .replace(/[^a-zA-Z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .toLowerCase();
  return `${ascii || 'opticam'}_floorplan_bw.png`;
}

function wrapTextLines(
  ctx: CanvasRenderingContext2D,
  text: string,
  maxWidth: number,
  maxLines: number,
): string[] {
  const clean = text.trim();
  if (!clean) return [];
  const words = clean.split(/\s+/);
  const lines: string[] = [];
  let cur = '';
  for (const w of words) {
    const test = cur ? `${cur} ${w}` : w;
    if (ctx.measureText(test).width <= maxWidth || !cur) {
      cur = test;
    } else {
      lines.push(cur);
      cur = w;
      if (lines.length === maxLines - 1) break;
    }
  }
  if (cur && lines.length < maxLines) {
    // Append remaining words if we exited early
    const usedWordCount = lines.join(' ').split(/\s+/).filter(Boolean).length;
    const rem = words.slice(usedWordCount).join(' ');
    let last = rem || cur;
    if (ctx.measureText(last).width > maxWidth) {
      while (last.length > 3 && ctx.measureText(`${last}…`).width > maxWidth) {
        last = last.slice(0, -1);
      }
      last = `${last.trimEnd()}…`;
    }
    lines.push(last);
  }
  return lines;
}

function drawPolygonPath(ctx: CanvasRenderingContext2D, pts: Pt[], ox: number, oy: number, ppm: number) {
  if (pts.length < 3) return;
  ctx.beginPath();
  ctx.moveTo(ox + pts[0][0] * ppm, oy + pts[0][1] * ppm);
  for (let i = 1; i < pts.length; i++) {
    ctx.lineTo(ox + pts[i][0] * ppm, oy + pts[i][1] * ppm);
  }
  ctx.closePath();
}

function polygonCentroid(pts: Pt[]): Pt {
  if (!pts.length) return [0, 0];
  let area = 0;
  let cx = 0;
  let cy = 0;
  for (let i = 0; i < pts.length; i++) {
    const [x0, y0] = pts[i];
    const [x1, y1] = pts[(i + 1) % pts.length];
    const cross = x0 * y1 - x1 * y0;
    area += cross;
    cx += (x0 + x1) * cross;
    cy += (y0 + y1) * cross;
  }
  if (Math.abs(area) < 1e-6) {
    return [
      pts.reduce((s, p) => s + p[0], 0) / pts.length,
      pts.reduce((s, p) => s + p[1], 0) / pts.length,
    ];
  }
  return [cx / (3 * area), cy / (3 * area)];
}

function drawHatchLines(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  spacing = 6,
  stroke = '#2b2b2b',
) {
  ctx.save();
  ctx.beginPath();
  ctx.rect(x, y, w, h);
  ctx.clip();
  ctx.strokeStyle = stroke;
  ctx.lineWidth = 0.8;
  ctx.beginPath();
  for (let d = -h; d < w + h; d += spacing) {
    ctx.moveTo(x + d, y);
    ctx.lineTo(x + d - h, y + h);
  }
  ctx.stroke();
  ctx.restore();
}

function drawArchitecturalObstacle(
  ctx: CanvasRenderingContext2D,
  obs: Obstacle,
  ox: number,
  oy: number,
  ppm: number,
) {
  const cx = ox + (obs.x + obs.w / 2) * ppm;
  const cy = oy + (obs.y + obs.h / 2) * ppm;
  const wPx = Math.max(2, obs.w * ppm);
  const hPx = Math.max(2, obs.h * ppm);

  ctx.save();
  ctx.translate(cx, cy);
  if (obs.angle) ctx.rotate(rad(obs.angle));

  // 1. Entrance / Door: architectural jambs + leaf + quarter-circle swing arc
  if (obs.type === 'entrance') {
    const halfW = wPx / 2;
    const halfH = Math.max(3, hPx / 2);
    // Clear underlying wall stroke
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(-halfW - 1, -halfH - 2, wPx + 2, halfH * 2 + 4);

    // Door jamb ticks
    ctx.strokeStyle = '#111111';
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.moveTo(-halfW, -halfH);
    ctx.lineTo(-halfW, halfH);
    ctx.moveTo(halfW, -halfH);
    ctx.lineTo(halfW, halfH);
    ctx.stroke();

    // Swing arcs (double door when >= 1.5 m wide, single door otherwise)
    const isDouble = obs.w >= 1.5;
    const swingR = isDouble ? Math.min(halfW, 1.05 * ppm) : Math.min(wPx, 1.05 * ppm);
    ctx.lineWidth = 1.1;
    ctx.strokeStyle = '#222222';
    if (isDouble) {
      // Left leaf + arc
      ctx.beginPath();
      ctx.moveTo(-halfW, 0);
      ctx.lineTo(-halfW, swingR);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(-halfW, 0, swingR, Math.PI / 2, 0, true);
      ctx.stroke();
      // Right leaf + arc
      ctx.beginPath();
      ctx.moveTo(halfW, 0);
      ctx.lineTo(halfW, swingR);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(halfW, 0, swingR, Math.PI / 2, Math.PI, false);
      ctx.stroke();
    } else {
      ctx.beginPath();
      ctx.moveTo(-halfW, 0);
      ctx.lineTo(-halfW, swingR);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(-halfW, 0, swingR, Math.PI / 2, 0, true);
      ctx.stroke();
    }
    ctx.restore();
    return;
  }

  // 2. Partition wall: thick black border with 45° architectural hatch
  if (obs.fixture === 'partition') {
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(-wPx / 2, -hPx / 2, wPx, hPx);
    drawHatchLines(ctx, -wPx / 2, -hPx / 2, wPx, hPx, 5, '#333333');
    ctx.strokeStyle = '#111111';
    ctx.lineWidth = 1.6;
    ctx.strokeRect(-wPx / 2, -hPx / 2, wPx, hPx);
    ctx.restore();
    return;
  }

  // 3. Structural column: solid dark hatch
  if (obs.fixture === 'column') {
    ctx.fillStyle = '#e5e5e5';
    ctx.fillRect(-wPx / 2, -hPx / 2, wPx, hPx);
    drawHatchLines(ctx, -wPx / 2, -hPx / 2, wPx, hPx, 4, '#111111');
    ctx.strokeStyle = '#111111';
    ctx.lineWidth = 1.8;
    ctx.strokeRect(-wPx / 2, -hPx / 2, wPx, hPx);
    ctx.restore();
    return;
  }

  // 4. Custom polygon obstacle (L-shape / angled counter)
  if (obs.polygon && obs.polygon.length >= 3) {
    ctx.beginPath();
    obs.polygon.forEach(([px, py], idx) => {
      const lx = (px - obs.w / 2) * ppm;
      const ly = (py - obs.h / 2) * ppm;
      if (idx === 0) ctx.moveTo(lx, ly);
      else ctx.lineTo(lx, ly);
    });
    ctx.closePath();
    ctx.fillStyle = '#ffffff';
    ctx.fill();
    ctx.strokeStyle = '#1a1a1a';
    ctx.lineWidth = 1.5;
    ctx.stroke();
  } else if (obs.fixture === 'chair' || (obs.fixture === 'seating' && Math.max(obs.w, obs.h) <= 0.7)) {
    // Small stool / chair symbol (like CAD dining stools)
    const r = Math.min(wPx, hPx) * 0.42;
    ctx.fillStyle = '#ffffff';
    ctx.strokeStyle = '#1a1a1a';
    ctx.lineWidth = 1.25;
    ctx.beginPath();
    ctx.arc(0, 0, r, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(0, 0, r * 0.72, -Math.PI * 0.82, -Math.PI * 0.18);
    ctx.stroke();
    ctx.restore();
    return;
  } else {
    // Standard crisp double-bordered architectural fixture (shelf, cooler, freezer, counter, island)
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(-wPx / 2, -hPx / 2, wPx, hPx);
    ctx.strokeStyle = '#1a1a1a';
    ctx.lineWidth = 1.45;
    ctx.strokeRect(-wPx / 2, -hPx / 2, wPx, hPx);

    const inset = Math.min(3.5, wPx * 0.12, hPx * 0.12);
    if (wPx > 14 && hPx > 14) {
      ctx.strokeStyle = '#555555';
      ctx.lineWidth = 0.75;
      ctx.strokeRect(-wPx / 2 + inset, -hPx / 2 + inset, wPx - inset * 2, hPx - inset * 2);
    }

    // Extra subtle CAD line details by fixture type
    if (obs.type === 'pos') {
      // Register monitor + keyboard rectangle on right side
      const mw = Math.min(18, wPx * 0.18);
      const mh = Math.min(12, hPx * 0.34);
      if (mw >= 7 && mh >= 6) {
        ctx.strokeStyle = '#222222';
        ctx.lineWidth = 1;
        ctx.strokeRect(wPx * 0.16, -mh / 2, mw, mh);
        ctx.strokeRect(-wPx * 0.32, -mh * 0.35, mw * 0.7, mh * 0.7);
      }
    } else if (obs.fixture === 'stairs') {
      const steps = Math.max(4, Math.min(12, Math.floor(Math.max(wPx, hPx) / 10)));
      ctx.strokeStyle = '#444444';
      ctx.lineWidth = 0.8;
      ctx.beginPath();
      if (wPx >= hPx) {
        for (let i = 1; i < steps; i++) {
          const sx = -wPx / 2 + (wPx * i) / steps;
          ctx.moveTo(sx, -hPx / 2);
          ctx.lineTo(sx, hPx / 2);
        }
      } else {
        for (let i = 1; i < steps; i++) {
          const sy = -hPx / 2 + (hPx * i) / steps;
          ctx.moveTo(-wPx / 2, sy);
          ctx.lineTo(wPx / 2, sy);
        }
      }
      ctx.stroke();
    }
  }

  // 5. Crisp auto-wrapped architectural label inside the fixture
  const label = (obs.label || '').trim();
  if (label && Math.max(wPx, hPx) >= 24 && Math.min(wPx, hPx) >= 14) {
    const rotateVertical = hPx > wPx * 1.45;
    if (rotateVertical) ctx.rotate(-Math.PI / 2);
    const boxW = (rotateVertical ? hPx : wPx) - 10;
    const boxH = (rotateVertical ? wPx : hPx) - 8;

    const fontSize = Math.max(7.5, Math.min(11, Math.min(boxH * 0.36, boxW * 0.14)));
    ctx.font = `500 ${fontSize}px ${FONT_SANS}`;
    const maxLines = Math.max(1, Math.min(3, Math.floor(boxH / (fontSize * 1.18))));
    const lines = wrapTextLines(ctx, label, Math.max(18, boxW), maxLines);

    ctx.fillStyle = '#141414';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    const lineH = fontSize * 1.18;
    const startY = -((lines.length - 1) * lineH) / 2;
    lines.forEach((line, idx) => {
      ctx.fillText(line, 0, startY + idx * lineH);
    });
  }

  ctx.restore();
}

function drawArchitecturalWindow(
  ctx: CanvasRenderingContext2D,
  win: WallWindow,
  ox: number,
  oy: number,
  ppm: number,
) {
  const x1 = ox + win.x1 * ppm;
  const y1 = oy + win.y1 * ppm;
  const x2 = ox + win.x2 * ppm;
  const y2 = oy + win.y2 * ppm;
  const len = Math.hypot(x2 - x1, y2 - y1);
  if (len < 6) return;
  const nx = -(y2 - y1) / len;
  const ny = (x2 - x1) / len;

  ctx.save();
  // Clear wall stroke with white band
  ctx.strokeStyle = '#ffffff';
  ctx.lineWidth = 6.5;
  ctx.lineCap = 'butt';
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x2, y2);
  ctx.stroke();

  // Three parallel thin architectural glazing lines
  ctx.strokeStyle = '#111111';
  for (const offset of [-2.4, 0, 2.4]) {
    ctx.lineWidth = offset === 0 ? 0.9 : 1.25;
    ctx.beginPath();
    ctx.moveTo(x1 + nx * offset, y1 + ny * offset);
    ctx.lineTo(x2 + nx * offset, y2 + ny * offset);
    ctx.stroke();
  }
  ctx.restore();
}

function drawArchitecturalCamera(
  ctx: CanvasRenderingContext2D,
  cam: Camera,
  index: number,
  ox: number,
  oy: number,
  ppm: number,
  showFovCones: boolean,
  showModelTagsOnPlan: boolean,
) {
  const x = ox + cam.x * ppm;
  const y = oy + cam.y * ppm;
  const isCeiling = cameraMount(cam) === 'ceiling';
  const panRad = rad(cam.pan);
  const halfFovRad = rad((cam.fov || 90) * 0.5);
  const badgeR = 13.5;

  ctx.save();

  // 1. Subtle architectural dashed directional FOV cone (both wall & ceiling cameras are directional)
  if (showFovCones) {
    const coneLen = Math.min(2.6 * ppm, Math.max(1.4 * ppm, (cam.range || 6) * 0.35 * ppm));
    ctx.save();
    ctx.fillStyle = 'rgba(0, 0, 0, 0.045)';
    ctx.strokeStyle = 'rgba(0, 0, 0, 0.32)';
    ctx.lineWidth = 0.95;
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.arc(x, y, coneLen, panRad - halfFovRad, panRad + halfFovRad);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
    ctx.restore();
  }

  // 2. Directional CCTV lens/housing glyph pointing along pan (same directional glyph for wall & ceiling)
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(panRad);
  ctx.fillStyle = '#111111';
  ctx.strokeStyle = '#ffffff';
  ctx.lineWidth = 1.2;
  ctx.beginPath();
  ctx.moveTo(badgeR - 2, -5.5);
  ctx.lineTo(badgeR + 9, -8.5);
  ctx.lineTo(badgeR + 9, 8.5);
  ctx.lineTo(badgeR - 2, 5.5);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();
  ctx.restore();

  if (isCeiling) {
    // Subtle outer ring to distinguish ceiling mount while keeping the directional housing
    ctx.strokeStyle = '#111111';
    ctx.lineWidth = 1.05;
    ctx.beginPath();
    ctx.arc(x, y, badgeR + 3, 0, Math.PI * 2);
    ctx.stroke();
  }

  // 3. Crisp high-contrast numbered circle badge
  ctx.fillStyle = '#ffffff';
  ctx.strokeStyle = '#111111';
  ctx.lineWidth = 2.2;
  ctx.beginPath();
  ctx.arc(x, y, badgeR, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();

  ctx.fillStyle = '#111111';
  ctx.font = `700 11.5px ${FONT_SANS}`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(cameraNumber(index), x, y + 0.5);

  // 4. Compact camera model / mount tag pill right underneath the badge
  if (showModelTagsOnPlan) {
    const modelShort = resolveCameraModelLabel(cam);
    const tagText = isCeiling ? `TRẦN · ${modelShort}` : modelShort;
    const clipped = tagText.length > 22 ? `${tagText.slice(0, 21)}…` : tagText;
    ctx.font = `600 8px ${FONT_SANS}`;
    const tw = ctx.measureText(clipped).width + 8;
    const th = 13;
    const ty = y + badgeR + (isCeiling ? 6 : 4);
    ctx.fillStyle = 'rgba(255, 255, 255, 0.94)';
    ctx.strokeStyle = '#222222';
    ctx.lineWidth = 0.85;
    ctx.fillRect(x - tw / 2, ty, tw, th);
    ctx.strokeRect(x - tw / 2, ty, tw, th);
    ctx.fillStyle = '#111111';
    ctx.fillText(clipped, x, ty + th / 2 + 0.4);
  }

  ctx.restore();
}

function drawRulersAndDimensions(
  ctx: CanvasRenderingContext2D,
  layout: Layout,
  ox: number,
  oy: number,
  ppm: number,
) {
  const wPx = layout.widthM * ppm;
  const hPx = layout.heightM * ppm;
  const maxX = Math.ceil(layout.widthM);
  const maxY = Math.ceil(layout.heightM);
  const stepX = maxX > 36 ? 5 : maxX > 20 ? 2 : 1;
  const stepY = maxY > 36 ? 5 : maxY > 20 ? 2 : 1;

  ctx.save();
  ctx.strokeStyle = '#444444';
  ctx.fillStyle = '#222222';
  ctx.lineWidth = 1;
  ctx.font = `500 10.5px ${FONT_SANS}`;

  // Top meter ruler (0, 1, 2, ..., W m)
  const topY = oy - 24;
  ctx.beginPath();
  ctx.moveTo(ox, topY);
  ctx.lineTo(ox + wPx, topY);
  ctx.stroke();

  ctx.textAlign = 'center';
  ctx.textBaseline = 'bottom';
  for (let m = 0; m <= maxX; m += stepX) {
    const rx = ox + Math.min(m, layout.widthM) * ppm;
    ctx.beginPath();
    ctx.moveTo(rx, topY - 4);
    ctx.lineTo(rx, topY + 4);
    ctx.stroke();
    ctx.fillText(m >= maxX ? `${m} m` : String(m), rx, topY - 7);
  }

  // Left meter ruler (0, 1, 2, ..., H)
  const leftX = ox - 24;
  ctx.beginPath();
  ctx.moveTo(leftX, oy);
  ctx.lineTo(leftX, oy + hPx);
  ctx.stroke();

  ctx.textAlign = 'right';
  ctx.textBaseline = 'middle';
  for (let m = 0; m <= maxY; m += stepY) {
    const ry = oy + Math.min(m, layout.heightM) * ppm;
    ctx.beginPath();
    ctx.moveTo(leftX - 4, ry);
    ctx.lineTo(leftX + 4, ry);
    ctx.stroke();
    ctx.fillText(String(m), leftX - 7, ry);
  }

  // Right overall vertical dimension line (e.g. "11.00 m")
  const dimRightX = ox + wPx + 30;
  ctx.strokeStyle = '#333333';
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(dimRightX - 6, oy);
  ctx.lineTo(dimRightX + 6, oy);
  ctx.moveTo(dimRightX - 6, oy + hPx);
  ctx.lineTo(dimRightX + 6, oy + hPx);
  ctx.moveTo(dimRightX, oy);
  ctx.lineTo(dimRightX, oy + hPx);
  ctx.stroke();

  ctx.save();
  ctx.translate(dimRightX + 14, oy + hPx / 2);
  ctx.rotate(Math.PI / 2);
  ctx.font = `700 12px ${FONT_SANS}`;
  ctx.fillStyle = '#111111';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(`${layout.heightM.toFixed(2)} m`, 0, 0);
  ctx.restore();

  // Bottom overall horizontal dimension line (e.g. "16.00 m")
  const dimBotY = oy + hPx + 28;
  ctx.strokeStyle = '#333333';
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(ox, dimBotY - 6);
  ctx.lineTo(ox, dimBotY + 6);
  ctx.moveTo(ox + wPx, dimBotY - 6);
  ctx.lineTo(ox + wPx, dimBotY + 6);
  ctx.moveTo(ox, dimBotY);
  ctx.lineTo(ox + wPx, dimBotY);
  // 45° architectural tick marks
  ctx.moveTo(ox - 4, dimBotY + 4);
  ctx.lineTo(ox + 4, dimBotY - 4);
  ctx.moveTo(ox + wPx - 4, dimBotY + 4);
  ctx.lineTo(ox + wPx + 4, dimBotY - 4);
  ctx.stroke();

  const botLabel = `${layout.widthM.toFixed(2)} m`;
  ctx.font = `700 12px ${FONT_SANS}`;
  const blw = ctx.measureText(botLabel).width + 14;
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(ox + wPx / 2 - blw / 2, dimBotY - 9, blw, 18);
  ctx.fillStyle = '#111111';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(botLabel, ox + wPx / 2, dimBotY);

  ctx.restore();
}

function drawCameraScheduleSidebar(
  ctx: CanvasRenderingContext2D,
  layout: Layout,
  sidebarX: number,
  sidebarW: number,
  totalH: number,
) {
  ctx.save();
  // Clean white architectural panel separated by crisp black vertical border
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(sidebarX, 0, sidebarW, totalH);
  ctx.strokeStyle = '#1a1a1a';
  ctx.lineWidth = 1.4;
  ctx.beginPath();
  ctx.moveTo(sidebarX, 0);
  ctx.lineTo(sidebarX, totalH);
  ctx.stroke();

  const padX = sidebarX + 20;
  const innerW = sidebarW - 40;
  let y = 26;

  // Title Block Header
  ctx.fillStyle = '#111111';
  ctx.font = `700 10px ${FONT_MONO}`;
  ctx.textAlign = 'left';
  ctx.textBaseline = 'top';
  ctx.fillText('OPTICAM · ARCHITECTURAL FLOOR PLAN', padX, y);
  y += 18;

  ctx.font = `700 15px ${FONT_SANS}`;
  const titleLines = wrapTextLines(ctx, layout.name || 'Mặt bằng cửa hàng', innerW, 2);
  titleLines.forEach((line) => {
    ctx.fillText(line, padX, y);
    y += 19;
  });

  y += 4;
  ctx.font = `500 11px ${FONT_SANS}`;
  ctx.fillStyle = '#444444';
  const area = floorArea(layout);
  ctx.fillText(
    `${layout.widthM.toFixed(1)} × ${layout.heightM.toFixed(1)} m · ${area} m² · ${layout.cameras.length} Camera`,
    padX,
    y,
  );
  y += 22;

  // Divider
  ctx.strokeStyle = '#111111';
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(padX, y);
  ctx.lineTo(padX + innerW, y);
  ctx.stroke();
  y += 14;

  // Section header: CAMERA SCHEDULE & MODELS
  ctx.fillStyle = '#111111';
  ctx.font = `700 11.5px ${FONT_SANS}`;
  ctx.fillText(`DANH SÁCH CAMERA & MODEL (${layout.cameras.length})`, padX, y);
  y += 22;

  if (!layout.cameras.length) {
    ctx.fillStyle = '#666666';
    ctx.font = `400 11px ${FONT_SANS}`;
    ctx.fillText('Chưa có camera nào trên mặt bằng.', padX, y);
  } else {
    layout.cameras.forEach((cam, idx) => {
      const mount = cameraMount(cam);
      const modelLabel = resolveCameraModelLabel(cam);

      // Numbered black pill
      ctx.fillStyle = '#111111';
      ctx.fillRect(padX, y, 22, 18);
      ctx.fillStyle = '#ffffff';
      ctx.font = `700 10.5px ${FONT_SANS}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(cameraNumber(idx), padX + 11, y + 9.5);

      // Camera ID + Pan + Position
      ctx.textAlign = 'left';
      ctx.textBaseline = 'top';
      ctx.fillStyle = '#111111';
      ctx.font = `700 11.5px ${FONT_SANS}`;
      ctx.fillText(`${cam.id}  ·  ${cam.pan}°`, padX + 29, y + 1);

      ctx.fillStyle = '#555555';
      ctx.font = `500 9.5px ${FONT_MONO}`;
      ctx.textAlign = 'right';
      ctx.fillText(`(${cam.x.toFixed(1)}, ${cam.y.toFixed(1)}m)`, padX + innerW, y + 3);

      // Camera Model (prominent!)
      y += 21;
      ctx.textAlign = 'left';
      ctx.fillStyle = '#111111';
      ctx.font = `600 11px ${FONT_SANS}`;
      const modelLines = wrapTextLines(ctx, `Model: ${modelLabel}`, innerW, 1);
      ctx.fillText(modelLines[0] ?? `Model: ${modelLabel}`, padX, y);

      // Mount / Optics / Height
      y += 15;
      ctx.fillStyle = '#444444';
      ctx.font = `400 10px ${FONT_SANS}`;
      ctx.fillText(
        `${mount === 'ceiling' ? 'Gắn trần' : 'Gắn tường'} · FOV ${cam.fov}° · H ${cam.height} m · ${cam.res}px`,
        padX,
        y,
      );

      // Target note if available
      if (cam.target) {
        y += 14;
        ctx.fillStyle = '#666666';
        ctx.font = `400 9.5px ${FONT_SANS}`;
        const tLines = wrapTextLines(ctx, cam.target, innerW, 1);
        ctx.fillText(tLines[0] ?? cam.target, padX, y);
      }

      y += 18;
      // Subtle row divider
      ctx.strokeStyle = '#e0e0e0';
      ctx.lineWidth = 0.8;
      ctx.beginPath();
      ctx.moveTo(padX, y);
      ctx.lineTo(padX + innerW, y);
      ctx.stroke();
      y += 10;
    });
  }

  // Architectural Legend at bottom of sidebar
  const legendY = Math.max(y + 12, totalH - 86);
  ctx.strokeStyle = '#111111';
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(padX, legendY);
  ctx.lineTo(padX + innerW, legendY);
  ctx.stroke();

  ctx.fillStyle = '#111111';
  ctx.font = `700 10px ${FONT_SANS}`;
  ctx.textAlign = 'left';
  ctx.textBaseline = 'top';
  ctx.fillText('KÝ HIỆU BẢN VẼ (LEGEND)', padX, legendY + 8);

  const row1Y = legendY + 30;
  // Wall camera mini icon
  ctx.fillStyle = '#ffffff';
  ctx.strokeStyle = '#111111';
  ctx.lineWidth = 1.6;
  ctx.beginPath();
  ctx.arc(padX + 9, row1Y, 7, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = '#111111';
  ctx.beginPath();
  ctx.moveTo(padX + 15, row1Y - 3);
  ctx.lineTo(padX + 21, row1Y - 5);
  ctx.lineTo(padX + 21, row1Y + 5);
  ctx.lineTo(padX + 15, row1Y + 3);
  ctx.closePath();
  ctx.fill();
  ctx.font = `500 9.5px ${FONT_SANS}`;
  ctx.textBaseline = 'middle';
  ctx.fillText('Camera tường', padX + 27, row1Y);

  // Ceiling camera mini icon (directional housing + double mount ring)
  const col2X = padX + innerW * 0.52;
  ctx.fillStyle = '#111111';
  ctx.beginPath();
  ctx.moveTo(col2X + 15, row1Y - 3);
  ctx.lineTo(col2X + 21, row1Y - 5);
  ctx.lineTo(col2X + 21, row1Y + 5);
  ctx.lineTo(col2X + 15, row1Y + 3);
  ctx.closePath();
  ctx.fill();
  ctx.fillStyle = '#ffffff';
  ctx.strokeStyle = '#111111';
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.arc(col2X + 9, row1Y, 6, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();
  ctx.lineWidth = 0.9;
  ctx.beginPath();
  ctx.arc(col2X + 9, row1Y, 9, 0, Math.PI * 2);
  ctx.stroke();
  ctx.fillStyle = '#111111';
  ctx.fillText('Camera trần', col2X + 25, row1Y);

  const row2Y = legendY + 54;
  // Partition hatch icon
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(padX + 2, row2Y - 5, 18, 10);
  drawHatchLines(ctx, padX + 2, row2Y - 5, 18, 10, 4, '#222222');
  ctx.strokeStyle = '#111111';
  ctx.lineWidth = 1.2;
  ctx.strokeRect(padX + 2, row2Y - 5, 18, 10);
  ctx.fillStyle = '#111111';
  ctx.fillText('Tường ngăn', padX + 27, row2Y);

  // Window parallel lines icon
  ctx.strokeStyle = '#111111';
  for (const off of [-2.5, 0, 2.5]) {
    ctx.lineWidth = off === 0 ? 0.8 : 1.1;
    ctx.beginPath();
    ctx.moveTo(col2X + 1, row2Y + off);
    ctx.lineTo(col2X + 19, row2Y + off);
    ctx.stroke();
  }
  ctx.fillStyle = '#111111';
  ctx.fillText('Cửa kính', col2X + 23, row2Y);

  ctx.restore();
}

function drawRoomLabels(
  ctx: CanvasRenderingContext2D,
  rooms: RoomZone[] | undefined,
  ox: number,
  oy: number,
  ppm: number,
) {
  if (!rooms?.length) return;
  ctx.save();
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  rooms.forEach((rm) => {
    if (!rm.polygon || rm.polygon.length < 3) return;
    const [cx, cy] = polygonCentroid(rm.polygon);
    const px = ox + cx * ppm;
    const py = oy + cy * ppm;
    const label = rm.name.trim();
    if (!label) return;

    ctx.font = `700 12px ${FONT_SANS}`;
    const lines = wrapTextLines(ctx, label, 160, 2);
    const lineH = 14.5;
    const maxW = Math.max(...lines.map((l) => ctx.measureText(l).width));
    const totalH = lines.length * lineH;

    // Subtle white halo behind room title so grid lines don't cut through text
    ctx.fillStyle = 'rgba(255, 255, 255, 0.82)';
    ctx.fillRect(px - maxW / 2 - 5, py - totalH / 2 - 2, maxW + 10, totalH + 4);

    ctx.fillStyle = '#111111';
    const startY = py - ((lines.length - 1) * lineH) / 2;
    lines.forEach((line, i) => {
      ctx.fillText(line, px, startY + i * lineH);
    });
  });
  ctx.restore();
}

/**
 * Render the current layout as a crisp Black & White architectural CAD floor plan
 * with camera positions and camera models, returning a downloadable PNG Blob.
 */
export async function exportBlackWhiteFloorplanPng(
  layout: Layout,
  options: FloorplanExportOptions = {},
): Promise<Blob> {
  const pixelRatio = options.pixelRatio ?? 2;
  const showFovCones = options.showFovCones ?? true;
  const showModelTagsOnPlan = options.showModelTagsOnPlan ?? true;

  // Choose clean pixels-per-meter so drawing area is ~1080–1320px wide at 1x
  const targetSpanPx = 1120;
  const maxDimM = Math.max(layout.widthM, layout.heightM, 4);
  const ppm = Math.max(28, Math.min(84, Math.round(targetSpanPx / maxDimM)));

  const marginLeft = 64;
  const marginTop = 64;
  const marginRight = 72;
  const marginBottom = 64;
  const sidebarW = 316;

  const planW = Math.ceil(layout.widthM * ppm);
  const planH = Math.ceil(layout.heightM * ppm);
  const drawAreaW = marginLeft + planW + marginRight;
  const minSidebarH = 175 + layout.cameras.length * 80 + 96;
  const totalH = Math.max(marginTop + planH + marginBottom, minSidebarH);
  const totalW = drawAreaW + sidebarW;

  // Vertically center the floor plan inside the left drawing sheet if sidebar is taller
  const ox = marginLeft;
  const oy = marginTop + Math.max(0, Math.floor((totalH - (marginTop + planH + marginBottom)) / 2));

  const canvas = document.createElement('canvas');
  canvas.width = Math.ceil(totalW * pixelRatio);
  canvas.height = Math.ceil(totalH * pixelRatio);
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('Trình duyệt không hỗ trợ Canvas 2D để xuất bản vẽ.');

  ctx.scale(pixelRatio, pixelRatio);

  // 1. Pure white architectural sheet
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, totalW, totalH);

  const outline = floorOutline(layout);

  // 2. Faint 1m architectural CAD grid clipped strictly inside the floor polygon
  ctx.save();
  drawPolygonPath(ctx, outline, ox, oy, ppm);
  ctx.clip();
  ctx.strokeStyle = '#e6e6e6';
  ctx.lineWidth = 0.9;
  ctx.beginPath();
  for (let gx = 1; gx < layout.widthM; gx += 1) {
    const x = ox + gx * ppm;
    ctx.moveTo(x, oy);
    ctx.lineTo(x, oy + planH);
  }
  for (let gy = 1; gy < layout.heightM; gy += 1) {
    const y = oy + gy * ppm;
    ctx.moveTo(ox, y);
    ctx.lineTo(ox + planW, y);
  }
  ctx.stroke();
  ctx.restore();

  // 3. Crisp architectural outer perimeter wall (double-line CAD look)
  ctx.save();
  drawPolygonPath(ctx, outline, ox, oy, ppm);
  ctx.strokeStyle = '#111111';
  ctx.lineWidth = 3.2;
  ctx.lineJoin = 'miter';
  ctx.stroke();
  ctx.restore();

  // 4. Storefront windows (drawn over outer walls as 3 parallel glazing lines)
  (layout.windows ?? []).forEach((win) => drawArchitecturalWindow(ctx, win, ox, oy, ppm));

  // 5. Room / Zone labels (drawn beneath fixtures so shelves stay clean)
  drawRoomLabels(ctx, layout.rooms, ox, oy, ppm);

  // 6. Obstacles: partitions & columns first, then fixtures, then doors on top
  const partitions = layout.obstacles.filter((o) => o.fixture === 'partition' || o.fixture === 'column');
  const fixtures = layout.obstacles.filter((o) => o.type !== 'entrance' && o.fixture !== 'partition' && o.fixture !== 'column');
  const doors = layout.obstacles.filter((o) => o.type === 'entrance');

  partitions.forEach((o) => drawArchitecturalObstacle(ctx, o, ox, oy, ppm));
  fixtures.forEach((o) => drawArchitecturalObstacle(ctx, o, ox, oy, ppm));
  doors.forEach((o) => drawArchitecturalObstacle(ctx, o, ox, oy, ppm));

  // 7. Meter rulers & overall architectural dimension lines
  drawRulersAndDimensions(ctx, layout, ox, oy, ppm);

  // 8. Camera positions & models on the floor plan
  layout.cameras.forEach((cam, idx) =>
    drawArchitecturalCamera(ctx, cam, idx, ox, oy, ppm, showFovCones, showModelTagsOnPlan),
  );

  // 9. Right-hand architectural Camera Schedule & Legend
  drawCameraScheduleSidebar(ctx, layout, drawAreaW, sidebarW, totalH);

  return new Promise<Blob>((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) resolve(blob);
      else reject(new Error('Không thể tạo tệp PNG mặt bằng trắng đen.'));
    }, 'image/png');
  });
}
