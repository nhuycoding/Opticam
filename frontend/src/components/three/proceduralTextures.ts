import { CanvasTexture, ClampToEdgeWrapping, RepeatWrapping, SRGBColorSpace } from 'three';

function makeCanvas(width: number, height: number): [HTMLCanvasElement, CanvasRenderingContext2D] | null {
  if (typeof document === 'undefined') return null;
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  return [canvas, ctx];
}

function finishTexture(canvas: HTMLCanvasElement, repeatX = 1, repeatY = 1): CanvasTexture {
  const texture = new CanvasTexture(canvas);
  texture.wrapS = RepeatWrapping;
  texture.wrapT = RepeatWrapping;
  texture.repeat.set(repeatX, repeatY);
  texture.anisotropy = 8;
  texture.colorSpace = SRGBColorSpace;
  texture.needsUpdate = true;
  return texture;
}

/**
 * 256×256 architectural ceramic/terrazzo floor tile texture.
 * Uses only basic 2D canvas primitives so test DOM stubs remain compatible.
 * Mapped 1:1 with meter floor coordinates -> 2×2 tiles (0.5 m × 0.5 m each).
 */
export function createFloorTileTexture(): CanvasTexture | null {
  const created = makeCanvas(256, 256);
  if (!created) return null;
  const [canvas, ctx] = created;

  // Base warm limestone ceramic surface
  ctx.fillStyle = '#f2efe4';
  ctx.fillRect(0, 0, 256, 256);

  // Subtle checkerboard tonal variation across 4 tiles per m²
  const tiles = [
    [0, 0, '#f4f1e7'],
    [128, 0, '#efecdf'],
    [0, 128, '#eeebdd'],
    [128, 128, '#f3f0e5'],
  ] as const;
  for (const [x, y, fill] of tiles) {
    ctx.fillStyle = fill;
    ctx.fillRect(x, y, 128, 128);
  }

  // Subtle perimeter grout AO inside each tile border
  ctx.strokeStyle = 'rgba(155, 148, 132, 0.20)';
  ctx.lineWidth = 4;
  for (const [x, y] of tiles) {
    ctx.beginPath();
    ctx.moveTo(x + 2, y + 2);
    ctx.lineTo(x + 126, y + 2);
    ctx.lineTo(x + 126, y + 126);
    ctx.lineTo(x + 2, y + 126);
    ctx.lineTo(x + 2, y + 2);
    ctx.stroke();
  }

  // Deterministic terrazzo mineral flecks
  for (let i = 0; i < 160; i++) {
    const px = ((i * 73 + 19) % 250) + 2;
    const py = ((i * 137 + 41) % 250) + 2;
    const sz = i % 5 === 0 ? 2.2 : 1.3;
    ctx.fillStyle = i % 3 === 0 ? 'rgba(176, 169, 152, 0.24)' : 'rgba(218, 214, 198, 0.35)';
    ctx.fillRect(px, py, sz, sz);
  }

  // Fine architectural grout lines (top & left edge of each 128 px quadrant)
  ctx.strokeStyle = '#cbc6b5';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(0, 1);
  ctx.lineTo(256, 1);
  ctx.moveTo(1, 0);
  ctx.lineTo(1, 256);
  ctx.moveTo(0, 128);
  ctx.lineTo(256, 128);
  ctx.moveTo(128, 0);
  ctx.lineTo(128, 256);
  ctx.stroke();

  return finishTexture(canvas, 1, 1);
}

/** 256×256 tile roughness map: matte grout lines, satin glazed porcelain tiles. */
export function createFloorRoughnessTexture(): CanvasTexture | null {
  const created = makeCanvas(256, 256);
  if (!created) return null;
  const [canvas, ctx] = created;

  // Satin glazed porcelain surface (~0.28–0.32 roughness for crisp overhead LED reflection)
  ctx.fillStyle = '#4c4c4c';
  ctx.fillRect(0, 0, 256, 256);

  // Subtle tile-to-tile sheen variance
  ctx.fillStyle = '#444444';
  ctx.fillRect(0, 0, 128, 128);
  ctx.fillRect(128, 128, 128, 128);

  // Micro wear speckle
  for (let i = 0; i < 90; i++) {
    const px = ((i * 67 + 11) % 248) + 4;
    const py = ((i * 113 + 29) % 248) + 4;
    ctx.fillStyle = i % 2 === 0 ? '#5c5c5c' : '#3e3e3e';
    ctx.fillRect(px, py, 2, 2);
  }

  // Rough matte grout lines
  ctx.strokeStyle = '#e8e8e8';
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(0, 1);
  ctx.lineTo(256, 1);
  ctx.moveTo(1, 0);
  ctx.lineTo(1, 256);
  ctx.moveTo(0, 128);
  ctx.lineTo(256, 128);
  ctx.moveTo(128, 0);
  ctx.lineTo(128, 256);
  ctx.stroke();

  const texture = new CanvasTexture(canvas);
  texture.wrapS = RepeatWrapping;
  texture.wrapT = RepeatWrapping;
  texture.repeat.set(1, 1);
  texture.anisotropy = 8;
  texture.needsUpdate = true;
  return texture;
}

/** 128×128 warm architectural matte plaster grain for store walls. */
export function createWallPlasterTexture(): CanvasTexture | null {
  const created = makeCanvas(128, 128);
  if (!created) return null;
  const [canvas, ctx] = created;

  ctx.fillStyle = '#ece9dd';
  ctx.fillRect(0, 0, 128, 128);

  // Micro-stippled warm mineral grain
  for (let i = 0; i < 240; i++) {
    const x = (i * 53 + 7) % 126;
    const y = (i * 89 + 13) % 126;
    ctx.fillStyle = i % 2 === 0 ? 'rgba(222, 218, 204, 0.38)' : 'rgba(255, 254, 248, 0.34)';
    ctx.fillRect(x, y, 2, 2);
  }

  // Very faint vertical roller texture passes
  ctx.strokeStyle = 'rgba(216, 212, 198, 0.18)';
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = 8; x < 128; x += 16) {
    ctx.moveTo(x, 0);
    ctx.lineTo(x, 128);
  }
  ctx.stroke();

  return finishTexture(canvas, 2, 2);
}

/** 128×128 warm oak wood-grain planks for POS counters, promo islands & cafe seating. */
export function createWoodTexture(): CanvasTexture | null {
  const created = makeCanvas(128, 128);
  if (!created) return null;
  const [canvas, ctx] = created;

  ctx.fillStyle = '#cbb899';
  ctx.fillRect(0, 0, 128, 128);

  const plankTones = ['#cdb99a', '#c3af8e', '#d1bea0', '#c7b392'];
  for (let p = 0; p < 4; p++) {
    ctx.fillStyle = plankTones[p];
    ctx.fillRect(0, p * 32, 128, 32);
  }

  // Subtle horizontal wood fibers
  for (let i = 0; i < 42; i++) {
    const y = (i * 19 + 3) % 126;
    const x = (i * 41) % 90;
    const len = 18 + (i * 13) % 36;
    ctx.fillStyle = i % 3 === 0 ? 'rgba(138, 114, 82, 0.18)' : 'rgba(242, 232, 212, 0.2)';
    ctx.fillRect(x, y, len, 1.4);
  }

  // Fine plank seams
  ctx.strokeStyle = 'rgba(130, 108, 78, 0.28)';
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let p = 0; p < 4; p++) {
    const y = p * 32 + 0.5;
    ctx.moveTo(0, y);
    ctx.lineTo(128, y);
  }
  ctx.stroke();

  return finishTexture(canvas, 1, 1);
}

/** 128×128 commercial suspended ceiling tiles + subtle troffer glow accents. */
export function createCeilingTileTexture(): CanvasTexture | null {
  const created = makeCanvas(128, 128);
  if (!created) return null;
  const [canvas, ctx] = created;

  ctx.fillStyle = '#f0eee2';
  ctx.fillRect(0, 0, 128, 128);

  // Subtle recessed LED troffer panel every alternate meter
  ctx.fillStyle = '#f9f8f0';
  ctx.fillRect(20, 24, 88, 36);
  ctx.strokeStyle = '#d9d7c8';
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(20, 24);
  ctx.lineTo(108, 24);
  ctx.lineTo(108, 60);
  ctx.lineTo(20, 60);
  ctx.lineTo(20, 24);
  ctx.stroke();

  // T-bar acoustic grid lines
  ctx.strokeStyle = '#d4d2c3';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(0, 1);
  ctx.lineTo(128, 1);
  ctx.moveTo(1, 0);
  ctx.lineTo(1, 128);
  ctx.moveTo(0, 64);
  ctx.lineTo(128, 64);
  ctx.moveTo(64, 0);
  ctx.lineTo(64, 128);
  ctx.stroke();

  return finishTexture(canvas, 0.5, 0.5);
}

/**
 * 128x128 radial contact-shadow alpha decal so furniture and people sit
 * naturally on the floor without hard rectangular/circular cutout edges.
 */
export function createSoftShadowTexture(): CanvasTexture | null {
  const created = makeCanvas(128, 128);
  if (!created) return null;
  const [canvas, ctx] = created;
  ctx.clearRect(0, 0, 128, 128);

  if (typeof ctx.createRadialGradient === 'function') {
    const grad = ctx.createRadialGradient(64, 64, 6, 64, 64, 62);
    grad.addColorStop(0, 'rgba(20, 26, 21, 0.42)');
    grad.addColorStop(0.55, 'rgba(20, 26, 21, 0.22)');
    grad.addColorStop(0.84, 'rgba(20, 26, 21, 0.06)');
    grad.addColorStop(1, 'rgba(20, 26, 21, 0)');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 128, 128);
  } else {
    for (let i = 0; i < 6; i++) {
      const inset = 10 + i * 7;
      ctx.fillStyle = 'rgba(20, 26, 21, 0.06)';
      ctx.fillRect(inset, inset, 128 - inset * 2, 128 - inset * 2);
    }
  }

  const texture = finishTexture(canvas, 1, 1);
  texture.wrapS = ClampToEdgeWrapping;
  texture.wrapT = ClampToEdgeWrapping;
  return texture;
}

/**
 * 64x64 crisp retail product packaging label artwork (brand bar, copy lines,
 * and miniature barcode strips) compatible with per-instance color tinting.
 */
export function createPackagingLabelTexture(): CanvasTexture | null {
  const created = makeCanvas(64, 64);
  if (!created) return null;
  const [canvas, ctx] = created;

  ctx.fillStyle = '#faf8f2';
  ctx.fillRect(0, 0, 64, 64);

  // Top band + accent pill
  ctx.fillStyle = '#e7e2d4';
  ctx.fillRect(4, 5, 56, 12);
  ctx.fillStyle = '#cf9e64';
  ctx.fillRect(7, 8, 14, 6);

  // Headline + sub-copy print bars
  ctx.fillStyle = '#737066';
  ctx.fillRect(7, 23, 38, 4);
  ctx.fillStyle = '#a8a293';
  ctx.fillRect(7, 30, 48, 3);
  ctx.fillRect(7, 36, 32, 3);

  // Bottom mini nutrition/spec box + barcode ticks
  ctx.fillStyle = '#dcd6c6';
  ctx.fillRect(7, 45, 22, 11);
  ctx.fillStyle = '#4e4c45';
  for (let b = 0; b < 7; b++) {
    ctx.fillRect(36 + b * 3, 46, b % 2 === 0 ? 2 : 1, 10);
  }

  const texture = finishTexture(canvas, 1, 1);
  texture.wrapS = ClampToEdgeWrapping;
  texture.wrapT = ClampToEdgeWrapping;
  return texture;
}

const TEXTURE_CACHE = new Map<string, CanvasTexture | null>();
function cachedTexture(key: string, factory: () => CanvasTexture | null): CanvasTexture | null {
  if (!TEXTURE_CACHE.has(key)) {
    const tex = factory();
    if (tex) tex.dispose = () => {};
    TEXTURE_CACHE.set(key, tex);
  }
  return TEXTURE_CACHE.get(key) ?? null;
}

export const getCachedFloorTileTexture = () => cachedTexture('floor', createFloorTileTexture);
export const getCachedFloorRoughnessTexture = () => cachedTexture('floorRough', createFloorRoughnessTexture);
export const getCachedWallPlasterTexture = () => cachedTexture('wall', createWallPlasterTexture);
export const getCachedWoodTexture = () => cachedTexture('wood', createWoodTexture);
export const getCachedCeilingTileTexture = () => cachedTexture('ceiling', createCeilingTileTexture);
export const getCachedSoftShadowTexture = () => cachedTexture('shadow', createSoftShadowTexture);

const WARMUP_STEPS = [
  getCachedFloorTileTexture,
  getCachedFloorRoughnessTexture,
  getCachedWallPlasterTexture,
  getCachedWoodTexture,
  getCachedCeilingTileTexture,
  getCachedSoftShadowTexture,
];

/** Pre-bakes a single procedural texture per idle slice during 2.5D setup. */
export function warmNextProceduralTexture(step: number): boolean {
  if (step < 0 || step >= WARMUP_STEPS.length) return false;
  WARMUP_STEPS[step]();
  return true;
}
