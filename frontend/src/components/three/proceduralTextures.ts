import { CanvasTexture, RepeatWrapping, SRGBColorSpace } from 'three';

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

  // Soft interior highlight & beveled edge inside each tile
  ctx.strokeStyle = 'rgba(255, 255, 250, 0.45)';
  ctx.lineWidth = 2;
  for (const [x, y] of tiles) {
    ctx.beginPath();
    ctx.moveTo(x + 3, y + 125);
    ctx.lineTo(x + 3, y + 3);
    ctx.lineTo(x + 125, y + 3);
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
  ctx.strokeStyle = '#d8d4c4';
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
