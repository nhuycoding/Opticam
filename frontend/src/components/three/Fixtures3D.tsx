import { memo, useLayoutEffect, useMemo, useRef, type ReactNode } from 'react';
import * as THREE from 'three';
import type { ThreeEvent } from '@react-three/fiber';
import type { Obstacle, ShelfTier } from '../../types';
import type { Selection } from '../canvas/shared';
import type { Pt } from '../../core/geometry';
import { fixtureBodyRotation } from './sceneGeometry';
import { ShelfProducts3D } from './ShelfProducts3D';
import { StaticGlbModel3D, useStaticGlb } from './StaticGlbModel3D';
import { analyzeObstacleCraved } from '../../core/craved';
import {
  getSharedBasicMaterial,
  getSharedStandardMaterial,
  UNIT_BOX,
  UNIT_CYL_12,
  UNIT_PLANE,
  UNIT_SPHERE,
} from './renderPool';

type Triple = [number, number, number];

export function Block({ size, at = [0, 0, 0], color = '#dadbd3', roughness = 0.8, metalness = 0.04, ...rest }: {
  size: Triple; at?: Triple; color?: string; roughness?: number; metalness?: number;
  emissive?: string; emissiveIntensity?: number; map?: THREE.Texture | null;
  rotation?: Triple; opacity?: number;
}) {
  const isTransparent = rest.opacity !== undefined;
  const castsShadow = !isTransparent && size[1] >= 0.045 && Math.max(size[0], size[1], size[2]) >= 0.16;
  const material = getSharedStandardMaterial({
    color,
    roughness,
    metalness,
    emissive: rest.emissive,
    emissiveIntensity: rest.emissiveIntensity,
    opacity: rest.opacity,
    map: rest.map,
  });
  return <mesh geometry={UNIT_BOX} material={material} position={at} scale={size} rotation={rest.rotation} castShadow={castsShadow} receiveShadow />;
}

export function Cyl({ rTop, rBot = rTop, height, seg = 12, at = [0, 0, 0], color = '#8b958e', roughness = 0.4, metalness = 0.5, rotation, emissive, emissiveIntensity }: {
  rTop: number; rBot?: number; height: number; seg?: number; at?: Triple; color?: string;
  roughness?: number; metalness?: number; rotation?: Triple; emissive?: string; emissiveIntensity?: number;
}) {
  const castsShadow = Math.max(rTop, rBot) >= 0.04 || height >= 0.28;
  const material = getSharedStandardMaterial({ color, roughness, metalness, emissive, emissiveIntensity });
  const effH = Math.max(0.005, height);
  if (rBot === rTop && seg <= 12) {
    return <mesh geometry={UNIT_CYL_12} material={material} position={at} rotation={rotation} scale={[rTop, effH, rTop]} castShadow={castsShadow} receiveShadow />;
  }
  return <mesh material={material} position={at} rotation={rotation} castShadow={castsShadow} receiveShadow>
    <cylinderGeometry args={[rTop, rBot, effH, seg]} />
  </mesh>;
}

function SpherePart({ r, at = [0, 0, 0], scale = [1, 1, 1], color = '#d69745', roughness = 0.55, metalness = 0.05 }: {
  r: number; at?: Triple; scale?: Triple; color?: string; roughness?: number; metalness?: number;
}) {
  const material = getSharedStandardMaterial({ color, roughness, metalness });
  return <mesh geometry={UNIT_SPHERE} material={material} position={at} scale={[r * scale[0], r * scale[1], r * scale[2]]} receiveShadow />;
}

function ShelfPriceTags({ w, d, shelfYs, sides, thickness }: { w: number; d: number; shelfYs: number[]; sides: number[]; thickness: number }) {
  const ref = useRef<THREE.InstancedMesh>(null);
  const tagCount = Math.max(2, Math.min(8, Math.floor(w / 0.24)));
  const total = shelfYs.length * sides.length * tagCount;
  const material = useMemo(() => getSharedStandardMaterial({ color: '#ffffff', roughness: 0.46 }), []);
  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const item = new THREE.Object3D();
    const color = new THREE.Color();
    const tagH = Math.max(0.012, thickness * 0.5);
    let idx = 0;
    shelfYs.forEach((y, i) => {
      sides.forEach((side) => {
        for (let ti = 0; ti < tagCount; ti++) {
          const tx = -w * 0.4 + ((ti + 0.5) * w * 0.8) / tagCount;
          item.position.set(tx, y, side * (d / 2 + 0.009));
          item.scale.set(0.048, tagH, 0.004);
          item.updateMatrix();
          mesh.setMatrixAt(idx, item.matrix);
          mesh.setColorAt(idx, color.set((ti + i) % 3 === 1 ? '#f1cf5a' : '#f7f5ee'));
          idx++;
        }
      });
    });
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    mesh.computeBoundingSphere();
  }, [w, d, shelfYs, sides, thickness, tagCount]);
  if (!total) return null;
  return <instancedMesh ref={ref} args={[UNIT_BOX, material, total]} castShadow={false} receiveShadow={false} />;
}

function Shelving({ w, d, h, oneSided, endcap, productLimit, tiers, showProducts = true, showPriceTags = true }: {
  w: number; d: number; h: number; oneSided: boolean; endcap?: boolean; productLimit: number; tiers?: ShelfTier[]; showProducts?: boolean; showPriceTags?: boolean;
}) {
  const levels = Math.max(2, Math.min(6, tiers?.length ? tiers.length + 1 : Math.round(h / 0.4) + 1));
  const baseHeight = Math.min(0.12, h * 0.14), thickness = Math.min(0.035, h * 0.035);
  const shelfYs = Array.from({ length: levels }, (_, i) => baseHeight + thickness / 2 + (h - baseHeight - thickness) * i / (levels - 1));
  const panelHeight = Math.max(h * 0.1, h - baseHeight - thickness - 0.01);
  const postHeight = Math.max(h * 0.2, h - thickness - 0.012);
  const sides = oneSided ? [1] : [-1, 1];
  const dividerCount = w >= 1.4 ? Math.max(1, Math.min(4, Math.floor(w / 0.9) - 1)) : 0;
  return <>
    <Block size={[Math.max(0.04, w - 0.03), baseHeight * 0.44, Math.max(0.04, d - 0.04)]} at={[0, baseHeight * 0.22, 0]} color={oneSided ? '#745e45' : '#4a534c'} roughness={0.55} metalness={0.28} />
    <Block size={[w, baseHeight * 0.58, d]} at={[0, baseHeight * 0.71, 0]} color={oneSided ? '#9f8f76' : '#97a398'} roughness={0.62} metalness={0.22} />
    <Block size={[Math.max(0.02, w - 0.05), panelHeight, Math.min(0.04, d * 0.16)]} at={[0, baseHeight + panelHeight / 2, oneSided ? -d / 2 + 0.025 : 0]} color={oneSided ? '#d8d5c6' : '#c0cac0'} roughness={0.72} />
    {oneSided && !endcap && <>
      <Block size={[w + 0.02, 0.05, d + 0.02]} at={[0, h + 0.02, 0]} color="#7f6a52" roughness={0.5} />
      <Block size={[w - 0.04, 0.018, 0.035]} at={[0, h - 0.01, d * 0.15]} color="#fff5dc" emissive="#fff0c8" emissiveIntensity={0.48} roughness={0.25} />
    </>}
    {!oneSided && (
      <group>
        <Block size={[Math.min(0.46, w * 0.36), 0.09, 0.024]} at={[0, h + 0.1, 0]} color="#53685c" roughness={0.4} metalness={0.25} />
        <Block size={[0.024, 0.09, 0.024]} at={[-Math.min(0.18, w * 0.14), h + 0.045, 0]} color="#6f7d76" roughness={0.3} metalness={0.65} />
        <Block size={[0.024, 0.09, 0.024]} at={[Math.min(0.18, w * 0.14), h + 0.045, 0]} color="#6f7d76" roughness={0.3} metalness={0.65} />
      </group>
    )}
    {[-1, 1].map(side => <Block key={side} size={[Math.min(0.038, w * 0.1), postHeight, Math.max(0.02, d - 0.02)]} at={[side * (w / 2 - 0.022), postHeight / 2, 0]} color={endcap ? '#bc7343' : '#7e8d85'} roughness={0.36} metalness={0.44} />)}
    {Array.from({ length: dividerCount }, (_, di) => {
      const dx = -w / 2 + ((di + 1) * w) / (dividerCount + 1);
      return <Block key={`div-${di}`} size={[0.018, postHeight * 0.96, d * 0.86]} at={[dx, postHeight * 0.48, 0]} color="#adb7ae" roughness={0.5} metalness={0.25} />;
    })}
    {shelfYs.map((y, i) => <group key={i}>
      <Block size={[w, thickness, d]} at={[0, y, 0]} color="#e6eae2" roughness={0.52} metalness={0.14} />
      {sides.map(side => (
        <Block key={side} size={[w - 0.02, Math.max(0.014, thickness * 0.6), 0.012]} at={[0, y, side * (d / 2 + 0.002)]} color={endcap ? '#c27947' : '#b9966b'} roughness={0.42} metalness={0.18} />
      ))}
    </group>)}
    {showPriceTags && <ShelfPriceTags w={w} d={d} shelfYs={shelfYs} sides={sides} thickness={thickness} />}
    {showProducts && <ShelfProducts3D w={w} d={d} shelfYs={shelfYs} thickness={thickness} oneSided={oneSided} limit={productLimit} tiers={tiers} dividerCount={dividerCount} />}
  </>;
}

function LockedCabinet({ w, d, h, productLimit, tiers, showProducts = true }: { w: number; d: number; h: number; productLimit: number; tiers?: ShelfTier[]; showProducts?: boolean }) {
  const frame = 0.038;
  const levels = Math.max(2, Math.min(6, tiers?.length ? tiers.length + 1 : 5));
  const baseHeight = Math.min(0.18, h * 0.12);
  const shelfYs = Array.from({ length: levels }, (_, i) => baseHeight + frame / 2 + (h - baseHeight - frame) * i / (levels - 1));
  return <>
    <Block size={[w, baseHeight, d]} at={[0, baseHeight / 2, 0]} color="#425556" roughness={0.42} metalness={0.42} />
    <Block size={[w + 0.01, frame, d + 0.01]} at={[0, h - frame / 2, 0]} color="#425556" roughness={0.38} metalness={0.46} />
    <Block size={[w - frame * 2.4, 0.016, 0.04]} at={[0, h - frame - 0.008, d * 0.18]} color="#fff5dc" emissive="#fff0c8" emissiveIntensity={0.68} roughness={0.25} />
    <Block size={[w - 0.02, h - baseHeight - frame, 0.03]} at={[0, (h + baseHeight - frame) / 2, -d / 2 + 0.02]} color="#dce6e7" roughness={0.58} />
    {[-1, 1].map((side) => (
      <Block key={side} size={[frame, h, d]} at={[side * (w / 2 - frame / 2), h / 2, 0]} color="#3a4c4d" roughness={0.34} metalness={0.48} />
    ))}
    {shelfYs.map((y, i) => <Block key={i} size={[w - frame * 2, 0.025, d - 0.05]} at={[0, y, 0]} color="#d6e2e2" roughness={0.42} metalness={0.2} />)}
    {showProducts && <ShelfProducts3D w={Math.max(0.2, w - 0.08)} d={Math.max(0.15, d - 0.08)} shelfYs={shelfYs} thickness={0.025} oneSided limit={productLimit} tiers={tiers} />}
    <Block size={[w - frame * 2, Math.max(0.2, h - baseHeight - frame), 0.014]} at={[0, (h + baseHeight - frame) / 2, d / 2 - 0.015]} color="#d4eaee" opacity={0.22} roughness={0.06} metalness={0.22} />
    {/* Dual glass door center mullion seam + corner hinges + brass cam lock + pull handles */}
    <Block size={[0.014, Math.max(0.2, h - baseHeight - frame), 0.016]} at={[0, (h + baseHeight - frame) / 2, d / 2 - 0.012]} color="#6f8788" roughness={0.3} metalness={0.55} />
    <Cyl rTop={0.018} rBot={0.018} height={0.028} at={[0, h * 0.52, d / 2 + 0.004]} rotation={[Math.PI / 2, 0, 0]} color="#cfa04f" roughness={0.2} metalness={0.82} />
    {[-0.08, 0.08].map((rx, idx) => (
      <Cyl key={idx} rTop={0.008} height={0.16} at={[w * rx, h * 0.52, d / 2 + 0.012]} color="#b4c0be" roughness={0.22} metalness={0.78} />
    ))}
  </>;
}

function PromoIsland({ w, d, h, productLimit, tiers, woodTex, showProducts = true }: { w: number; d: number; h: number; productLimit: number; tiers?: ShelfTier[]; woodTex?: THREE.Texture | null; showProducts?: boolean }) {
  const baseH = Math.min(0.45, h * 0.42);
  const midH = Math.max(0.25, h * 0.35);
  const topW = w * 0.72, topD = d * 0.72;
  const shelfYs = [baseH, baseH + midH * 0.85, h];
  return <>
    <Block size={[w - 0.04, 0.06, d - 0.04]} at={[0, 0.03, 0]} color="#4e5650" roughness={0.5} metalness={0.3} />
    <Block size={[w, baseH - 0.04, d]} at={[0, (baseH + 0.04) / 2, 0]} color={woodTex ? '#e3d8c4' : '#c5bba4'} map={woodTex} roughness={0.62} />
    <Block size={[w + 0.03, 0.04, d + 0.03]} at={[0, baseH, 0]} color="#6b6456" roughness={0.42} metalness={0.28} />
    {/* Brass/gold promo lip border */}
    <Block size={[w + 0.036, 0.018, d + 0.036]} at={[0, baseH + 0.022, 0]} color="#c4834b" roughness={0.35} metalness={0.42} />
    <Block size={[topW, midH, topD]} at={[0, baseH + midH / 2, 0]} color={woodTex ? '#eee4d0' : '#dfd8c5'} map={woodTex} roughness={0.62} />
    <Block size={[topW + 0.024, 0.03, topD + 0.024]} at={[0, baseH + midH, 0]} color="#8b7b5f" roughness={0.45} metalness={0.18} />
    <Cyl rTop={0.012} height={0.26} at={[0, baseH + midH + 0.13, 0]} color="#6f7a74" roughness={0.3} metalness={0.65} />
    <Block size={[Math.min(0.46, topW * 0.68), 0.18, 0.022]} at={[0, baseH + midH + 0.27, 0]} color="#b56c3b" roughness={0.4} />
    <Block size={[Math.min(0.4, topW * 0.58), 0.12, 0.026]} at={[0, baseH + midH + 0.27, 0]} color="#f8f2e2" roughness={0.48} />
    {showProducts && <ShelfProducts3D w={topW} d={topD} shelfYs={shelfYs} thickness={0.03} oneSided={false} limit={productLimit} tiers={tiers} />}
  </>;
}

function LockerBank({ w, d, h }: { w: number; d: number; h: number }) {
  const cols = Math.max(2, Math.min(6, Math.round(w / 0.35)));
  const rows = Math.max(2, Math.min(4, Math.round(h / 0.45)));
  return <>
    <Block size={[w, 0.06, d]} at={[0, 0.03, 0]} color="#535d58" roughness={0.5} metalness={0.35} />
    <Block size={[w, h - 0.06, d]} at={[0, (h + 0.06) / 2, 0]} color="#8e9c96" roughness={0.48} metalness={0.34} />
    <Block size={[w + 0.015, 0.04, d + 0.015]} at={[0, h + 0.02, 0]} color="#6f7d77" roughness={0.42} metalness={0.38} />
    {Array.from({ length: cols }, (_, c) =>
      Array.from({ length: rows }, (_, r) => {
        const cw = w / cols - 0.025, ch = (h - 0.08) / rows - 0.03;
        const cx = -w / 2 + (c + 0.5) * (w / cols), cy = 0.07 + (r + 0.5) * ((h - 0.08) / rows);
        return <group key={`${c}_${r}`}>
          <Block size={[cw, ch, 0.02]} at={[cx, cy, d / 2 + 0.008]} color="#cad4d0" roughness={0.4} metalness={0.3} />
          <Block size={[cw * 0.56, 0.012, 0.006]} at={[cx, cy + ch * 0.28, d / 2 + 0.02]} color="#67736e" roughness={0.45} />
          <Block size={[cw * 0.24, 0.022, 0.006]} at={[cx, cy + ch * 0.14, d / 2 + 0.02]} color="#f2ede0" roughness={0.5} />
          <Cyl rTop={0.012} height={0.016} at={[cx + cw * 0.34, cy, d / 2 + 0.022]} rotation={[Math.PI / 2, 0, 0]} color="#495752" roughness={0.28} metalness={0.72} />
        </group>;
      })
    )}
  </>;
}

function Cabinet({ w, d, h, freezer, label, productLimit, tiers, showProducts = true }: {
  w: number; d: number; h: number; freezer: boolean; label?: string; productLimit: number; tiers?: ShelfTier[]; showProducts?: boolean;
}) {
  const doors = Math.max(1, Math.min(4, Math.round(w / 0.65)));
  const capHeight = Math.min(0.12, h * 0.2);
  const bodyHeight = h - capHeight;
  const text = (label ?? '').toLowerCase();
  const isOpenChiller = !freezer && /tủ mở|open|trái cây|salad|sushi|cơm nắm|dairy|hải sản/.test(text);
  const isSlush = freezer && /frozen beverages|slush/.test(text);
  const chestBrandColor = /walls/.test(text) ? '#b84c48' : /aice/.test(text) ? '#4b86b4' : '#587873';

  if (isSlush) {
    const hopperCount = Math.max(2, Math.min(3, Math.round(w / 0.42)));
    const bowlColors = ['#d15555', '#4c99b8', '#e09a42'];
    return <>
      <Block size={[w, bodyHeight, d]} at={[0, bodyHeight / 2, 0]} color="#c9d6d4" roughness={0.4} metalness={0.28} />
      <Block size={[w + 0.015, capHeight, d + 0.015]} at={[0, h - capHeight / 2, 0]} color="#728c88" roughness={0.38} metalness={0.36} />
      <Block size={[w * 0.88, 0.025, d * 0.25]} at={[0, h + 0.012, d * 0.34]} color="#53615c" roughness={0.28} metalness={0.62} />
      {Array.from({ length: hopperCount }, (_, hi) => {
        const hx = -w * 0.32 + (hi * w * 0.64) / Math.max(1, hopperCount - 1);
        return <group key={hi}>
          <Block size={[Math.min(0.26, w / hopperCount * 0.72), 0.26, d * 0.52]} at={[hx, h + 0.14, 0]} color={bowlColors[hi % bowlColors.length]} opacity={0.78} roughness={0.12} metalness={0.08} />
          <Block size={[Math.min(0.28, w / hopperCount * 0.76), 0.032, d * 0.56]} at={[hx, h + 0.28, 0]} color="#3b4844" roughness={0.3} metalness={0.48} />
          <Cyl rTop={0.012} height={0.08} at={[hx, h + 0.1, d * 0.3]} color="#252f2c" roughness={0.25} metalness={0.65} />
        </group>;
      })}
    </>;
  }

  if (freezer) {
    const iceColors = ['#e08976', '#f2cf78', '#78b8a8', '#d97fa2', '#f4efe2'];
    const packs = Math.max(2, Math.min(8, Math.round(w / 0.24)));
    return <>
      <Block size={[w, bodyHeight, d]} at={[0, bodyHeight / 2, 0]} color="#c9d6d4" roughness={0.42} metalness={0.24} />
      <Block size={[w + 0.015, capHeight, d + 0.015]} at={[0, h - capHeight / 2, 0]} color="#728c88" roughness={0.4} metalness={0.34} />
      {/* Brand bumper stripe + recessed ice-cream tubs behind clear sliding glass lids */}
      <Block size={[w + 0.022, Math.max(0.035, bodyHeight * 0.14), 0.018]} at={[0, bodyHeight * 0.74, d / 2 + 0.008]} color={chestBrandColor} roughness={0.38} metalness={0.18} />
      <Block size={[w - 0.08, 0.025, d * 0.76]} at={[0, h - 0.004, 0]} color="#dff1f2" roughness={0.22} />
      {Array.from({ length: packs }, (_, pi) => {
        const px = -w * 0.4 + (pi * w * 0.8) / Math.max(1, packs - 1);
        return <group key={pi}>
          <Block size={[Math.min(0.16, w / packs * 0.72), 0.035, d * 0.28]} at={[px, h + 0.012, -d * 0.16]} color={iceColors[pi % iceColors.length]} roughness={0.48} />
          <Block size={[Math.min(0.16, w / packs * 0.72), 0.035, d * 0.28]} at={[px, h + 0.012, d * 0.18]} color={iceColors[(pi + 2) % iceColors.length]} roughness={0.48} />
        </group>;
      })}
      {Array.from({ length: doors }, (_, i) => {
        const doorCx = -w / 2 + (w / doors) * (i + 0.5);
        return <group key={i}>
          <Block size={[Math.max(0.01, w / doors - 0.05), 0.018, d * 0.78]} at={[doorCx, h + 0.032, 0]} color="#cce6e8" opacity={0.26} roughness={0.08} metalness={0.18} />
          <Cyl rTop={0.01} height={Math.min(0.14, d * 0.22)} at={[doorCx + (w / doors) * 0.28, h + 0.048, 0]} rotation={[Math.PI / 2, 0, 0]} color="#4c6461" roughness={0.25} metalness={0.74} />
        </group>;
      })}
      <Block size={[0.055, 0.016, 0.01]} at={[w * 0.36, h - capHeight / 2, d / 2 + 0.014]} color="#89c47f" emissive="#6fc477" emissiveIntensity={0.8} roughness={0.2} />
    </>;
  }

  const shelfCount = Math.max(2, Math.min(6, tiers?.length ? tiers.length + 1 : 5));
  const shelfStart = Math.max(0.16, bodyHeight * 0.14);
  const shelfYs = bodyHeight > 0.45 && d > 0.25
    ? Array.from({ length: shelfCount }, (_, i) => shelfStart + (bodyHeight - shelfStart - 0.04) * i / (shelfCount - 1))
    : [];
  const innerZ = d * 0.14;
  return <>
    <Block size={[w, bodyHeight, d * 0.46]} at={[0, bodyHeight / 2, -d * 0.27]} color="#c9d6d4" roughness={0.42} metalness={0.24} />
    <Block size={[w + 0.015, capHeight, d + 0.015]} at={[0, h - capHeight / 2, 0]} color="#728c88" roughness={0.4} metalness={0.34} />
    {[-1, 1].map((side) => (
      <Block key={`cheek-${side}`} size={[0.036, bodyHeight, d * 0.52]} at={[side * (w / 2 - 0.018), bodyHeight / 2, d * 0.22]} color="#536864" roughness={0.4} metalness={0.32} />
    ))}
    <Block size={[w, Math.min(0.14, bodyHeight * 0.12), d * 0.54]} at={[0, Math.min(0.07, bodyHeight * 0.06), d * 0.21]} color="#4e625e" roughness={0.48} metalness={0.28} />
    {/* Cool-white chilled canopy LED valance strip */}
    <Block size={[w - 0.08, 0.016, 0.03]} at={[0, bodyHeight - 0.012, d * 0.36]} color="#e2f8ff" emissive="#c2f0ff" emissiveIntensity={0.75} roughness={0.2} />
    {shelfYs.map((sy, idx) => (
      <group key={`cs-${idx}`}>
        <Block size={[w - 0.08, 0.02, d * 0.44]} at={[0, sy, innerZ]} color="#dce8e5" roughness={0.42} metalness={0.22} />
        <Block size={[w - 0.09, 0.02, 0.008]} at={[0, sy + 0.006, innerZ + d * 0.22]} color={isOpenChiller ? '#74a89d' : '#a8bab6'} roughness={0.35} />
      </group>
    ))}
    {showProducts && shelfYs.length >= 2 && (
      <group position={[0, 0, innerZ]}>
        <ShelfProducts3D w={Math.max(0.2, w - 0.1)} d={Math.max(0.15, d * 0.4)} shelfYs={shelfYs} thickness={0.02} oneSided limit={productLimit} tiers={tiers} />
      </group>
    )}
    {isOpenChiller ? (
      <Block size={[w - 0.04, Math.min(0.1, bodyHeight * 0.1), 0.016]} at={[0, Math.min(0.09, bodyHeight * 0.09), d / 2 - 0.004]} color="#3a4c48" roughness={0.5} metalness={0.35} />
    ) : (
      Array.from({ length: doors }, (_, i) => {
        const doorCx = -w / 2 + (w / doors) * (i + 0.5);
        const doorW = Math.max(0.01, w / doors - 0.05);
        return <group key={i}>
          <Block size={[doorW, h * 0.74, 0.018]} at={[doorCx, h * 0.49, d / 2 - 0.004]} color="#94b9b8" opacity={0.22} roughness={0.08} metalness={0.22} />
          {/* Door perimeter mullions */}
          <Block size={[doorW, 0.02, 0.022]} at={[doorCx, h * 0.855, d / 2 - 0.003]} color="#4a5d59" roughness={0.32} metalness={0.55} />
          <Block size={[doorW, 0.02, 0.022]} at={[doorCx, h * 0.125, d / 2 - 0.003]} color="#4a5d59" roughness={0.32} metalness={0.55} />
          <Block size={[Math.min(0.036, w / doors * 0.09), h * 0.64, 0.006]} at={[-w / 2 + w / doors * (i + 0.18), h * 0.49, d / 2 + 0.008]} color="#d8f3f0" emissive="#bdf0ea" emissiveIntensity={0.55} roughness={0.08} metalness={0.12} />
          <Cyl rTop={0.011} height={h * 0.28} at={[-w / 2 + w / doors * (i + 0.88), h * 0.49, d / 2 + 0.022]} color="#536d6a" roughness={0.22} metalness={0.78} />
        </group>;
      })
    )}
    <Block size={[w * 0.84, Math.min(0.045, h * 0.05), 0.014]} at={[0, h * 0.055, d / 2 + 0.006]} color="#5e766f" roughness={0.55} metalness={0.32} />
    <Block size={[Math.min(0.04, w * 0.1), Math.min(0.015, capHeight * 0.25), 0.008]} at={[w * 0.35, h - capHeight / 2, d / 2 + 0.014]} color="#89c47f" emissive="#6fc477" emissiveIntensity={0.8} roughness={0.2} />
  </>;
}

function CounterBase({ w, d, h, woodTex }: { w: number; d: number; h: number; woodTex?: THREE.Texture | null }) {
  const topHeight = Math.min(0.06, h * 0.25), bodyHeight = Math.max(0.04, h - topHeight);
  return <>
    <Block size={[Math.max(0.04, w - 0.08), Math.min(0.08, bodyHeight * 0.12), Math.max(0.04, d - 0.08)]} at={[0, Math.min(0.04, bodyHeight * 0.06), 0]} color="#4e5550" roughness={0.55} metalness={0.24} />
    <Block size={[Math.max(0.02, w - 0.04), bodyHeight, Math.max(0.02, d - 0.04)]} at={[0, bodyHeight / 2, 0]} color={woodTex ? '#e6d8be' : '#c5b79d'} map={woodTex} roughness={0.58} />
    <Block size={[w, topHeight, d]} at={[0, h - topHeight / 2, 0]} color="#465249" roughness={0.3} metalness={0.18} />
  </>;
}

function Counter({ w, d, h, pos, label, woodTex }: { w: number; d: number; h: number; pos: boolean; label?: string; woodTex?: THREE.Texture | null }) {
  const text = (label ?? '').toLowerCase();
  if (!pos && /toilet/.test(text)) {
    // Ceramic restroom toilet: pedestal bowl, seat lid ring, rear cistern & chrome flush lever
    return <>
      <Cyl rTop={Math.min(0.17, w * 0.34)} rBot={Math.min(0.13, w * 0.26)} height={h * 0.56} at={[0, h * 0.28, d * 0.12]} color="#f4f5f0" roughness={0.18} metalness={0.06} />
      <Cyl rTop={Math.min(0.19, w * 0.38)} height={0.035} at={[0, h * 0.58, d * 0.12]} color="#ffffff" roughness={0.14} metalness={0.08} />
      <Block size={[w * 0.78, h * 0.72, d * 0.36]} at={[0, h * 0.36 + 0.16, -d * 0.24]} color="#f0f1eb" roughness={0.2} metalness={0.06} />
      <Block size={[w * 0.82, 0.035, d * 0.4]} at={[0, h * 0.74 + 0.16, -d * 0.24]} color="#ffffff" roughness={0.15} metalness={0.08} />
      <Cyl rTop={0.014} height={0.05} at={[w * 0.22, h * 0.76 + 0.16, -d * 0.24]} color="#c4cfca" roughness={0.2} metalness={0.85} />
    </>;
  }
  if (!pos && /sink|bồn rửa wc/.test(text)) {
    // Ceramic vanity washbasin + chrome mixer faucet + soap pump + mirror trim
    const deckH = Math.min(0.84, h);
    return <>
      <Block size={[w * 0.88, deckH * 0.86, d * 0.82]} at={[0, deckH * 0.43, 0]} color="#dde3de" roughness={0.48} metalness={0.08} />
      <Block size={[w, 0.05, d]} at={[0, deckH - 0.025, 0]} color="#f4f6f2" roughness={0.18} metalness={0.1} />
      <Cyl rTop={Math.min(0.18, w * 0.34)} rBot={Math.min(0.14, w * 0.28)} height={0.06} at={[0, deckH + 0.015, d * 0.08]} color="#ffffff" roughness={0.12} metalness={0.08} />
      <Cyl rTop={0.014} height={0.14} at={[0, deckH + 0.08, -d * 0.22]} color="#c8d2ce" roughness={0.18} metalness={0.88} />
      <Cyl rTop={0.025} height={0.08} at={[w * 0.28, deckH + 0.04, -d * 0.18]} color="#6f9c92" roughness={0.3} />
    </>;
  }
  if (!pos && /lotto/.test(text)) {
    const deckH = Math.min(0.95, h * 0.9);
    return <>
      <CounterBase w={w} d={d} h={deckH} woodTex={woodTex} />
      <Block size={[w * 0.56, 0.04, d * 0.6]} at={[-w * 0.16, deckH + 0.03, 0.02]} color="#ebe0c5" roughness={0.48} rotation={[0.14, 0, 0]} />
      <Block size={[w * 0.28, 0.18, 0.04]} at={[w * 0.24, deckH + 0.1, -0.04]} color="#354642" roughness={0.32} metalness={0.4} rotation={[-0.18, 0, 0]} />
      <Block size={[w * 0.22, 0.13, 0.01]} at={[w * 0.24, deckH + 0.1, -0.018]} color="#7ac9be" emissive="#54afa3" emissiveIntensity={0.55} rotation={[-0.18, 0, 0]} />
    </>;
  }
  if (!pos && /condiments/.test(text)) {
    const deckH = Math.min(0.92, h * 0.88);
    const pumpColors = ['#c94c42', '#d9b24c', '#efe9d8'];
    return <>
      <CounterBase w={w} d={d} h={deckH} woodTex={woodTex} />
      {pumpColors.map((pc, pi) => (
        <group key={pi}>
          <Cyl rTop={0.04} height={0.16} at={[-w * 0.24 + pi * 0.12, deckH + 0.08, 0]} color={pc} roughness={0.36} />
          <Cyl rTop={0.01} height={0.05} at={[-w * 0.24 + pi * 0.12, deckH + 0.18, 0]} color="#d4dcd8" roughness={0.2} metalness={0.8} />
        </group>
      ))}
      <Block size={[0.16, 0.14, 0.14]} at={[w * 0.24, deckH + 0.07, 0]} color="#9ba8a3" roughness={0.3} metalness={0.62} />
    </>;
  }
  if (!pos && /deli|sandwich/.test(text)) {
    const deckH = Math.min(0.92, h * 0.84);
    const panCount = Math.max(2, Math.min(5, Math.round(w / 0.36)));
    const foodColors = ['#9cb878', '#d99e5b', '#cf6b5a', '#e3c76b'];
    return <>
      <CounterBase w={w} d={d} h={deckH} woodTex={woodTex} />
      {Array.from({ length: panCount }, (_, pi) => {
        const px = -w * 0.36 + (pi * w * 0.72) / Math.max(1, panCount - 1);
        return <group key={pi}>
          <Block size={[Math.min(0.28, w / panCount * 0.78), 0.06, d * 0.56]} at={[px, deckH + 0.03, 0]} color="#b4bfbb" roughness={0.3} metalness={0.62} />
          <Block size={[Math.min(0.24, w / panCount * 0.68), 0.045, d * 0.46]} at={[px, deckH + 0.065, 0]} color={foodColors[pi % foodColors.length]} roughness={0.55} />
        </group>;
      })}
      {/* Tempered glass sneeze-guard shield */}
      <Block size={[w - 0.04, 0.28, 0.014]} at={[0, deckH + 0.14, d * 0.38]} color="#dff0f2" opacity={0.28} roughness={0.06} metalness={0.18} />
      <Block size={[w - 0.04, 0.016, d * 0.45]} at={[0, deckH + 0.28, d * 0.16]} color="#dff0f2" opacity={0.28} roughness={0.06} metalness={0.18} />
    </>;
  }

  const deckH = pos ? h : Math.min(0.92, h * 0.86);
  return <>
    <CounterBase w={w} d={d} h={deckH} woodTex={woodTex} />
    {pos ? <>
      {/* Front parcel bag rail + warm toe-kick accent */}
      <Block size={[w * 0.92, 0.028, 0.09]} at={[0, deckH * 0.74, d / 2 + 0.035]} color="#49574e" roughness={0.35} metalness={0.32} />
      <Block size={[w - 0.12, 0.02, 0.01]} at={[0, 0.025, d / 2 - 0.035]} color="#ffe9bc" emissive="#ffd98c" emissiveIntensity={0.35} roughness={0.3} />
      {/* Dual-sided POS terminal (cashier touchscreen + rear customer display) */}
      <Cyl rTop={0.024} rBot={0.042} height={0.11} at={[0, deckH + 0.055, 0]} color="#344643" roughness={0.28} metalness={0.62} />
      <Block size={[Math.min(0.36, w * 0.42), 0.24, 0.032]} at={[0, deckH + 0.23, 0]} color="#253533" roughness={0.28} metalness={0.48} rotation={[-0.14, 0, 0]} />
      <Block size={[Math.min(0.32, w * 0.37), 0.20, 0.008]} at={[0, deckH + 0.23, 0.017]} color="#3a6058" emissive="#23423c" emissiveIntensity={0.32} roughness={0.44} metalness={0.06} rotation={[-0.14, 0, 0]} />
      {/* Cash drawer, flatbed laser scanner, card PIN pad & thermal receipt printer */}
      <Block size={[Math.min(0.34, w * 0.38), 0.06, Math.min(0.28, d * 0.5)]} at={[0, deckH + 0.03, d * 0.1]} color="#3b4744" roughness={0.38} metalness={0.45} />
      <Block size={[0.13, 0.012, 0.12]} at={[-Math.min(0.26, w * 0.24), deckH + 0.008, d * 0.08]} color="#6ad4b6" emissive="#44c49e" emissiveIntensity={0.5} roughness={0.15} />
      <Cyl rTop={0.016} height={0.12} at={[Math.min(0.28, w * 0.26), deckH + 0.06, d * 0.16]} color="#2b3734" roughness={0.3} metalness={0.55} />
      <Block size={[0.075, 0.025, 0.11]} at={[Math.min(0.28, w * 0.26), deckH + 0.125, d * 0.18]} color="#2e3b38" roughness={0.35} rotation={[0.45, 0, 0]} />
      <Block size={[Math.min(0.14, w * 0.16), 0.05, Math.min(0.14, d * 0.24)]} at={[-Math.min(0.42, w * 0.32), deckH + 0.025, 0.04]} color="#3e4b47" roughness={0.38} metalness={0.38} />
    </> : <>
      {/* Stainless prep counter + deep sink basin + spring gooseneck faucet + cutting board */}
      <Block size={[w - 0.02, 0.024, d - 0.02]} at={[0, deckH + 0.012, 0]} color="#c4ceca" roughness={0.28} metalness={0.68} />
      <Block size={[Math.min(0.48, w * 0.32), 0.16, Math.min(0.36, d * 0.56)]} at={[-w * 0.24, deckH + 0.08, 0]} color="#9fb3a7" roughness={0.35} metalness={0.52} />
      <Cyl rTop={0.014} height={0.26} at={[-w * 0.24, deckH + 0.26, -d * 0.18]} color="#b4c2bc" roughness={0.18} metalness={0.86} />
      <Block size={[Math.min(0.38, w * 0.28), 0.032, Math.min(0.28, d * 0.48)]} at={[w * 0.18, deckH + 0.036, 0.02]} color="#cfa977" roughness={0.58} />
    </>}
  </>;
}

function SnackBar({ w, d, h, label, woodTex }: { w: number; d: number; h: number; label?: string; woodTex?: THREE.Texture | null }) {
  const deckH = Math.min(0.92, h * 0.85);
  const text = (label ?? '').toLowerCase();

  if (w <= 0.42 || d <= 0.42 || /ngồi áp tường/.test(text)) {
    // Wall-mounted dining bar ledge w/ steel support brackets & USB outlet pod
    return <>
      <Block size={[w, 0.045, d]} at={[0, deckH, 0]} color={woodTex ? '#e5d6ba' : '#cdbb99'} map={woodTex} roughness={0.5} />
      {[-0.36, 0, 0.36].map((rx, bi) => (
        <Block key={bi} size={[0.04, 0.28, d * 0.72]} at={[w * rx, deckH - 0.16, -d * 0.1]} color="#53605b" roughness={0.32} metalness={0.62} />
      ))}
      <Block size={[0.14, 0.02, 0.06]} at={[0, deckH + 0.032, -d * 0.18]} color="#3a4540" roughness={0.35} metalness={0.5} />
    </>;
  }

  if (/nước sôi|lò vi sóng|trạm nước/.test(text)) {
    // Hot-water boiler + microwave oven + cup-noodle prep caddy
    const mwW = Math.min(0.42, w * 0.34);
    return <>
      <CounterBase w={w} d={d} h={deckH} woodTex={woodTex} />
      <Block size={[Math.min(0.28, w * 0.22), 0.32, Math.min(0.26, d * 0.56)]} at={[-w * 0.24, deckH + 0.16, -d * 0.04]} color="#b4bfbb" roughness={0.24} metalness={0.75} />
      <Cyl rTop={0.015} height={0.08} at={[-w * 0.24, deckH + 0.12, d * 0.24]} color="#2b3632" roughness={0.3} />
      <Block size={[mwW, 0.24, Math.min(0.32, d * 0.62)]} at={[w * 0.2, deckH + 0.12, 0]} color="#424e4a" roughness={0.32} metalness={0.55} />
      <Block size={[mwW * 0.64, 0.16, 0.01]} at={[w * 0.17, deckH + 0.12, Math.min(0.165, d * 0.315)]} color="#f5dc9f" emissive="#e8c26d" emissiveIntensity={0.42} roughness={0.14} />
    </>;
  }

  if (/roller grill|hot dog|nacho/.test(text)) {
    // Roller grill w/ glowing heating rollers & sausages + cheese/chili pump jars
    const grillW = Math.min(0.56, w * 0.44);
    return <>
      <CounterBase w={w} d={d} h={deckH} woodTex={woodTex} />
      <Block size={[grillW, 0.08, d * 0.64]} at={[-w * 0.16, deckH + 0.04, 0]} color="#aeb9b4" roughness={0.28} metalness={0.68} />
      {[-0.08, 0, 0.08].map((rz, ri) => (
        <Cyl key={ri} rTop={0.012} height={grillW * 0.84} at={[-w * 0.16, deckH + 0.09, rz]} rotation={[0, 0, Math.PI / 2]} color="#c9653c" roughness={0.45} />
      ))}
      <Block size={[grillW, 0.2, 0.012]} at={[-w * 0.16, deckH + 0.16, d * 0.31]} color="#dff0f2" opacity={0.26} roughness={0.06} />
      {[-0.1, 0.1].map((rx, pi) => (
        <group key={pi}>
          <Cyl rTop={0.055} height={0.18} at={[w * 0.26 + rx * 0.8, deckH + 0.09, 0]} color={pi === 0 ? '#e3b046' : '#c95242'} roughness={0.38} />
          <Cyl rTop={0.012} height={0.06} at={[w * 0.26 + rx * 0.8, deckH + 0.2, 0]} color="#d0d7d2" roughness={0.2} metalness={0.8} />
        </group>
      ))}
    </>;
  }

  if (/fountain|slush/.test(text)) {
    // Backlit multi-valve soda fountain tower + ice drip tray
    const towerW = Math.min(0.75, w * 0.56);
    const valves = Math.max(4, Math.min(6, Math.round(towerW / 0.11)));
    return <>
      <CounterBase w={w} d={d} h={deckH} woodTex={woodTex} />
      <Block size={[towerW, 0.36, d * 0.58]} at={[0, deckH + 0.18, -d * 0.08]} color="#3e4b48" roughness={0.3} metalness={0.52} />
      <Block size={[towerW * 0.9, 0.14, 0.014]} at={[0, deckH + 0.28, d * 0.21]} color="#7ac9be" emissive="#4eb3a6" emissiveIntensity={0.62} roughness={0.2} />
      <Block size={[towerW, 0.035, d * 0.26]} at={[0, deckH + 0.018, d * 0.3]} color="#9ba8a3" roughness={0.25} metalness={0.75} />
      {Array.from({ length: valves }, (_, vi) => {
        const vx = -towerW * 0.38 + (vi * towerW * 0.76) / Math.max(1, valves - 1);
        return <Cyl key={vi} rTop={0.016} height={0.06} at={[vx, deckH + 0.14, d * 0.24]} color="#252f2c" roughness={0.3} metalness={0.65} />;
      })}
    </>;
  }

  const espressoW = Math.min(0.42, w * 0.24);
  const steamerW = Math.min(0.44, w * 0.26);
  const caddyW = Math.min(0.24, w * 0.16);
  const espressoX = -w * 0.30;
  const steamerX = w * 0.05;
  const caddyX = w * 0.35;
  return <>
    <CounterBase w={w} d={d} h={deckH} woodTex={woodTex} />
    {/* Espresso brewer chassis + drip tray + brew groups + cylindrical cups */}
    <Block size={[espressoW, 0.28, Math.min(0.34, d * 0.56)]} at={[espressoX, deckH + 0.14, -d * 0.06]} color="#495953" roughness={0.3} metalness={0.58} />
    <Block size={[espressoW * 0.84, 0.04, Math.min(0.16, d * 0.26)]} at={[espressoX, deckH + 0.02, d * 0.18]} color="#7f8c86" roughness={0.25} metalness={0.68} />
    {[-0.2, 0.2].map((rx, gi) => (
      <Cyl key={gi} rTop={0.022} height={0.05} at={[espressoX + espressoW * rx, deckH + 0.18, d * 0.14]} color="#2f3935" roughness={0.25} metalness={0.78} />
    ))}
    {[-0.22, 0, 0.22].map((rx, ci) => (
      <Cyl key={ci} rTop={0.026} rBot={0.02} height={0.06} at={[espressoX + espressoW * rx, deckH + 0.31, -d * 0.06]} color="#e8e2d1" roughness={0.42} metalness={0.08} />
    ))}
    {/* Heated hot-food / steamer display case with visible steamed buns */}
    <Block size={[steamerW, 0.05, Math.min(0.34, d * 0.56)]} at={[steamerX, deckH + 0.025, 0]} color="#7c5b43" roughness={0.4} metalness={0.32} />
    <Block size={[steamerW - 0.03, 0.24, Math.min(0.30, d * 0.48)]} at={[steamerX, deckH + 0.17, 0]} color="#f5e3c2" opacity={0.3} roughness={0.06} metalness={0.14} />
    <Block size={[steamerW * 0.72, 0.05, Math.min(0.2, d * 0.32)]} at={[steamerX, deckH + 0.08, 0]} color="#d4764c" emissive="#d87f4a" emissiveIntensity={0.42} roughness={0.42} />
    {[-0.18, 0, 0.18].map((rx, bi) => (
      <SpherePart key={bi} r={0.032} scale={[1, 0.78, 1]} at={[steamerX + steamerW * rx, deckH + 0.14, 0]} color="#f4ebd5" roughness={0.62} />
    ))}
    <Block size={[steamerW, 0.03, Math.min(0.34, d * 0.56)]} at={[steamerX, deckH + 0.305, 0]} color="#685240" roughness={0.38} metalness={0.38} />
    {/* Cup stack & napkin dispenser */}
    <Block size={[caddyW, 0.14, Math.min(0.24, d * 0.42)]} at={[caddyX, deckH + 0.07, 0]} color="#e6decb" roughness={0.52} />
    <Cyl rTop={caddyW * 0.24} rBot={caddyW * 0.21} height={0.14} at={[caddyX, deckH + 0.21, 0]} color="#b96c50" roughness={0.45} metalness={0.1} />
    <Cyl rTop={caddyW * 0.2} rBot={caddyW * 0.18} height={0.12} at={[caddyX + caddyW * 0.25, deckH + 0.2, 0]} color="#53685c" roughness={0.45} metalness={0.1} />
  </>;
}

function CheckoutRack({ w, d, h, productLimit, tiers, showProducts = true }: { w: number; d: number; h: number; productLimit: number; tiers?: ShelfTier[]; showProducts?: boolean }) {
  const frameH = Math.min(1.22, h);
  const shelfYs = [frameH * 0.22, frameH * 0.52, frameH * 0.82];
  return <>
    <Block size={[w, 0.08, d]} at={[0, 0.04, 0]} color="#6e776f" roughness={0.5} metalness={0.32} />
    <Block size={[w - 0.04, frameH - 0.08, 0.03]} at={[0, (frameH + 0.08) / 2, -d / 2 + 0.02]} color="#aeb8ae" roughness={0.65} />
    {[-1, 1].map((side) => (
      <Block key={side} size={[0.025, frameH, d * 0.92]} at={[side * (w / 2 - 0.015), frameH / 2, 0]} color="#7b877f" roughness={0.4} metalness={0.4} />
    ))}
    <Block size={[w, 0.07, 0.032]} at={[0, frameH + 0.03, -d / 2 + 0.02]} color="#b56c3b" roughness={0.42} />
    {shelfYs.map((y, idx) => (
      <group key={idx}>
        <Block size={[w - 0.04, 0.024, d * 0.86]} at={[0, y, 0.01]} color="#ece6d4" roughness={0.48} />
        <Block size={[w - 0.04, 0.042, 0.008]} at={[0, y + 0.02, d * 0.44]} color="#dfeeef" opacity={0.45} roughness={0.1} />
        <Block size={[w - 0.04, 0.02, 0.01]} at={[0, y + 0.008, d * 0.445]} color="#aa7d4e" roughness={0.4} />
      </group>
    ))}
    {showProducts && <ShelfProducts3D w={Math.max(0.2, w - 0.06)} d={Math.max(0.12, d * 0.78)} shelfYs={shelfYs} thickness={0.024} oneSided limit={productLimit} tiers={tiers} />}
  </>;
}

const PRIVACY_DOOR_RE = /wc|toilet|vệ sinh|restroom|kho|cold|office|văn phòng|nhân viên|staff|break|kỹ thuật|rửa|hậu cần|utility|wash|backroom/i;
const BUILTIN_COOLER_RE = /8\s*door\s*cooler|walk-in/i;

function WallHeader({ w, d, fromY, toY, atZ = 0 }: { w: number; d: number; fromY: number; toY: number; atZ?: number }) {
  const span = toY - fromY;
  if (span <= 0.05) return null;
  const bodyH = Math.max(0.02, span - 0.045);
  return <>
    <Block size={[w, bodyH, d]} at={[0, fromY + bodyH / 2, atZ]} color="#d5d1c5" roughness={0.82} />
    <Block size={[w + 0.012, 0.045, d + 0.012]} at={[0, toY - 0.022, atZ]} color="#91978c" roughness={0.5} metalness={0.18} />
  </>;
}

function Entrance({ w, d, h, label, wallHeight }: { w: number; d: number; h: number; label?: string; wallHeight?: number }) {
  const isPrivacyDoor = Boolean(label && PRIVACY_DOOR_RE.test(label));
  if (isPrivacyDoor) {
    const isCold = /kho|cold/i.test(label || '');
    const leafColor = isCold ? '#c7d2d9' : '#d6cbb8';
    const frameColor = isCold ? '#5e707a' : '#574a3e';
    const handleColor = '#cfd6d2';
    return <>
      {/* Threshold sill */}
      <Block size={[w, 0.022, d]} at={[0, 0.011, 0]} color="#8b8e8a" roughness={0.45} metalness={0.35} />
      {/* Door jambs & header frame */}
      {[-1, 1].map(side => (
        <Block key={side} size={[0.056, h, Math.max(0.08, d * 0.9)]} at={[side * (w / 2 - 0.028), h / 2, 0]} color={frameColor} roughness={0.5} metalness={0.18} />
      ))}
      <Block size={[w, 0.075, Math.max(0.085, d * 0.92)]} at={[0, h - 0.0375, 0]} color={frameColor} roughness={0.5} metalness={0.18} />
      {/* Solid opaque door leaf */}
      <Block size={[Math.max(0.24, w - 0.112), Math.max(0.24, h - 0.09), 0.048]} at={[0, (h - 0.05) / 2 + 0.015, 0]} color={leafColor} roughness={0.58} metalness={isCold ? 0.25 : 0.06} />
      {/* Lower stainless kickplate */}
      <Block size={[Math.max(0.22, w - 0.14), Math.min(0.28, h * 0.14), 0.054]} at={[0, 0.16, 0]} color="#adb5b8" roughness={0.32} metalness={0.68} />
      {/* Lever handles on both sides */}
      {[-1, 1].map(side => (
        <group key={side} position={[w / 2 - 0.16, Math.min(1.05, h * 0.48), side * 0.035]}>
          <Block size={[0.045, 0.065, 0.012]} at={[0, 0, 0]} color={handleColor} roughness={0.25} metalness={0.82} />
          <Block size={[0.11, 0.018, 0.018]} at={[-0.045, 0, side * 0.014]} color={handleColor} roughness={0.22} metalness={0.85} />
        </group>
      ))}
      {wallHeight && <WallHeader w={w} d={d} fromY={h} toY={wallHeight} />}
    </>;
  }
  return <>
    <Block size={[w, 0.025, d]} at={[0, 0.014, 0]} color="#9fb3ae" roughness={0.34} metalness={0.5} />
    {/* Charcoal-sage entrance floor welcome mat */}
    <Block size={[Math.max(0.65, w - 0.12), 0.008, Math.max(0.42, d * 1.1)]} at={[0, 0.004, d * 0.45]} color="#404a43" roughness={0.94} metalness={0.04} />
    <Block size={[Math.max(0.68, w - 0.08), 0.005, Math.max(0.46, d * 1.15)]} at={[0, 0.0025, d * 0.45]} color="#2c332e" roughness={0.72} metalness={0.18} />
    {[-1, 1].map(side => <Block key={side} size={[0.052, h, 0.056]} at={[side * (w / 2 - 0.026), h / 2, 0]} color="#5f7c78" roughness={0.3} metalness={0.6} />)}
    <Block size={[w, 0.08, 0.07]} at={[0, h - 0.04, 0]} color="#4e6965" roughness={0.3} metalness={0.62} />
    {/* Overhead automatic motion sensor + center mullion + safety modesty stripe */}
    <Block size={[0.18, 0.042, 0.088]} at={[0, h - 0.03, 0.045]} color="#29312e" roughness={0.3} metalness={0.45} />
    <Block size={[0.03, 0.012, 0.014]} at={[0, h - 0.03, 0.09]} color="#4fc975" emissive="#45c86d" emissiveIntensity={0.85} />
    <Block size={[Math.max(0.2, w - 0.1), Math.max(0.2, h - 0.1), 0.014]} at={[0, (h - 0.04) / 2, 0]} color="#cfe4e6" opacity={0.22} roughness={0.06} metalness={0.2} />
    <Block size={[Math.max(0.18, w - 0.12), 0.09, 0.016]} at={[0, Math.min(1.05, h * 0.45), 0]} color="#eef3ef" opacity={0.4} roughness={0.35} />
    <Block size={[0.022, Math.max(0.2, h - 0.1), 0.022]} at={[0, (h - 0.04) / 2, 0]} color="#78918d" roughness={0.3} metalness={0.55} />
    {[-0.08, 0.08].map((rx, idx) => (
      <Cyl key={idx} rTop={0.014} height={0.48} at={[w * rx, Math.min(1.05, h * 0.48), d * 0.35]} color="#d0d7d2" roughness={0.18} metalness={0.85} />
    ))}
  </>;
}

const CHAIR_GLB_COLORS = { cushin: '#7f9688', cushion: '#7f9688', wood_dark: '#8d7452' };
const COUCH_GLB_COLORS = { couch_blue: '#6f8779', black: '#424b46' };
const TABLE_ROUND_GLB_COLORS = { wood: '#cbb692' };

export interface FixtureProductSpec {
  w: number;
  d: number;
  shelfYs: number[];
  thickness: number;
  oneSided: boolean;
  dividerCount: number;
  offsetZ: number;
  tiers?: ShelfTier[];
  cx: number;
  cz: number;
  yaw: number;
}

const NON_PRODUCT_FIXTURES = new Set([
  'food-counter',
  'snack-bar',
  'freezer',
  'locker',
  'seating',
  'chair',
  'bakery-case',
  'atm',
  'basket-stand',
  'stairs',
  'partition',
  'column',
]);

const NON_SHELVING_FIXTURES = new Set([
  ...NON_PRODUCT_FIXTURES,
  'checkout-rack',
  'fridge',
  'locked-cabinet',
  'promo-island',
]);

export interface FloorPriceTagInstance {
  at: Triple;
  yaw: number;
  tagH: number;
  color: string;
}

/** Collect all non-selected shelving price tags on a floor for single-draw-call instancing. */
export function buildFloorPriceTags(
  obstacles: Obstacle[],
  outline: Pt[],
  allObstacles: Obstacle[] = obstacles,
  excludeId?: string | null,
): FloorPriceTagInstance[] {
  const tags: FloorPriceTagInstance[] = [];
  for (const o of obstacles) {
    if (excludeId && o.id === excludeId) continue;
    if (o.polygon && o.polygon.length >= 3) continue;
    if (o.type === 'entrance' || (o.type === 'pos' && !o.fixture)) continue;
    if (o.fixture && NON_SHELVING_FIXTURES.has(o.fixture)) continue;

    const effectiveTiers = o.tiers?.length ? o.tiers : analyzeObstacleCraved(o).tiers;
    const bodyRot = fixtureBodyRotation(o, outline, allObstacles);
    const swapAxes = Math.round(Math.abs(bodyRot / (Math.PI / 2))) % 2 === 1;
    const w = swapAxes ? o.h : o.w;
    const d = swapAxes ? o.w : o.h;
    const h = Math.max(0.03, o.elev);
    const cx = o.x + o.w / 2;
    const cz = o.y + o.h / 2;
    const yaw = -((o.angle || 0) * Math.PI) / 180 + bodyRot;
    const cos = Math.cos(yaw);
    const sin = Math.sin(yaw);

    const oneSided = o.fixture === 'endcap' || o.fixture === 'wall-shelf';
    const levels = Math.max(2, Math.min(6, effectiveTiers?.length ? effectiveTiers.length + 1 : Math.round(h / 0.4) + 1));
    const baseHeight = Math.min(0.12, h * 0.14);
    const thickness = Math.min(0.035, h * 0.035);
    const tagH = Math.max(0.012, thickness * 0.5);
    const sides = oneSided ? [1] : [-1, 1];
    const tagCount = Math.max(2, Math.min(8, Math.floor(w / 0.24)));

    for (let i = 0; i < levels; i++) {
      const y = baseHeight + thickness / 2 + (h - baseHeight - thickness) * i / (levels - 1);
      for (const side of sides) {
        const lz = side * (d / 2 + 0.009);
        for (let ti = 0; ti < tagCount; ti++) {
          const lx = -w * 0.4 + ((ti + 0.5) * w * 0.8) / tagCount;
          tags.push({
            at: [cx + lx * cos + lz * sin, y, cz - lx * sin + lz * cos],
            yaw,
            tagH,
            color: (ti + i) % 3 === 1 ? '#f1cf5a' : '#f7f5ee',
          });
        }
      }
    }
  }
  return tags;
}

export const FloorShelfPriceTags3D = memo(function FloorShelfPriceTags3D({ tags }: { tags: FloorPriceTagInstance[] }) {
  const ref = useRef<THREE.InstancedMesh>(null);
  const material = useMemo(() => getSharedStandardMaterial({ color: '#ffffff', roughness: 0.46 }), []);

  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh || !tags.length) return;
    const item = new THREE.Object3D();
    const color = new THREE.Color();
    tags.forEach((tag, idx) => {
      item.position.set(tag.at[0], tag.at[1], tag.at[2]);
      item.rotation.set(0, tag.yaw, 0);
      item.scale.set(0.048, tag.tagH, 0.004);
      item.updateMatrix();
      mesh.setMatrixAt(idx, item.matrix);
      mesh.setColorAt(idx, color.set(tag.color));
    });
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    mesh.computeBoundingSphere();
  }, [tags]);

  if (!tags.length) return null;
  return <instancedMesh ref={ref} args={[UNIT_BOX, material, tags.length]} castShadow={false} receiveShadow={false} />;
});

/** Extract the shelf/cabinet geometry specification used to batch a fixture's merchandise at floor level. */
export function getFixtureProductSpec(
  o: Obstacle,
  outline: Pt[],
  obstacles?: Obstacle[],
): FixtureProductSpec | null {
  if (o.polygon && o.polygon.length >= 3) return null;
  if (o.type === 'entrance' || o.type === 'pos') return null;
  if (o.fixture && NON_PRODUCT_FIXTURES.has(o.fixture)) return null;

  const effectiveTiers = o.tiers?.length ? o.tiers : analyzeObstacleCraved(o).tiers;
  const bodyRot = fixtureBodyRotation(o, outline, obstacles);
  const swapAxes = Math.round(Math.abs(bodyRot / (Math.PI / 2))) % 2 === 1;
  const w = swapAxes ? o.h : o.w;
  const d = swapAxes ? o.w : o.h;
  const h = Math.max(0.03, o.elev);
  const cx = o.x + o.w / 2;
  const cz = o.y + o.h / 2;
  const yaw = -((o.angle || 0) * Math.PI) / 180 + bodyRot;

  if (o.fixture === 'checkout-rack') {
    const frameH = Math.min(1.22, h);
    return {
      w: Math.max(0.2, w - 0.06),
      d: Math.max(0.12, d * 0.78),
      shelfYs: [frameH * 0.22, frameH * 0.52, frameH * 0.82],
      thickness: 0.024,
      oneSided: true,
      dividerCount: 0,
      offsetZ: 0,
      tiers: effectiveTiers,
      cx,
      cz,
      yaw,
    };
  }

  if (o.fixture === 'fridge') {
    const capHeight = Math.min(0.12, h * 0.2);
    const bodyHeight = h - capHeight;
    if (bodyHeight <= 0.45 || d <= 0.25) return null;
    const shelfCount = Math.max(2, Math.min(6, effectiveTiers?.length ? effectiveTiers.length + 1 : 5));
    const shelfStart = Math.max(0.16, bodyHeight * 0.14);
    const shelfYs = Array.from({ length: shelfCount }, (_, i) => shelfStart + (bodyHeight - shelfStart - 0.04) * i / (shelfCount - 1));
    return {
      w: Math.max(0.2, w - 0.1),
      d: Math.max(0.15, d * 0.4),
      shelfYs,
      thickness: 0.02,
      oneSided: true,
      dividerCount: 0,
      offsetZ: d * 0.14,
      tiers: effectiveTiers,
      cx,
      cz,
      yaw,
    };
  }

  if (o.fixture === 'locked-cabinet') {
    const frame = 0.038;
    const levels = Math.max(2, Math.min(6, effectiveTiers?.length ? effectiveTiers.length + 1 : 5));
    const baseHeight = Math.min(0.18, h * 0.12);
    const shelfYs = Array.from({ length: levels }, (_, i) => baseHeight + frame / 2 + (h - baseHeight - frame) * i / (levels - 1));
    return {
      w: Math.max(0.2, w - 0.08),
      d: Math.max(0.15, d - 0.08),
      shelfYs,
      thickness: 0.025,
      oneSided: true,
      dividerCount: 0,
      offsetZ: 0,
      tiers: effectiveTiers,
      cx,
      cz,
      yaw,
    };
  }

  if (o.fixture === 'promo-island') {
    const baseH = Math.min(0.45, h * 0.42);
    const midH = Math.max(0.25, h * 0.35);
    return {
      w: w * 0.72,
      d: d * 0.72,
      shelfYs: [baseH, baseH + midH * 0.85, h],
      thickness: 0.03,
      oneSided: false,
      dividerCount: 0,
      offsetZ: 0,
      tiers: effectiveTiers,
      cx,
      cz,
      yaw,
    };
  }

  // Shelving ('endcap', 'wall-shelf', gondola, etc.)
  const oneSided = o.fixture === 'endcap' || o.fixture === 'wall-shelf';
  const levels = Math.max(2, Math.min(6, effectiveTiers?.length ? effectiveTiers.length + 1 : Math.round(h / 0.4) + 1));
  const baseHeight = Math.min(0.12, h * 0.14);
  const thickness = Math.min(0.035, h * 0.035);
  const shelfYs = Array.from({ length: levels }, (_, i) => baseHeight + thickness / 2 + (h - baseHeight - thickness) * i / (levels - 1));
  const dividerCount = w >= 1.4 ? Math.max(1, Math.min(4, Math.floor(w / 0.9) - 1)) : 0;
  return {
    w,
    d,
    shelfYs,
    thickness,
    oneSided,
    dividerCount,
    offsetZ: 0,
    tiers: effectiveTiers,
    cx,
    cz,
    yaw,
  };
}

export const Fixture3D = memo(function Fixture3D({ obstacle: o, selected, onSelect, outline, obstacles, wallHeight, stairDirection = 'up', openBelow = false, hideDownSteps = false, lowerDrop, upRise, productLimit = Number.POSITIVE_INFINITY, showProducts = true, showPriceTags = true, woodTex, shadowTex }: {
  obstacle: Obstacle; selected: boolean; onSelect: (s: Selection) => void; outline: Pt[]; obstacles?: Obstacle[]; wallHeight?: number; stairDirection?: 'up' | 'down' | 'both'; openBelow?: boolean; hideDownSteps?: boolean; lowerDrop?: number; upRise?: number; productLimit?: number; showProducts?: boolean; showPriceTags?: boolean; woodTex?: THREE.Texture | null; shadowTex?: THREE.Texture | null;
}) {
  const click = (event: ThreeEvent<MouseEvent>) => {
    if (event.delta > 5) return;
    event.stopPropagation(); onSelect({ kind: 'obs', id: o.id });
  };
  const effectiveTiers = useMemo(() => (o.tiers?.length ? o.tiers : analyzeObstacleCraved(o).tiers), [o]);
  const bodyRot = o.polygon?.length || o.fixture === 'stairs' ? 0 : fixtureBodyRotation(o, outline, obstacles);
  const swapAxes = !o.polygon?.length && o.fixture !== 'column' && o.fixture !== 'partition' && o.fixture !== 'stairs' && Math.round(Math.abs(bodyRot / (Math.PI / 2))) % 2 === 1;
  const w = swapAxes ? o.h : o.w, d = swapAxes ? o.w : o.h, h = Math.max(0.03, o.elev);
  const isWaitingBench = o.fixture === 'seating' && (h <= 0.56 || /ghế chờ|waiting|bench/i.test(o.label ?? ''));
  const isRoundSeatingTable = o.fixture === 'seating' && !isWaitingBench && Math.min(w, d) >= 0.72 && Math.abs(w - d) <= 0.16 && /tròn|round/i.test(o.label ?? '');
  const isCafeChair = o.fixture === 'chair' && Math.max(w, d) > 0.44;
  const staticGlbUrl = isCafeChair
    ? '/models/chair.glb'
    : isWaitingBench
      ? '/models/couch.glb'
      : isRoundSeatingTable
        ? '/models/table-round.glb'
        : null;
  const staticGlb = useStaticGlb(staticGlbUrl);
  const polyGeo = useMemo(() => {
    if (!o.polygon || o.polygon.length < 3) return null;
    const shape = new THREE.Shape();
    o.polygon.forEach(([px, py], idx) => {
      const sx = px - o.w / 2;
      const sy = -(py - o.h / 2);
      if (idx === 0) shape.moveTo(sx, sy);
      else shape.lineTo(sx, sy);
    });
    shape.closePath();
    const geom = new THREE.ExtrudeGeometry(shape, { depth: h, bevelEnabled: false });
    geom.rotateX(-Math.PI / 2);
    return geom;
  }, [o.polygon, o.w, o.h, h]);
  let body: ReactNode;
  if (polyGeo) {
    body = (
      <mesh geometry={polyGeo} castShadow receiveShadow>
        <meshStandardMaterial color={o.type === 'pos' ? '#c8b28e' : '#e6e2d6'} roughness={0.72} metalness={0.04} />
      </mesh>
    );
  } else if (o.type === 'entrance') body = <Entrance w={w} d={d} h={h} label={o.label} wallHeight={wallHeight} />;
  else if ((o.type === 'pos' && !o.fixture) || o.fixture === 'food-counter') body = <>
    <Counter w={w} d={d} h={h} pos={o.type === 'pos' && !o.fixture} label={o.label} woodTex={woodTex} />
    {o.type === 'pos' && !o.fixture && (
      <group>
        {/* Checkout customer queue floor marker decal in front of counter (+z aisle side) */}
        <Block size={[Math.min(0.68, w * 0.54), 0.004, 0.045]} at={[0, 0.005, d / 2 + 0.34]} color="#537263" roughness={0.62} />
        <Block size={[Math.min(0.56, w * 0.44), 0.004, 0.032]} at={[0, 0.005, d / 2 + 0.68]} color="#7f9b8c" roughness={0.62} />
      </group>
    )}
  </>;
  else if (o.fixture === 'snack-bar') body = <>
    <SnackBar w={w} d={d} h={h} label={o.label} woodTex={woodTex} />
    {/* Framed menu board on rear aluminum risers */}
    {w >= 0.8 && (
      <group>
        {[-1, 1].map(side => (
          <Cyl key={side} rTop={0.012} rBot={0.014} height={0.56} at={[side * Math.min(0.32, w * 0.24), h + 0.28, -d / 2 + 0.03]} color="#6b7770" roughness={0.3} metalness={0.68} />
        ))}
        <Block size={[Math.min(0.92, w * 0.7), 0.34, 0.026]} at={[0, h + 0.54, -d / 2 + 0.03]} color="#2f3a35" roughness={0.42} metalness={0.3} />
        <Block size={[Math.min(0.86, w * 0.65), 0.28, 0.008]} at={[0, h + 0.54, -d / 2 + 0.044]} color="#f4efe0" emissive="#fff3d6" emissiveIntensity={0.45} roughness={0.35} />
        <Block size={[Math.min(0.74, w * 0.54), 0.038, 0.004]} at={[0, h + 0.62, -d / 2 + 0.049]} color="#526a5c" roughness={0.5} />
      </group>
    )}
  </>;
  else if (o.fixture === 'checkout-rack') body = <CheckoutRack w={w} d={d} h={h} productLimit={productLimit} tiers={effectiveTiers} showProducts={showProducts} />;
  else if (o.fixture === 'endcap') body = <>
    <Shelving w={w} d={d} h={h} oneSided endcap productLimit={productLimit} tiers={effectiveTiers} showProducts={showProducts} showPriceTags={showPriceTags} />
    <Block size={[w + 0.03, 0.11, 0.042]} at={[0, h + 0.055, -d / 2 + 0.03]} color="#bc7343" roughness={0.38} />
    <Block size={[w - 0.04, 0.068, 0.012]} at={[0, h + 0.055, -d / 2 + 0.052]} color="#f6efe0" emissive="#fff0cc" emissiveIntensity={0.35} roughness={0.3} />
  </>;
  else if (o.fixture === 'fridge' || o.fixture === 'freezer') body = <>
    <Cabinet w={w} d={d} h={h} freezer={o.fixture === 'freezer'} label={o.label} productLimit={productLimit} tiers={effectiveTiers} showProducts={showProducts} />
    {o.fixture === 'fridge' && wallHeight && BUILTIN_COOLER_RE.test(o.label || '') && (
      <WallHeader w={w} d={0.16} fromY={h} toY={wallHeight} atZ={d / 2 - 0.08} />
    )}
  </>;
  else if (o.fixture === 'locked-cabinet') body = <LockedCabinet w={w} d={d} h={h} productLimit={productLimit} tiers={effectiveTiers} showProducts={showProducts} />;
  else if (o.fixture === 'promo-island') body = <PromoIsland w={w} d={d} h={h} productLimit={productLimit} tiers={effectiveTiers} woodTex={woodTex} showProducts={showProducts} />;
  else if (o.fixture === 'locker') body = <LockerBank w={w} d={d} h={h} />;
  else if (o.fixture === 'seating') {
    const isBench = isWaitingBench;
    const isRoundTable = isRoundSeatingTable;
    if (isBench) {
      const seatY = Math.min(0.42, h * 0.78);
      if (staticGlb) {
        body = (
          <StaticGlbModel3D
            glb={staticGlb}
            targetSize={[w, Math.max(0.84, seatY / 0.48), d]}
            materialColors={COUCH_GLB_COLORS}
            selected={selected}
          />
        );
      } else {
        const backH = Math.max(0.18, h - seatY + 0.12);
        body = <>
          <Block size={[w - 0.04, 0.055, d * 0.82]} at={[0, seatY, d * 0.04]} color="#7f9688" roughness={0.68} />
          <Block size={[w, 0.035, d * 0.86]} at={[0, seatY - 0.042, d * 0.04]} color={woodTex ? '#d8c5a2' : '#baa581'} map={woodTex} roughness={0.55} />
          <Block size={[w - 0.04, backH, 0.05]} at={[0, seatY + backH / 2 - 0.02, -d * 0.36]} color="#6f8779" roughness={0.68} />
          {[-1, 1].map(sx => [-1, 1].map(sz => (
            <Cyl key={`${sx}_${sz}`} rTop={0.018} rBot={0.014} height={Math.max(0.08, seatY - 0.06)} at={[sx * (w * 0.42), (seatY - 0.06) / 2, sz * d * 0.3]} color="#4e5953" roughness={0.34} metalness={0.62} />
          )))}
        </>;
      }
    } else if (isRoundTable) {
      if (staticGlb) {
        const diam = Math.min(w, d) * 0.92;
        body = (
          <StaticGlbModel3D
            glb={staticGlb}
            targetSize={[diam, h, diam]}
            materialColors={TABLE_ROUND_GLB_COLORS}
            selected={selected}
          />
        );
      } else {
        const topR = Math.min(w, d) * 0.45;
        body = <>
          <Cyl rTop={topR} rBot={topR} height={0.042} at={[0, h - 0.021, 0]} color="#decba8" roughness={0.52} />
          <Cyl rTop={0.032} rBot={0.038} height={h - 0.042} at={[0, (h - 0.042) / 2, 0]} color="#55625b" roughness={0.32} metalness={0.62} />
          <Cyl rTop={topR * 0.48} height={0.024} at={[0, 0.012, 0]} color="#49544e" roughness={0.36} metalness={0.58} />
        </>;
      }
    } else {
      const topH = Math.min(0.052, h * 0.22);
      const tableDepth = d * 0.9;
      body = <>
        <Block size={[w, topH, tableDepth]} at={[0, h - topH / 2, 0]} color={woodTex ? '#e5d6ba' : '#cdbb99'} map={woodTex} roughness={0.54} />
        {[-1, 1].map(side => (
          <group key={side}>
            <Cyl rTop={0.024} rBot={0.028} height={h - topH} at={[side * w * 0.38, (h - topH) / 2, 0]} color="#65736b" roughness={0.34} metalness={0.58} />
            <Block size={[0.06, 0.022, tableDepth * 0.68]} at={[side * w * 0.38, 0.011, 0]} color="#4a554f" roughness={0.38} metalness={0.58} />
          </group>
        ))}
      </>;
    }
  }
  else if (o.fixture === 'chair') {
    const isBarStool = !isCafeChair;
    const seatY = isBarStool ? Math.min(0.44, h * 0.78) : Math.max(0.45, Math.min(0.47, h * 0.84));
    const backH = Math.max(0.46, h * 0.86);
    if (!isBarStool && staticGlb) {
      body = (
        <StaticGlbModel3D
          glb={staticGlb}
          targetSize={[w * 0.92, Math.max(0.86, seatY / 0.517), d * 0.92]}
          materialColors={CHAIR_GLB_COLORS}
          selected={selected}
        />
      );
    } else {
      body = isBarStool ? <>
        <Cyl rTop={w * 0.42} height={0.05} at={[0, seatY, 0]} color="#c9b28a" roughness={0.62} />
        <Cyl rTop={w * 0.36} height={0.02} at={[0, seatY + 0.032, 0]} color="#7f9688" roughness={0.68} />
        <Cyl rTop={0.024} height={seatY} at={[0, seatY / 2, 0]} color="#5c6862" roughness={0.34} metalness={0.6} />
        <Cyl rTop={w * 0.32} rBot={w * 0.32} height={0.012} at={[0, seatY * 0.36, 0]} color="#68756e" roughness={0.3} metalness={0.72} />
        <Cyl rTop={w * 0.3} height={0.02} at={[0, 0.01, 0]} color="#4c5752" roughness={0.36} metalness={0.6} />
      </> : <>
        <Block size={[w * 0.86, 0.048, d * 0.82]} at={[0, seatY, d * 0.04]} color="#c9b28a" roughness={0.58} />
        <Block size={[w * 0.78, 0.028, d * 0.74]} at={[0, seatY + 0.035, d * 0.04]} color="#7f9688" roughness={0.68} />
        {[-1, 1].map((sx) => (
          <Cyl key={`up-${sx}`} rTop={0.016} rBot={0.016} height={backH} at={[sx * w * 0.35, seatY + backH / 2, -d * 0.34]} color="#535d58" roughness={0.35} metalness={0.58} />
        ))}
        <Block size={[w * 0.86, backH * 0.64, 0.044]} at={[0, seatY + backH * 0.66, -d * 0.35]} color="#9d8562" roughness={0.58} />
        <Block size={[w * 0.74, backH * 0.48, 0.018]} at={[0, seatY + backH * 0.67, -d * 0.322]} color="#7f9688" roughness={0.68} />
        {[-1, 1].map(sx => [-1, 1].map(sz => (
          <Cyl key={`${sx}_${sz}`} rTop={0.018} rBot={0.013} height={seatY} at={[sx * w * 0.34, seatY / 2, sz * d * 0.3]} color="#5c6862" roughness={0.35} metalness={0.55} />
        )))}
      </>;
    }
  } else if (o.fixture === 'bakery-case') {
    const baseH = h * 0.42;
    const glassH = Math.max(0.25, h - baseH);
    const pastryCount = Math.max(2, Math.min(5, Math.round(w / 0.25)));
    const archR = Math.max(0.08, (d - 0.04) * 0.48);
    body = <>
      <Block size={[w, baseH, d]} at={[0, baseH / 2, 0]} color="#8f724d" map={woodTex} roughness={0.58} />
      <Block size={[w + 0.016, 0.024, d + 0.016]} at={[0, baseH + 0.012, 0]} color="#d7c29f" map={woodTex} roughness={0.44} />
      <Block size={[w - 0.04, glassH * 0.62, d - 0.04]} at={[0, baseH + glassH * 0.31, 0]} color="#f5e6c8" opacity={0.26} roughness={0.05} metalness={0.18} />
      {/* Curved display sneeze-guard glass dome */}
      <mesh position={[0, baseH + glassH * 0.62, 0]} rotation={[0, 0, Math.PI / 2]} raycast={() => {}}>
        <cylinderGeometry args={[archR, archR, w - 0.04, 18, 1, false, 0, Math.PI]} />
        <meshStandardMaterial color="#f5e6c8" transparent opacity={0.28} roughness={0.05} metalness={0.22} />
      </mesh>
      <Block size={[w - 0.08, 0.014, 0.025]} at={[0, h - 0.045, d * 0.25]} color="#fff2d2" emissive="#ffe19e" emissiveIntensity={1.1} />
      <Block size={[w - 0.06, 0.024, d - 0.08]} at={[0, baseH + glassH * 0.44, 0]} color="#e6c88a" roughness={0.42} />
      {Array.from({ length: pastryCount }, (_, pi) => {
        const px = -w * 0.36 + (pi * w * 0.72) / Math.max(1, pastryCount - 1);
        return <group key={pi}>
          <SpherePart r={0.048} scale={[1.25, 0.62, 0.85]} at={[px, baseH + 0.052, 0]} color="#d68d3a" roughness={0.56} />
          <Cyl rTop={0.024} rBot={0.024} height={Math.min(0.14, d * 0.45)} at={[px, baseH + glassH * 0.44 + 0.028, 0]} rotation={[Math.PI / 2, 0, 0.3]} color="#c97a2d" roughness={0.6} />
          <Cyl rTop={0.042} rBot={0.046} height={0.04} at={[px, baseH + glassH * 0.44 + 0.032, d * 0.14]} color="#e6b65e" roughness={0.5} />
        </group>;
      })}
      <Block size={[w, 0.028, d * 0.48]} at={[0, h - 0.014, -d * 0.24]} color="#765c3b" roughness={0.4} metalness={0.22} />
    </>;
  } else if (o.fixture === 'atm') body = <>
    <Block size={[w, h, d]} at={[0, h / 2, 0]} color="#687b78" roughness={0.38} metalness={0.48} />
    <Block size={[w * 0.78, 0.12, d * 0.92]} at={[0, h + 0.06, 0]} color="#3e5957" roughness={0.32} metalness={0.45} />
    <Block size={[w * 0.64, 0.05, 0.02]} at={[0, h + 0.06, d * 0.46]} color="#9cdcd5" emissive="#63c7bd" emissiveIntensity={0.68} roughness={0.2} />
    <Block size={[w * 0.76, h * 0.28, 0.025]} at={[0, h * 0.74, d / 2 - 0.008]} color="#2b3836" roughness={0.35} />
    <Block size={[w * 0.68, h * 0.22, 0.012]} at={[0, h * 0.74, d / 2 + 0.004]} color="#7bc9c1" emissive="#4eb3a8" emissiveIntensity={0.68} roughness={0.14} metalness={0.2} />
    <Block size={[w * 0.78, 0.06, 0.14]} at={[0, h * 0.54, d / 2 + 0.04]} color="#495755" roughness={0.32} metalness={0.55} />
    <Block size={[w * 0.46, 0.012, 0.08]} at={[-w * 0.08, h * 0.575, d / 2 + 0.045]} color="#b4c0bc" roughness={0.25} metalness={0.65} />
    <Block size={[0.045, 0.016, 0.02]} at={[w * 0.24, h * 0.61, d / 2 + 0.015]} color="#4fc975" emissive="#45c86d" emissiveIntensity={0.78} roughness={0.2} />
    <Block size={[w * 0.44, 0.035, 0.022]} at={[0, h * 0.43, d / 2 + 0.006]} color="#2e3b38" roughness={0.35} />
  </>;
  else if (o.fixture === 'basket-stand') {
    const isTrolleyBay = o.label?.toLowerCase().includes('xe đẩy') || Math.max(w, d) >= 1.5;
    if (isTrolleyBay) {
      const alongX = w >= d;
      const bayLen = alongX ? w : d;
      const bayWid = alongX ? d : w;
      const cartCount = Math.max(2, Math.min(6, Math.floor(bayLen / 0.55)));
      const cartW = Math.min(0.62, bayWid * 0.62);
      const cartL = 0.88;
      const step = (bayLen - cartL * 0.7) / Math.max(1, cartCount - 1);
      body = <group rotation={[0, alongX ? 0 : Math.PI / 2, 0]}>
        {/* Floor bay mat & side chrome guide rail */}
        <Block size={[bayLen * 0.96, 0.016, bayWid * 0.92]} at={[0, 0.008, 0]} color="#cfd4cb" roughness={0.78} />
        <Block size={[bayLen * 0.94, 0.035, 0.035]} at={[0, 0.42, -bayWid * 0.42]} color="#7f8b84" roughness={0.32} metalness={0.68} />
        {[-0.44, 0.44].map((sx) => (
          <Cyl key={`post-${sx}`} rTop={0.022} height={0.44} at={[sx * bayLen, 0.22, -bayWid * 0.42]} color="#5e6962" roughness={0.32} metalness={0.7} />
        ))}
        {Array.from({ length: cartCount }, (_, ci) => {
          const cx = -bayLen * 0.34 + ci * step * 0.72;
          return (
            <group key={`cart-${ci}`} position={[cx, 0, 0]}>
              {/* 4 caster wheels */}
              {[-1, 1].map((wx) => [-1, 1].map((wz) => (
                <Cyl key={`w-${wx}-${wz}`} rTop={0.042} height={0.032} at={[wx * 0.32, 0.042, wz * (cartW * 0.38)]} rotation={[Math.PI / 2, 0, 0]} color="#2c3330" roughness={0.68} metalness={0.25} />
              )))}
              {/* Lower tubular chassis */}
              <Block size={[cartL * 0.86, 0.028, cartW * 0.84]} at={[0, 0.12, 0]} color="#9ba6a0" roughness={0.28} metalness={0.76} />
              {/* Upright rear frame */}
              {[-1, 1].map((sz) => (
                <Block key={`leg-${sz}`} size={[0.028, 0.82, 0.028]} at={[-cartL * 0.38, 0.53, sz * (cartW * 0.4)]} color="#9ba6a0" roughness={0.26} metalness={0.78} />
              ))}
              {/* Wire-mesh basket body */}
              <Block size={[cartL * 0.84, 0.36, cartW * 0.88]} at={[0.04, 0.64, 0]} color="#aeb8b2" opacity={0.58} roughness={0.25} metalness={0.75} />
              <Block size={[cartL * 0.88, 0.026, cartW * 0.92]} at={[0.04, 0.82, 0]} color="#7f8b84" roughness={0.28} metalness={0.75} />
              {/* Push handle bar (GO! red-coral) */}
              <Cyl rTop={0.02} height={cartW * 0.92} at={[-cartL * 0.42, 0.94, 0]} rotation={[Math.PI / 2, 0, 0]} color="#c44d34" roughness={0.36} metalness={0.18} />
            </group>
          );
        })}
      </group>;
    } else {
      body = <>
        <Block size={[w * 0.9, 0.05, d * 0.9]} at={[0, 0.045, 0]} color="#5d6861" roughness={0.42} metalness={0.52} />
        {[-1, 1].map(cx => [-1, 1].map(cz => (
          <Cyl key={`${cx}_${cz}`} rTop={0.025} height={0.04} at={[cx * w * 0.36, 0.02, cz * d * 0.36]} color="#3b433e" roughness={0.65} metalness={0.3} />
        )))}
        {[0, 1, 2, 3].map((bIdx) => (
          <group key={bIdx}>
            <Block size={[w * 0.76, 0.1, d * 0.74]} at={[0, 0.13 + bIdx * 0.115, 0]} color={bIdx % 2 ? '#6f8e75' : '#8aa38c'} roughness={0.46} metalness={0.22} />
            <Block size={[w * 0.8, 0.014, d * 0.78]} at={[0, 0.18 + bIdx * 0.115, 0]} color="#4e6352" roughness={0.4} />
          </group>
        ))}
        <Cyl rTop={0.014} height={Math.min(0.46, h * 0.46)} at={[0, h - 0.22, -d * 0.36]} color="#4e5952" roughness={0.28} metalness={0.72} />
        <Block size={[w * 0.62, 0.11, 0.016]} at={[0, h + 0.04, -d * 0.36]} color="#5e7863" roughness={0.4} />
      </>;
    }
  }
  else if (o.fixture === 'stairs') {
    const alongX = w >= d;
    const runLen = alongX ? w : d;
    const stairWidth = alongX ? d : w;
    const stairHeight = upRise && upRise > 0 ? upRise : Math.max(1.2, wallHeight ?? h);
    const downDrop = Math.min(Math.max(1.8, h + 0.5), wallHeight ?? 3.2);
    const stepCount = Math.max(6, Math.min(12, Math.round(runLen / 0.28)));
    const treadLen = runLen / stepCount;
    const riserUp = stairHeight / stepCount;
    const riserDown = downDrop / stepCount;

    const renderUpFlight = (zCenter: number, laneW: number) => {
      const stringerLen = Math.hypot(runLen * 0.96, stairHeight - riserUp);
      const stringerSlope = Math.atan2(stairHeight - riserUp, runLen * 0.96);
      return (
        <group position={[0, 0, zCenter]}>
          {/* Sloped side stringer beams climbing to full ceiling / upper floor height */}
          {[-1, 1].map((side) => (
            <Block
              key={`up-str-${side}`}
              size={[stringerLen, 0.11, 0.045]}
              at={[0, (stairHeight + riserUp) / 2 - 0.06, side * laneW * 0.45]}
              rotation={[0, 0, stringerSlope]}
              color="#7a827b"
              roughness={0.42}
              metalness={0.48}
            />
          ))}
          {Array.from({ length: stepCount }, (_, si) => {
            const sh = (si + 1) * riserUp;
            const stepThick = Math.max(0.06, Math.min(0.14, riserUp * 0.55));
            const sx = -runLen / 2 + (si + 0.5) * treadLen;
            return (
              <group key={si}>
                <Block size={[treadLen * 0.94, stepThick, laneW * 0.88]} at={[sx, sh - stepThick / 2, 0]} color={si % 2 ? '#dbd6c6' : '#e4dfd0'} roughness={0.74} />
                <Block size={[treadLen * 1.0, 0.028, laneW * 0.92]} at={[sx, sh + 0.014, 0]} color="#b49770" map={woodTex} roughness={0.5} />
              </group>
            );
          })}
          {[-1, 1].map((side) => (
            <group key={side}>
              <Block size={[0.04, 0.78, 0.04]} at={[-runLen * 0.44, 0.39 + riserUp, side * laneW * 0.46]} color="#535d58" roughness={0.35} metalness={0.6} />
              <Block size={[0.04, 0.78, 0.04]} at={[runLen * 0.44, 0.39 + stairHeight, side * laneW * 0.46]} color="#535d58" roughness={0.35} metalness={0.6} />
              <Block
                size={[Math.hypot(runLen * 0.9, stairHeight - riserUp), 0.04, 0.04]}
                at={[0, 0.78 + (stairHeight + riserUp) / 2, side * laneW * 0.46]}
                rotation={[0, 0, Math.atan2(stairHeight - riserUp, runLen * 0.9)]}
                color="#6f7a74"
                roughness={0.32}
                metalness={0.68}
              />
            </group>
          ))}
        </group>
      );
    };

    const renderDownFlight = (zCenter: number, laneW: number, showLeftGuard: boolean, showRightGuard: boolean, showEndGuard = true) => {
      const effectiveDrop = openBelow && lowerDrop && lowerDrop > 0 ? lowerDrop : downDrop;
      const effRiser = effectiveDrop / stepCount;
      const stringerLen = Math.hypot(runLen * 0.94, effectiveDrop - effRiser);
      const stringerSlope = -Math.atan2(effectiveDrop - effRiser, runLen * 0.94);
      return (
        <group position={[0, 0, zCenter]}>
          {!openBelow && (
            <>
              <Block size={[0.03, 0.14, laneW * 0.65]} at={[-runLen / 2 + 0.04, -effectiveDrop * 0.35, 0]} color="#fffef5" emissive="#fff3d6" emissiveIntensity={0.85} roughness={0.25} />
              {/* Bright tiled downstairs landing & warm architectural plaster stairwell enclosure when lower floor is not open */}
              <Block size={[runLen - 0.04, 0.04, laneW - 0.04]} at={[0, -effectiveDrop - 0.02, 0]} color="#ede9da" roughness={0.68} />
              <Block size={[0.04, effectiveDrop, laneW - 0.04]} at={[-runLen / 2 + 0.02, -effectiveDrop / 2, 0]} color="#f2eee0" emissive="#fff3d6" emissiveIntensity={0.28} roughness={0.78} />
              <Block size={[runLen - 0.04, effectiveDrop, 0.04]} at={[0, -effectiveDrop / 2, -laneW / 2 + 0.02]} color="#e6e2d4" roughness={0.82} />
              <Block size={[runLen - 0.04, effectiveDrop, 0.04]} at={[0, -effectiveDrop / 2, laneW / 2 - 0.02]} color="#e6e2d4" roughness={0.82} />
            </>
          )}
          {!hideDownSteps && (
            <>
              {/* Open stringer beams connecting top landing directly down onto lower floor */}
              {[-1, 1].map((side) => (
                <Block
                  key={`stringer-${side}`}
                  size={[stringerLen, 0.11, 0.045]}
                  at={[0, -(effectiveDrop + effRiser) / 2 - 0.05, side * laneW * 0.45]}
                  rotation={[0, 0, stringerSlope]}
                  color="#7a827b"
                  roughness={0.42}
                  metalness={0.48}
                />
              ))}
              {/* Descending wooden treads + slim risers descending cleanly into lower floor */}
              {Array.from({ length: stepCount }, (_, si) => {
                const depthBelow = (si + 1) * effRiser;
                const topY = -depthBelow;
                const stepThick = Math.max(0.06, Math.min(0.14, effRiser * 0.55));
                const sx = runLen / 2 - (si + 0.5) * treadLen;
                return (
                  <group key={si}>
                    <Block size={[treadLen * 0.94, stepThick, laneW * 0.88]} at={[sx, topY - stepThick / 2, 0]} color={si % 2 ? '#dbd6c6' : '#e4dfd0'} roughness={0.74} />
                    <Block size={[treadLen * 1.0, 0.028, laneW * 0.92]} at={[sx, topY + 0.014, 0]} color="#b49770" map={woodTex} roughness={0.5} />
                  </group>
                );
              })}
            </>
          )}
          {/* Curb and safety guardrails around the open stairwell (leaving +runLen/2 open for entry) */}
          {showLeftGuard && (
            <group>
              <Block size={[runLen - 0.02, 0.04, 0.06]} at={[0, 0.02, -laneW * 0.47]} color="#8d785a" roughness={0.6} />
              {[-0.46, 0, 0.46].map((t, pi) => (
                <Block key={pi} size={[0.04, 0.88, 0.04]} at={[t * runLen, 0.44, -laneW * 0.47]} color="#535d58" roughness={0.35} metalness={0.62} />
              ))}
              <Block size={[runLen * 0.94, 0.045, 0.045]} at={[0, 0.88, -laneW * 0.47]} color="#6f7a74" roughness={0.3} metalness={0.68} />
              <Block size={[runLen * 0.94, 0.024, 0.024]} at={[0, 0.46, -laneW * 0.47]} color="#6f7a74" roughness={0.35} metalness={0.62} />
            </group>
          )}
          {showRightGuard && (
            <group>
              <Block size={[runLen - 0.02, 0.04, 0.06]} at={[0, 0.02, laneW * 0.47]} color="#8d785a" roughness={0.6} />
              {[-0.46, 0, 0.46].map((t, pi) => (
                <Block key={pi} size={[0.04, 0.88, 0.04]} at={[t * runLen, 0.44, laneW * 0.47]} color="#535d58" roughness={0.35} metalness={0.62} />
              ))}
              <Block size={[runLen * 0.94, 0.045, 0.045]} at={[0, 0.88, laneW * 0.47]} color="#6f7a74" roughness={0.3} metalness={0.68} />
              <Block size={[runLen * 0.94, 0.024, 0.024]} at={[0, 0.46, laneW * 0.47]} color="#6f7a74" roughness={0.35} metalness={0.62} />
            </group>
          )}
          {/* Closed far-end guardrail at -runLen/2 (omitted when connected straight through to an upper flight) */}
          {showEndGuard && (
            <>
              <Block size={[0.06, 0.04, laneW * 0.96]} at={[-runLen * 0.47, 0.02, 0]} color="#8d785a" roughness={0.6} />
              <Block size={[0.045, 0.045, laneW * 0.96]} at={[-runLen * 0.47, 0.88, 0]} color="#6f7a74" roughness={0.3} metalness={0.68} />
              <Block size={[0.024, 0.024, laneW * 0.96]} at={[-runLen * 0.47, 0.46, 0]} color="#6f7a74" roughness={0.35} metalness={0.62} />
            </>
          )}
        </group>
      );
    };

    body = <group rotation={[0, alongX ? 0 : Math.PI / 2, 0]}>
      {stairDirection === 'down'
        ? renderDownFlight(0, stairWidth, true, true, true)
        : stairDirection === 'both'
          ? <>
            {renderDownFlight(0, stairWidth, true, true, false)}
            {renderUpFlight(0, stairWidth)}
          </>
          : renderUpFlight(0, stairWidth)}
    </group>;
  }
  else if (o.fixture === 'partition' || o.fixture === 'column') body = <>
    <Block size={[w + 0.016, 0.09, d + 0.016]} at={[0, 0.045, 0]} color="#7f857b" roughness={0.52} metalness={0.14} />
    <Block size={[w, Math.max(0.04, h - 0.13), d]} at={[0, (h + 0.05) / 2, 0]} color="#d5d1c5" roughness={0.82} />
    <Block size={[w + 0.012, 0.045, d + 0.012]} at={[0, h - 0.022, 0]} color="#91978c" roughness={0.5} metalness={0.18} />
  </>;
  else body = <Shelving w={w} d={d} h={h} oneSided={o.fixture === 'wall-shelf'} productLimit={productLimit} tiers={effectiveTiers} showProducts={showProducts} showPriceTags={showPriceTags} />;

  return <group position={[o.x + o.w / 2, 0, o.y + o.h / 2]} rotation={[0, -o.angle * Math.PI / 180, 0]} onClick={click}>
    {o.type !== 'entrance' && o.fixture !== 'partition' && (
      <mesh
        geometry={UNIT_PLANE}
        material={getSharedBasicMaterial({
          map: shadowTex ?? undefined,
          color: shadowTex ? '#ffffff' : '#1d241e',
          transparent: true,
          opacity: shadowTex ? 0.88 : 0.18,
          depthWrite: false,
        })}
        rotation={[-Math.PI / 2, 0, 0]}
        position={[0, 0.004, 0]}
        scale={[o.w + 0.26, o.h + 0.26, 1]}
        raycast={() => {}}
      />
    )}
    <group rotation={[0, bodyRot, 0]}>{body}</group>
    {selected && <>
      <mesh position={[0, h / 2, 0]} raycast={() => {}}>
        <boxGeometry args={[o.w + 0.06, h + 0.045, o.h + 0.06]} />
        <meshBasicMaterial color="#aa6c3f" wireframe transparent opacity={0.85} />
      </mesh>
      <mesh position={[0, h / 2, 0]} raycast={() => {}}>
        <boxGeometry args={[o.w + 0.05, h + 0.035, o.h + 0.05]} />
        <meshBasicMaterial color="#c98952" transparent opacity={0.08} depthWrite={false} />
      </mesh>
    </>}
  </group>;
});

export const FixtureProxy3D = memo(function FixtureProxy3D({
  obstacle: o,
  selected,
  onSelect,
}: {
  obstacle: Obstacle;
  selected: boolean;
  onSelect: (s: Selection) => void;
}) {
  const click = (event: ThreeEvent<MouseEvent>) => {
    if (event.delta > 5) return;
    event.stopPropagation();
    onSelect({ kind: 'obs', id: o.id });
  };
  const h = Math.max(0.06, o.elev);
  let body: ReactNode;
  if (o.fixture === 'fridge') {
    const capH = Math.min(0.14, h * 0.15);
    body = (
      <>
        <Block size={[o.w, h - capH, o.h]} at={[0, (h - capH) / 2, 0]} color={selected ? '#d8c29e' : '#c9d6d4'} roughness={0.55} />
        <Block size={[o.w + 0.02, capH, o.h + 0.02]} at={[0, h - capH / 2, 0]} color="#728c88" roughness={0.45} />
      </>
    );
  } else if (o.fixture === 'freezer') {
    body = (
      <>
        <Block size={[o.w, h * 0.86, o.h]} at={[0, h * 0.43, 0]} color={selected ? '#d8c29e' : '#d4dedb'} roughness={0.5} />
        <Block size={[o.w + 0.02, h * 0.14, o.h + 0.02]} at={[0, h * 0.93, 0]} color="#7b9590" roughness={0.4} />
      </>
    );
  } else if (o.fixture === 'seating') {
    body = (
      <>
        <Block size={[Math.min(o.w * 0.65, 0.24), Math.max(0.1, h - 0.06), Math.min(o.h * 0.65, 0.24)]} at={[0, (h - 0.06) / 2, 0]} color="#4b554e" roughness={0.5} />
        <Block size={[o.w, 0.06, o.h]} at={[0, h - 0.03, 0]} color={selected ? '#d8c29e' : '#c5a479'} roughness={0.62} />
      </>
    );
  } else if (o.fixture === 'chair') {
    body = <Block size={[o.w * 0.88, h, o.h * 0.88]} at={[0, h / 2, 0]} color={selected ? '#d8c29e' : '#829a85'} roughness={0.58} />;
  } else if (o.type === 'pos' || o.fixture === 'food-counter' || o.fixture === 'snack-bar' || o.fixture === 'bakery-case') {
    body = (
      <>
        <Block size={[o.w, h * 0.86, o.h]} at={[0, h * 0.43, 0]} color={selected ? '#d8c29e' : '#b99b72'} roughness={0.65} />
        <Block size={[o.w + 0.02, h * 0.14, o.h + 0.02]} at={[0, h * 0.93, 0]} color="#e4decb" roughness={0.48} />
      </>
    );
  } else if (o.fixture === 'locked-cabinet' || o.fixture === 'locker' || o.fixture === 'atm') {
    body = <Block size={[o.w, h, o.h]} at={[0, h / 2, 0]} color={selected ? '#d8c29e' : '#7b8981'} roughness={0.5} metalness={0.22} />;
  } else {
    const baseH = Math.min(0.14, h * 0.14);
    body = (
      <>
        <Block size={[o.w, baseH, o.h]} at={[0, baseH / 2, 0]} color="#97a398" roughness={0.6} />
        <Block size={[o.w * 0.96, h - baseH, o.h * 0.92]} at={[0, baseH + (h - baseH) / 2, 0]} color={selected ? '#d8c29e' : '#ced4ca'} roughness={0.65} />
      </>
    );
  }
  return (
    <group position={[o.x + o.w / 2, 0, o.y + o.h / 2]} rotation={[0, (-o.angle * Math.PI) / 180, 0]} onClick={click}>
      {body}
    </group>
  );
});
