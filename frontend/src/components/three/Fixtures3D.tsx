import { memo, useMemo, type ReactNode } from 'react';
import * as THREE from 'three';
import type { ThreeEvent } from '@react-three/fiber';
import type { Obstacle, ShelfTier } from '../../types';
import type { Selection } from '../canvas/shared';
import type { Pt } from '../../core/geometry';
import { fixtureBodyRotation } from './sceneGeometry';
import { ShelfProducts3D } from './ShelfProducts3D';

type Triple = [number, number, number];

export function Block({ size, at = [0, 0, 0], color = '#dadbd3', roughness = 0.8, metalness = 0.04, ...rest }: {
  size: Triple; at?: Triple; color?: string; roughness?: number; metalness?: number;
  emissive?: string; emissiveIntensity?: number; map?: THREE.Texture | null;
  rotation?: Triple; opacity?: number;
}) {
  const isTransparent = rest.opacity !== undefined;
  return <mesh position={at} rotation={rest.rotation} castShadow={!isTransparent} receiveShadow>
    <boxGeometry args={size} />
    <meshStandardMaterial
      color={color}
      roughness={roughness}
      metalness={metalness}
      map={rest.map ?? null}
      emissive={rest.emissive ?? '#000000'}
      emissiveIntensity={rest.emissive ? (rest.emissiveIntensity ?? 0.5) : 0}
      transparent={isTransparent}
      opacity={rest.opacity ?? 1}
      depthWrite={!isTransparent}
    />
  </mesh>;
}

function Shelving({ w, d, h, oneSided, productLimit, tiers }: { w: number; d: number; h: number; oneSided: boolean; productLimit: number; tiers?: ShelfTier[] }) {
  const levels = Math.max(2, Math.min(5, tiers?.length || Math.round(h / 0.4)));
  const baseHeight = Math.min(0.12, h * 0.14), thickness = Math.min(0.035, h * 0.035);
  const shelfYs = Array.from({ length: levels }, (_, i) => baseHeight + thickness / 2 + (h - baseHeight - thickness) * i / (levels - 1));
  const panelHeight = Math.max(h * 0.1, h - baseHeight - thickness - 0.01);
  const postHeight = Math.max(h * 0.2, h - thickness - 0.012);
  const sides = oneSided ? [1] : [-1, 1];
  return <>
    <Block size={[Math.max(0.04, w - 0.03), baseHeight * 0.42, Math.max(0.04, d - 0.04)]} at={[0, baseHeight * 0.21, 0]} color="#7a847b" roughness={0.62} metalness={0.22} />
    <Block size={[w, baseHeight * 0.62, d]} at={[0, baseHeight * 0.69, 0]} color="#9fa99f" roughness={0.68} metalness={0.18} />
    <Block size={[Math.max(0.02, w - 0.05), panelHeight, Math.min(0.045, d * 0.18)]} at={[0, baseHeight + panelHeight / 2, oneSided ? -d / 2 + 0.025 : 0]} color="#bfc8bf" roughness={0.76} />
    {[-1, 1].map(side => <Block key={side} size={[Math.min(0.032, w * 0.1), postHeight, Math.max(0.02, d - 0.03)]} at={[side * (w / 2 - 0.025), postHeight / 2, 0]} color="#87958d" roughness={0.42} metalness={0.36} />)}
    {shelfYs.map((y, i) => <group key={i}>
      <Block size={[w, thickness, d]} at={[0, y, 0]} color="#e4e8e0" roughness={0.58} metalness={0.12} />
      {sides.map(side => (
        <Block key={side} size={[w - 0.02, Math.max(0.01, thickness * 0.52), 0.008]} at={[0, y, side * (d / 2 + 0.002)]} color="#b99d79" roughness={0.48} metalness={0.15} />
      ))}
    </group>)}
    <ShelfProducts3D w={w} d={d} shelfYs={shelfYs} thickness={thickness} oneSided={oneSided} limit={productLimit} tiers={tiers} />
  </>;
}

function LockedCabinet({ w, d, h, productLimit, tiers }: { w: number; d: number; h: number; productLimit: number; tiers?: ShelfTier[] }) {
  const frame = 0.035;
  const levels = Math.max(2, Math.min(5, tiers?.length || 4));
  const baseHeight = Math.min(0.18, h * 0.12);
  const shelfYs = Array.from({ length: levels }, (_, i) => baseHeight + frame / 2 + (h - baseHeight - frame) * i / (levels - 1));
  return <>
    <Block size={[w, baseHeight, d]} at={[0, baseHeight / 2, 0]} color="#4d6263" roughness={0.45} metalness={0.38} />
    <Block size={[w, frame, d]} at={[0, h - frame / 2, 0]} color="#4d6263" roughness={0.42} metalness={0.42} />
    <Block size={[w - frame * 2.4, 0.016, 0.04]} at={[0, h - frame - 0.008, d * 0.18]} color="#fff5dc" emissive="#fff0c8" emissiveIntensity={0.55} roughness={0.3} />
    <Block size={[w - 0.02, h - baseHeight - frame, 0.03]} at={[0, (h + baseHeight - frame) / 2, -d / 2 + 0.02]} color="#dce6e7" roughness={0.62} />
    {[-1, 1].map((side) => (
      <Block key={side} size={[frame, h, d]} at={[side * (w / 2 - frame / 2), h / 2, 0]} color="#465a5b" roughness={0.38} metalness={0.45} />
    ))}
    {shelfYs.map((y, i) => <Block key={i} size={[w - frame * 2, 0.025, d - 0.05]} at={[0, y, 0]} color="#d6e2e2" roughness={0.45} metalness={0.18} />)}
    <ShelfProducts3D w={Math.max(0.2, w - 0.08)} d={Math.max(0.15, d - 0.08)} shelfYs={shelfYs} thickness={0.025} oneSided limit={productLimit} tiers={tiers} />
    <Block size={[w - frame * 2, Math.max(0.2, h - baseHeight - frame), 0.014]} at={[0, (h + baseHeight - frame) / 2, d / 2 - 0.015]} color="#d4eaee" opacity={0.25} roughness={0.07} metalness={0.2} />
    <Block size={[0.04, 0.07, 0.022]} at={[0, h * 0.52, d / 2]} color="#c99a49" roughness={0.24} metalness={0.76} />
  </>;
}

function PromoIsland({ w, d, h, productLimit, tiers, woodTex }: { w: number; d: number; h: number; productLimit: number; tiers?: ShelfTier[]; woodTex?: THREE.Texture | null }) {
  const baseH = Math.min(0.45, h * 0.42);
  const midH = Math.max(0.25, h * 0.35);
  const topW = w * 0.72, topD = d * 0.72;
  const shelfYs = [baseH, baseH + midH * 0.85, h];
  return <>
    <Block size={[w, baseH, d]} at={[0, baseH / 2, 0]} color={woodTex ? '#e3d8c4' : '#c5bba4'} map={woodTex} roughness={0.68} />
    <Block size={[w + 0.024, 0.036, d + 0.024]} at={[0, baseH, 0]} color="#6f695b" roughness={0.45} metalness={0.22} />
    <Block size={[topW, midH, topD]} at={[0, baseH + midH / 2, 0]} color={woodTex ? '#eee4d0' : '#dfd8c5'} map={woodTex} roughness={0.66} />
    <ShelfProducts3D w={topW} d={topD} shelfYs={shelfYs} thickness={0.03} oneSided={false} limit={Math.min(48, productLimit)} tiers={tiers} />
  </>;
}

function LockerBank({ w, d, h }: { w: number; d: number; h: number }) {
  const cols = Math.max(2, Math.min(6, Math.round(w / 0.35)));
  const rows = Math.max(2, Math.min(4, Math.round(h / 0.45)));
  return <>
    <Block size={[w, h, d]} at={[0, h / 2, 0]} color="#8e9c96" roughness={0.5} metalness={0.32} />
    {Array.from({ length: cols }, (_, c) =>
      Array.from({ length: rows }, (_, r) => {
        const cw = w / cols - 0.025, ch = h / rows - 0.03;
        const cx = -w / 2 + (c + 0.5) * (w / cols), cy = (r + 0.5) * (h / rows);
        return <group key={`${c}_${r}`}>
          <Block size={[cw, ch, 0.02]} at={[cx, cy, d / 2 + 0.008]} color="#cad4d0" roughness={0.42} metalness={0.28} />
          <Block size={[0.02, 0.044, 0.016]} at={[cx + cw * 0.35, cy, d / 2 + 0.02]} color="#495752" roughness={0.3} metalness={0.62} />
        </group>;
      })
    )}
  </>;
}

function Cabinet({ w, d, h, freezer }: { w: number; d: number; h: number; freezer: boolean }) {
  const doors = Math.max(1, Math.min(4, Math.round(w / 0.65)));
  const capHeight = Math.min(0.12, h * 0.2);
  const bodyHeight = h - capHeight;
  return <>
    <Block size={[w, bodyHeight, d]} at={[0, bodyHeight / 2, 0]} color="#c9d6d4" roughness={0.44} metalness={0.22} />
    <Block size={[w + 0.015, capHeight, d + 0.015]} at={[0, h - capHeight / 2, 0]} color="#728c88" roughness={0.42} metalness={0.32} />
    {Array.from({ length: doors }, (_, i) => <group key={i}>
      <Block size={freezer ? [Math.max(0.01, w / doors - 0.05), 0.025, d * 0.78] : [Math.max(0.01, w / doors - 0.05), h * 0.74, 0.025]}
        at={freezer ? [-w / 2 + w / doors * (i + 0.5), h + 0.015, 0] : [-w / 2 + w / doors * (i + 0.5), h * 0.49, d / 2 + 0.015]} color="#94b9b8" roughness={0.14} metalness={0.2} />
      {!freezer && <>
        <Block size={[Math.min(0.045, w / doors * 0.12), h * 0.61, 0.004]} at={[-w / 2 + w / doors * (i + 0.24), h * 0.49, d / 2 + 0.031]} color="#d8ece4" emissive="#c6ebe6" emissiveIntensity={0.45} opacity={0.34} roughness={0.08} metalness={0.15} />
        <Block size={[0.024, h * 0.24, 0.036]} at={[-w / 2 + w / doors * (i + 0.88), h * 0.49, d / 2 + 0.04]} color="#4d6967" roughness={0.25} metalness={0.68} />
      </>}
    </group>)}
    {!freezer && <>
      <Block size={[w * 0.8, Math.min(0.045, h * 0.05), 0.012]} at={[0, h * 0.055, d / 2 + 0.009]} color="#769088" roughness={0.6} metalness={0.25} />
      <Block size={[Math.min(0.04, w * 0.1), Math.min(0.015, capHeight * 0.25), 0.008]} at={[w * 0.35, h - capHeight / 2, d / 2 + 0.014]} color="#89c47f" emissive="#6fc477" emissiveIntensity={0.75} roughness={0.2} />
    </>}
  </>;
}

function Counter({ w, d, h, pos, woodTex }: { w: number; d: number; h: number; pos: boolean; woodTex?: THREE.Texture | null }) {
  const topHeight = Math.min(0.06, h * 0.25), bodyHeight = h - topHeight;
  return <>
    <Block size={[Math.max(0.04, w - 0.08), Math.min(0.08, bodyHeight * 0.12), Math.max(0.04, d - 0.08)]} at={[0, Math.min(0.04, bodyHeight * 0.06), 0]} color="#4e5550" roughness={0.6} metalness={0.2} />
    <Block size={[Math.max(0.02, w - 0.04), bodyHeight, Math.max(0.02, d - 0.04)]} at={[0, bodyHeight / 2, 0]} color={woodTex ? '#e6d8be' : '#c5b79d'} map={woodTex} roughness={0.64} />
    <Block size={[w, topHeight, d]} at={[0, h - topHeight / 2, 0]} color="#4d5950" roughness={0.34} metalness={0.14} />
    {pos ? <>
      <Block size={[Math.min(0.18, w * 0.22), 0.11, Math.min(0.14, d * 0.25)]} at={[0, h + 0.055, 0]} color="#344643" roughness={0.32} metalness={0.55} />
      <Block size={[Math.min(0.36, w * 0.42), 0.24, 0.036]} at={[0, h + 0.23, 0]} color="#253533" roughness={0.3} metalness={0.45} rotation={[-0.14, 0, 0]} />
      <Block size={[Math.min(0.32, w * 0.37), 0.20, 0.008]} at={[0, h + 0.23, 0.017]} color="#68a196" emissive="#4d8a7e" emissiveIntensity={0.48} roughness={0.15} metalness={0.2} rotation={[-0.14, 0, 0]} />
      <Block size={[Math.min(0.14, w * 0.16), 0.035, Math.min(0.12, d * 0.22)]} at={[Math.min(0.28, w * 0.25), h + 0.018, 0.06]} color="#3e4b47" roughness={0.4} metalness={0.35} />
    </> : <Block size={[w * 0.35, 0.18, d * 0.55]} at={[-w * 0.22, h + 0.09, 0]} color="#9fb3a7" roughness={0.5} metalness={0.18} />}
  </>;
}

function Entrance({ w, d, h }: { w: number; d: number; h: number }) {
  return <>
    <Block size={[w, 0.025, d]} at={[0, 0.014, 0]} color="#9fb3ae" roughness={0.38} metalness={0.42} />
    {[-1, 1].map(side => <Block key={side} size={[0.048, h, 0.052]} at={[side * (w / 2 - 0.024), h / 2, 0]} color="#688480" roughness={0.32} metalness={0.55} />)}
    <Block size={[w, 0.065, 0.06]} at={[0, h - 0.032, 0]} color="#688480" roughness={0.32} metalness={0.55} />
    <Block size={[Math.max(0.2, w - 0.1), Math.max(0.2, h - 0.09), 0.014]} at={[0, (h - 0.03) / 2, 0]} color="#cfe4e6" opacity={0.22} roughness={0.07} metalness={0.18} />
    <Block size={[w * 0.56, 0.024, 0.04]} at={[0, Math.min(1.05, h * 0.48), 0]} color="#c9d1ca" roughness={0.22} metalness={0.72} />
  </>;
}

export const Fixture3D = memo(function Fixture3D({ obstacle: o, selected, onSelect, outline, productLimit = 72, woodTex }: {
  obstacle: Obstacle; selected: boolean; onSelect: (s: Selection) => void; outline: Pt[]; productLimit?: number; woodTex?: THREE.Texture | null;
}) {
  const click = (event: ThreeEvent<MouseEvent>) => {
    if (event.delta > 5) return;
    event.stopPropagation(); onSelect({ kind: 'obs', id: o.id });
  };
  const alignLongSide = o.fixture !== 'column' && o.fixture === 'partition' ? false : (!o.polygon?.length && o.fixture !== 'column' && o.h > o.w);
  const w = alignLongSide ? o.h : o.w, d = alignLongSide ? o.w : o.h, h = Math.max(0.03, o.elev);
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
  } else if (o.type === 'entrance') body = <Entrance w={w} d={d} h={h} />;
  else if (o.type === 'pos' || o.fixture === 'food-counter') body = <Counter w={w} d={d} h={h} pos={o.type === 'pos'} woodTex={woodTex} />;
  else if (o.fixture === 'fridge' || o.fixture === 'freezer') body = <Cabinet w={w} d={d} h={h} freezer={o.fixture === 'freezer'} />;
  else if (o.fixture === 'locked-cabinet') body = <LockedCabinet w={w} d={d} h={h} productLimit={productLimit} tiers={o.tiers} />;
  else if (o.fixture === 'promo-island') body = <PromoIsland w={w} d={d} h={h} productLimit={productLimit} tiers={o.tiers} woodTex={woodTex} />;
  else if (o.fixture === 'locker') body = <LockerBank w={w} d={d} h={h} />;
  else if (o.fixture === 'seating') body = <>
    <Block size={[w, Math.min(0.06, h * 0.25), d]} at={[0, h - Math.min(0.06, h * 0.25) / 2, 0]} color={woodTex ? '#e5d6ba' : '#cdbb99'} map={woodTex} roughness={0.58} />
    {[-1, 1].map(side => <Block key={side} size={[Math.min(0.06, w * 0.15), h - Math.min(0.06, h * 0.25), Math.max(0.05, d * 0.7)]} at={[side * w * 0.36, (h - Math.min(0.06, h * 0.25)) / 2, 0]} color="#6f7b73" roughness={0.38} metalness={0.45} />)}
  </>;
  else if (o.fixture === 'partition' || o.fixture === 'column') body = <Block size={[w, h, d]} at={[0, h / 2, 0]} color="#d5d1c5" roughness={0.82} />;
  else body = <Shelving w={w} d={d} h={h} oneSided={o.fixture === 'wall-shelf' || o.fixture === 'endcap' || o.fixture === 'checkout-rack'} productLimit={productLimit} tiers={o.tiers} />;
  return <group position={[o.x + o.w / 2, 0, o.y + o.h / 2]} rotation={[0, -o.angle * Math.PI / 180, 0]} onClick={click}>
    <group rotation={[0, o.polygon?.length ? 0 : fixtureBodyRotation(o, outline), 0]}>{body}</group>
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
