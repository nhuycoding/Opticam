import {
  BoxGeometry,
  CanvasTexture,
  CapsuleGeometry,
  CylinderGeometry,
  DoubleSide,
  MeshBasicMaterial,
  MeshStandardMaterial,
  PlaneGeometry,
  SphereGeometry,
  SRGBColorSpace,
  type Side,
  type Texture,
} from 'three';
import type { Obstacle } from '../../types';

export const UNIT_BOX = new BoxGeometry(1, 1, 1);
UNIT_BOX.dispose = () => {};

export const UNIT_SPHERE = new SphereGeometry(1, 10, 8);
UNIT_SPHERE.dispose = () => {};

export const UNIT_CYL_12 = new CylinderGeometry(1, 1, 1, 12);
UNIT_CYL_12.dispose = () => {};

export const UNIT_CYL_8 = new CylinderGeometry(1, 1, 1, 8);
UNIT_CYL_8.dispose = () => {};

export const UNIT_PLANE = new PlaneGeometry(1, 1);
UNIT_PLANE.dispose = () => {};

const capsulePool = new Map<string, CapsuleGeometry>();
export function getSharedCapsuleGeometry(radius: number, length: number): CapsuleGeometry {
  const key = `${radius.toFixed(3)}|${length.toFixed(3)}`;
  let geo = capsulePool.get(key);
  if (!geo) {
    geo = new CapsuleGeometry(radius, length, 4, 8);
    geo.dispose = () => {};
    capsulePool.set(key, geo);
  }
  return geo;
}

export interface StandardMaterialParams {
  color?: string;
  roughness?: number;
  metalness?: number;
  emissive?: string;
  emissiveIntensity?: number;
  opacity?: number;
  map?: Texture | null;
}

const stdMatPool = new Map<string, MeshStandardMaterial>();
export function getSharedStandardMaterial({
  color = '#dadbd3',
  roughness = 0.8,
  metalness = 0.04,
  emissive,
  emissiveIntensity,
  opacity,
  map,
}: StandardMaterialParams): MeshStandardMaterial {
  const isTransparent = opacity !== undefined && opacity < 1;
  const effEmissive = emissive ?? '#000000';
  const effEmissiveInt = emissive ? (emissiveIntensity ?? 0.5) : 0;
  const effOpacity = opacity ?? 1;
  const key = `${color}|${roughness.toFixed(3)}|${metalness.toFixed(3)}|${effEmissive}|${effEmissiveInt.toFixed(3)}|${effOpacity.toFixed(3)}|${map?.uuid ?? ''}`;
  let mat = stdMatPool.get(key);
  if (!mat) {
    mat = new MeshStandardMaterial({
      color,
      roughness,
      metalness,
      emissive: effEmissive,
      emissiveIntensity: effEmissiveInt,
      transparent: isTransparent,
      opacity: effOpacity,
      depthWrite: !isTransparent,
      map: map ?? null,
    });
    stdMatPool.set(key, mat);
  }
  return mat;
}

export interface BasicMaterialParams {
  color?: string;
  opacity?: number;
  map?: Texture | null;
  transparent?: boolean;
  wireframe?: boolean;
  depthWrite?: boolean;
  side?: Side;
}

const basicMatPool = new Map<string, MeshBasicMaterial>();
export function getSharedBasicMaterial({
  color = '#ffffff',
  opacity = 1,
  map = null,
  transparent,
  wireframe = false,
  depthWrite,
  side,
}: BasicMaterialParams): MeshBasicMaterial {
  const isTransparent = transparent ?? opacity < 1;
  const effDepthWrite = depthWrite ?? !isTransparent;
  const key = `${color}|${opacity.toFixed(3)}|${isTransparent ? 1 : 0}|${wireframe ? 1 : 0}|${effDepthWrite ? 1 : 0}|${side ?? 'f'}|${map?.uuid ?? ''}`;
  let mat = basicMatPool.get(key);
  if (!mat) {
    mat = new MeshBasicMaterial({
      color,
      opacity,
      map,
      transparent: isTransparent,
      wireframe,
      depthWrite: effDepthWrite,
      ...(side !== undefined ? { side } : {}),
    });
    basicMatPool.set(key, mat);
  }
  return mat;
}

export type ImpostorKind =
  | 'shelf'
  | 'fridge'
  | 'freezer'
  | 'table'
  | 'chair'
  | 'cabinet'
  | 'counter'
  | 'person'
  | 'camera';

export function impostorKindForObstacle(o: Obstacle): ImpostorKind {
  if (o.type === 'pos') return 'counter';
  switch (o.fixture) {
    case 'fridge':
      return 'fridge';
    case 'freezer':
      return 'freezer';
    case 'seating':
      return 'table';
    case 'chair':
      return 'chair';
    case 'locked-cabinet':
    case 'locker':
    case 'atm':
      return 'cabinet';
    case 'food-counter':
    case 'snack-bar':
    case 'bakery-case':
    case 'basket-stand':
      return 'counter';
    default:
      return 'shelf';
  }
}

const impostorTexPool = new Map<string, CanvasTexture>();

function roundedRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath();
  if (typeof ctx.roundRect === 'function') {
    ctx.roundRect(x, y, w, h, r);
  } else {
    ctx.rect(x, y, w, h);
  }
}

export function getImpostorTexture(kind: ImpostorKind, accent = '#567a6b'): CanvasTexture | null {
  const key = `${kind}|${kind === 'person' ? accent : ''}`;
  const cached = impostorTexPool.get(key);
  if (cached) return cached;
  if (typeof document === 'undefined' || typeof document.createElement !== 'function') return null;
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;

  ctx.clearRect(0, 0, 128, 128);

  if (kind === 'person') {
    // Ground contact shadow + clean 2D human silhouette
    ctx.fillStyle = 'rgba(20, 26, 22, 0.28)';
    ctx.beginPath();
    ctx.ellipse(64, 118, 22, 6, 0, 0, Math.PI * 2);
    ctx.fill();

    // Legs
    ctx.fillStyle = '#384340';
    roundedRect(ctx, 47, 72, 14, 42, 4);
    ctx.fill();
    roundedRect(ctx, 67, 72, 14, 42, 4);
    ctx.fill();

    // Torso shirt
    ctx.fillStyle = accent;
    roundedRect(ctx, 42, 34, 44, 42, 10);
    ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,0.22)';
    ctx.lineWidth = 2;
    ctx.stroke();

    // Head + hair cap
    ctx.fillStyle = '#d7b290';
    ctx.beginPath();
    ctx.arc(64, 21, 12, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#332d26';
    ctx.beginPath();
    ctx.arc(64, 17, 12, Math.PI, Math.PI * 2);
    ctx.fill();
  } else if (kind === 'camera') {
    ctx.fillStyle = '#eef1ea';
    ctx.strokeStyle = '#354c46';
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.arc(64, 64, 34, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = '#1d3236';
    ctx.beginPath();
    ctx.arc(64, 68, 15, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#4fc975';
    ctx.beginPath();
    ctx.arc(82, 48, 6, 0, Math.PI * 2);
    ctx.fill();
  } else if (kind === 'fridge' || kind === 'freezer') {
    const top = kind === 'freezer' ? 48 : 16;
    const h = 114 - top;
    ctx.fillStyle = kind === 'fridge' ? '#b7cbc8' : '#cad7d4';
    roundedRect(ctx, 18, top, 92, h, 8);
    ctx.fill();
    ctx.fillStyle = '#d9ecec';
    roundedRect(ctx, 25, top + 10, 36, h - 22, 4);
    ctx.fill();
    roundedRect(ctx, 67, top + 10, 36, h - 22, 4);
    ctx.fill();
    ctx.fillStyle = '#6c8782';
    roundedRect(ctx, 16, top, 96, 12, 5);
    ctx.fill();
  } else if (kind === 'table') {
    ctx.fillStyle = '#4b554e';
    ctx.fillRect(30, 68, 10, 48);
    ctx.fillRect(88, 68, 10, 48);
    ctx.fillStyle = '#c5a479';
    roundedRect(ctx, 16, 54, 96, 16, 5);
    ctx.fill();
    ctx.strokeStyle = '#8b6d46';
    ctx.lineWidth = 2;
    ctx.stroke();
  } else if (kind === 'chair') {
    ctx.fillStyle = '#454e49';
    ctx.fillRect(42, 74, 8, 40);
    ctx.fillRect(78, 74, 8, 40);
    ctx.fillStyle = '#829a85';
    roundedRect(ctx, 36, 36, 56, 32, 6);
    ctx.fill();
    ctx.fillStyle = '#9e7c54';
    roundedRect(ctx, 34, 66, 60, 12, 4);
    ctx.fill();
  } else if (kind === 'counter') {
    ctx.fillStyle = '#b99b72';
    roundedRect(ctx, 16, 42, 96, 74, 6);
    ctx.fill();
    ctx.fillStyle = '#e4decb';
    roundedRect(ctx, 14, 34, 100, 14, 4);
    ctx.fill();
    ctx.fillStyle = '#536e61';
    ctx.fillRect(26, 64, 76, 16);
  } else if (kind === 'cabinet') {
    ctx.fillStyle = '#6b7971';
    roundedRect(ctx, 24, 16, 80, 100, 6);
    ctx.fill();
    ctx.fillStyle = '#b8c7c2';
    roundedRect(ctx, 31, 26, 30, 74, 4);
    ctx.fill();
    roundedRect(ctx, 67, 26, 30, 74, 4);
    ctx.fill();
  } else {
    // Shelf with warm product bands
    ctx.fillStyle = '#828e84';
    roundedRect(ctx, 16, 20, 96, 96, 6);
    ctx.fill();
    ctx.fillStyle = '#d9ddd2';
    ctx.fillRect(22, 26, 84, 84);
    const bandColors = ['#c96f4b', '#6c987b', '#cfa24d', '#5d839b'];
    for (let i = 0; i < 4; i++) {
      const by = 32 + i * 20;
      ctx.fillStyle = bandColors[i];
      ctx.fillRect(26, by, 76, 10);
      ctx.fillStyle = '#9aa399';
      ctx.fillRect(22, by + 10, 84, 4);
    }
  }

  const tex = new CanvasTexture(canvas);
  tex.colorSpace = SRGBColorSpace;
  tex.needsUpdate = true;
  impostorTexPool.set(key, tex);
  return tex;
}

export { DoubleSide };
