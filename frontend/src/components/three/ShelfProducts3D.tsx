import { memo, useLayoutEffect, useMemo, useRef } from 'react';
import { Color, Euler, InstancedMesh, LatheGeometry, Object3D, Quaternion, Vector2, Vector3, type BufferGeometry, type Texture } from 'three';
import type { ShelfTier } from '../../types';
import { GOODS_BY_ID, type GoodsProfile } from '../../core/craved';
import { createPackagingLabelTexture } from './proceduralTextures';
import { getSharedStandardMaterial, UNIT_BOX, UNIT_CYL_8 } from './renderPool';

type Triple = [number, number, number];
export interface ProductPart {
  at: Triple;
  size: Triple;
  color: string;
  rot?: Triple;
  quat?: [number, number, number, number];
}
export interface ShelfStock {
  cartons: ProductPart[];
  bottles: ProductPart[];
  caps: ProductPart[];
  labels: ProductPart[];
  accents: ProductPart[];
  itemCount: number;
}

const FALLBACK_COLORS = ['#c8885f', '#a9ba7b', '#d4b56c', '#79a9a5', '#ba8e9b', '#b4be9c'];

interface ItemSpec {
  goodsId: string;
  bodyKind: 'bottle' | 'carton';
  w: number;
  h: number;
  d: number;
  maxStack: number;
  colors: readonly string[];
  accentColor: string;
  capColor: string;
  labelColor: string;
  pitch: number;
}

function specForGoods(goods: GoodsProfile | undefined, available: number, maxSlotDepth: number, col: number, row: number): ItemSpec {
  const id = goods?.id ?? ((col + row) % 3 === 0 ? 'beverages' : 'snacks-candy');
  const colors = goods?.colors ?? FALLBACK_COLORS;
  const variant = (col + row) % 2;

  switch (id) {
    case 'beverages':
      if (variant === 0) {
        // Aluminum soda / beer can (compact cylinder, stackable 2-high)
        return {
          goodsId: id, bodyKind: 'bottle',
          w: 0.068, h: Math.min(0.125, available * 0.44), d: Math.min(0.068, maxSlotDepth * 0.8),
          maxStack: available >= 0.28 ? 2 : 1, pitch: 0.088,
          colors, accentColor: '#f3f1e6', capColor: '#d0d7d4', labelColor: '#f7f4e8',
        };
      }
      // Tall PET bottle
      return {
        goodsId: id, bodyKind: 'bottle',
        w: 0.074, h: Math.min(0.24, available * 0.82), d: Math.min(0.074, maxSlotDepth * 0.82),
        maxStack: 1, pitch: 0.095,
        colors, accentColor: '#e9f2ef', capColor: '#df5f4a', labelColor: '#f6f5ee',
      };

    case 'milk-formula':
      return variant === 0
        ? {
            // Wide cylindrical formula tin (stackable 2-high)
            goodsId: id, bodyKind: 'bottle',
            w: 0.118, h: Math.min(0.165, available * 0.45), d: Math.min(0.118, maxSlotDepth * 0.86),
            maxStack: available >= 0.36 ? 2 : 1, pitch: 0.145,
            colors: ['#d7be83', '#5c8a9e', '#dfc996'], accentColor: '#9b7137', capColor: '#ebe0c5', labelColor: '#fffdf4',
          }
        : {
            // Formula / baby cereal box
            goodsId: id, bodyKind: 'carton',
            w: 0.14, h: Math.min(0.21, available * 0.72), d: Math.min(0.09, maxSlotDepth * 0.82),
            maxStack: 1, pitch: 0.165,
            colors, accentColor: '#7ca7b8', capColor: '#efe6cf', labelColor: '#fffdf4',
          };

    case 'alcohol-tobacco':
      return variant === 0
        ? {
            // Tall liquor / wine glass bottle
            goodsId: id, bodyKind: 'bottle',
            w: 0.076, h: Math.min(0.27, available * 0.86), d: Math.min(0.076, maxSlotDepth * 0.82),
            maxStack: 1, pitch: 0.105,
            colors: ['#2b4d3c', '#5b3927', '#7b332d'], accentColor: '#d9b563', capColor: '#c9a14a', labelColor: '#f5eed8',
          }
        : {
            // Cigarette / cigar flip-top packs stacked 2-high
            goodsId: id, bodyKind: 'carton',
            w: 0.062, h: Math.min(0.094, available * 0.42), d: Math.min(0.032, maxSlotDepth * 0.6),
            maxStack: available >= 0.22 ? 2 : 1, pitch: 0.082,
            colors: ['#8d3b34', '#384e68', '#c8a862'], accentColor: '#dfc072', capColor: '#ebe5d4', labelColor: '#f7f3e8',
          };

    case 'pharma-otc':
      return variant === 0
        ? {
            // Stacked clinical medicine boxes
            goodsId: id, bodyKind: 'carton',
            w: 0.105, h: Math.min(0.075, available * 0.38), d: Math.min(0.068, maxSlotDepth * 0.76),
            maxStack: available >= 0.2 ? 2 : 1, pitch: 0.125,
            colors: ['#edf3f1', '#b6dad4', '#d8eae6'], accentColor: '#378279', capColor: '#ffffff', labelColor: '#ffffff',
          }
        : {
            // Amber/white supplement pill bottle
            goodsId: id, bodyKind: 'bottle',
            w: 0.064, h: Math.min(0.135, available * 0.62), d: Math.min(0.064, maxSlotDepth * 0.78),
            maxStack: 1, pitch: 0.09,
            colors: ['#754629', '#e5ebe9', '#4a7f78'], accentColor: '#4a7f78', capColor: '#f3f5f4', labelColor: '#ffffff',
          };

    case 'cosmetics':
      return variant === 0
        ? {
            // Serum bottle / lipstick flacon
            goodsId: id, bodyKind: 'bottle',
            w: 0.048, h: Math.min(0.135, available * 0.62), d: Math.min(0.048, maxSlotDepth * 0.72),
            maxStack: 1, pitch: 0.074,
            colors: ['#c67985', '#e4b3bc', '#d8a596'], accentColor: '#deb972', capColor: '#d9b56a', labelColor: '#fff9f7',
          }
        : {
            // Skincare cream box / compact stack
            goodsId: id, bodyKind: 'carton',
            w: 0.082, h: Math.min(0.095, available * 0.42), d: Math.min(0.062, maxSlotDepth * 0.75),
            maxStack: available >= 0.24 ? 2 : 1, pitch: 0.105,
            colors: ['#e4c0c6', '#d8b79e', '#c9949f'], accentColor: '#c9a15a', capColor: '#f9f3ef', labelColor: '#fffaf8',
          };

    case 'razors-personal':
      return variant === 0
        ? {
            // Mini cologne flacon
            goodsId: id, bodyKind: 'bottle',
            w: 0.052, h: Math.min(0.145, available * 0.64), d: Math.min(0.052, maxSlotDepth * 0.75),
            maxStack: 1, pitch: 0.082,
            colors: ['#706884', '#9e95b5', '#5a7380'], accentColor: '#c8d1d4', capColor: '#c6cdd0', labelColor: '#f6f5fa',
          }
        : {
            // Razor blister card
            goodsId: id, bodyKind: 'carton',
            w: 0.088, h: Math.min(0.175, available * 0.74), d: Math.min(0.026, maxSlotDepth * 0.52),
            maxStack: 1, pitch: 0.11,
            colors: ['#476885', '#5f7288', '#3c5368'], accentColor: '#b9d4e0', capColor: '#eef3f6', labelColor: '#eef4f7',
          };

    case 'accessories':
      // Hanging phone cable / battery blister card
      return {
        goodsId: id, bodyKind: 'carton',
        w: 0.086, h: Math.min(0.175, available * 0.74), d: Math.min(0.024, maxSlotDepth * 0.5),
        maxStack: 1, pitch: 0.106,
        colors: ['#3c4f58', '#526c77', '#2f3f48'], accentColor: '#9fc0ca', capColor: '#e5ecee', labelColor: '#eef3f4',
      };

    case 'snacks-candy':
      return variant === 0
        ? {
            // Foil chip / snack pouch (leaned slightly back with crimped seals)
            goodsId: id, bodyKind: 'carton',
            w: 0.128, h: Math.min(0.20, available * 0.74), d: Math.min(0.056, maxSlotDepth * 0.68),
            maxStack: 1, pitch: 0.148,
            colors: ['#d7763f', '#deb048', '#bf4d4d', '#5c976b'], accentColor: '#e8e4d4', capColor: '#e8e4d4', labelColor: '#fff9ea',
          }
        : {
            // Tube chip canister stacked 2-high
            goodsId: id, bodyKind: 'bottle',
            w: 0.072, h: Math.min(0.15, available * 0.45), d: Math.min(0.072, maxSlotDepth * 0.8),
            maxStack: available >= 0.34 ? 2 : 1, pitch: 0.098,
            colors: ['#cf5842', '#709e54', '#d8a642'], accentColor: '#f6ebd2', capColor: '#f0ece0', labelColor: '#fff9ea',
          };

    case 'coffee-tea':
      return variant === 0
        ? {
            // Coffee / tea carton stacked 2-high
            goodsId: id, bodyKind: 'carton',
            w: 0.115, h: Math.min(0.13, available * 0.43), d: Math.min(0.068, maxSlotDepth * 0.76),
            maxStack: available >= 0.3 ? 2 : 1, pitch: 0.136,
            colors: ['#6b4d38', '#987250', '#4f6d52'], accentColor: '#d9b578', capColor: '#efe6d5', labelColor: '#fbf5e8',
          }
        : {
            // Instant coffee jar / tea canister
            goodsId: id, bodyKind: 'bottle',
            w: 0.082, h: Math.min(0.165, available * 0.68), d: Math.min(0.082, maxSlotDepth * 0.82),
            maxStack: 1, pitch: 0.108,
            colors: ['#5b3d2b', '#875b3e'], accentColor: '#d8b578', capColor: '#c9a252', labelColor: '#f6ebd8',
          };

    case 'fresh-food':
      return variant === 0
        ? {
            // Stacked flat bento / sandwich trays (2–3 high)
            goodsId: id, bodyKind: 'carton',
            w: 0.145, h: Math.min(0.056, available * 0.28), d: Math.min(0.115, maxSlotDepth * 0.88),
            maxStack: available >= 0.21 ? 3 : available >= 0.14 ? 2 : 1, pitch: 0.168,
            colors: ['#3b413c', '#8c7252', '#515e52'], accentColor: '#e8eee8', capColor: '#f6f3ea', labelColor: '#f5efe0',
          }
        : {
            // Cup noodles stacked 2-high
            goodsId: id, bodyKind: 'bottle',
            w: 0.088, h: Math.min(0.115, available * 0.44), d: Math.min(0.088, maxSlotDepth * 0.82),
            maxStack: available >= 0.26 ? 2 : 1, pitch: 0.112,
            colors: ['#d66a42', '#e0a94f', '#bf4840'], accentColor: '#f5efe2', capColor: '#f7f4eb', labelColor: '#fffaf0',
          };

    case 'home-care-small':
      // Pump shampoo / shower gel bottles
      return {
        goodsId: id, bodyKind: 'bottle',
        w: 0.078, h: Math.min(0.22, available * 0.78), d: Math.min(0.072, maxSlotDepth * 0.8),
        maxStack: 1, pitch: 0.102,
        colors: ['#5e8fa8', '#7ba892', '#8e7ca8', '#d6b66f'], accentColor: '#f2f4f0', capColor: '#eef1ec', labelColor: '#fbfcf9',
      };

    case 'stationery':
      // Upright spiral notebooks / books arranged edge-to-edge
      return {
        goodsId: id, bodyKind: 'carton',
        w: 0.036, h: Math.min(0.22, available * 0.78), d: Math.min(0.14, maxSlotDepth * 0.88),
        maxStack: 1, pitch: 0.056,
        colors: ['#4b6f84', '#b86858', '#6e8c68', '#c69e54'], accentColor: '#d9d4c7', capColor: '#f6f4ec', labelColor: '#f9f6ee',
      };

    case 'detergent-jug':
      // Large laundry detergent jugs
      return {
        goodsId: id, bodyKind: 'carton',
        w: 0.155, h: Math.min(0.26, available * 0.84), d: Math.min(0.115, maxSlotDepth * 0.86),
        maxStack: 1, pitch: 0.185,
        colors: ['#4c86a8', '#5fa392', '#8c6aa8'], accentColor: '#e3f1f5', capColor: '#e85f4a', labelColor: '#fffdf7',
      };

    case 'tissue-diapers':
      // Jumbo tissue / diaper multi-packs stacked 2-high
      return {
        goodsId: id, bodyKind: 'carton',
        w: 0.21, h: Math.min(0.15, available * 0.44), d: Math.min(0.15, maxSlotDepth * 0.9),
        maxStack: available >= 0.34 ? 2 : 1, pitch: 0.24,
        colors: ['#b8d2cb', '#d8cbb4', '#bdd0e0'], accentColor: '#5b827d', capColor: '#ffffff', labelColor: '#ffffff',
      };

    case 'rice-grain':
      // Plump rice sacks stacked flat 2–3 high
      return {
        goodsId: id, bodyKind: 'carton',
        w: 0.23, h: Math.min(0.082, available * 0.29), d: Math.min(0.16, maxSlotDepth * 0.9),
        maxStack: available >= 0.29 ? 3 : available >= 0.19 ? 2 : 1, pitch: 0.26,
        colors: ['#d6c5a3', '#c8b288', '#dfd4bc'], accentColor: '#8d5b3c', capColor: '#f5efe2', labelColor: '#fbf6ea',
      };

    case 'water-pack':
    default:
      // Shrink-wrapped 6-bottle water pack / beverage case stacked 2-high
      return {
        goodsId: id, bodyKind: 'carton',
        w: 0.20, h: Math.min(0.155, available * 0.45), d: Math.min(0.145, maxSlotDepth * 0.88),
        maxStack: available >= 0.34 ? 2 : 1, pitch: 0.23,
        colors: ['#7aaec4', '#5b92ad', '#93b6b0'], accentColor: '#cbe6ef', capColor: '#3a7da6', labelColor: '#f2f9fc',
      };
  }
}

interface PendingSlot {
  x: number;
  z: number;
  side: number;
  base: number;
  available: number;
  maxDepth: number;
  spec: ItemSpec;
  color: string;
  bayW: number;
  col: number;
  row: number;
  stackIndex: number;
  backRow?: boolean;
}

function appendProduct(stock: ShelfStock, s: PendingSlot, w: number, d: number, shelfTopLimit: number) {
  const { x, z, side, spec, color, stackIndex } = s;
  const maxHalfX = w / 2 - 0.004;
  const maxHalfZ = d / 2 - 0.004;
  const itemW = Math.min(spec.w, Math.max(0.02, (maxHalfX - Math.abs(x)) * 2));
  const itemD = Math.min(spec.d, Math.max(0.018, (maxHalfZ - Math.abs(z)) * 2));
  const yFloor = s.base + stackIndex * spec.h;
  const itemH = Math.min(spec.h, Math.max(0.02, shelfTopLimit - yFloor - 0.004));
  if (itemW <= 0.015 || itemD <= 0.015 || itemH <= 0.02) return false;

  const frontZ = (offset: number) => {
    const raw = z + side * offset;
    return Math.max(-maxHalfZ + 0.002, Math.min(maxHalfZ - 0.002, raw));
  };

  if (spec.bodyKind === 'bottle') {
    const r = Math.max(0.014, Math.min(itemW / 2, itemD / 2));
    const isWine = spec.goodsId === 'alcohol-tobacco';
    const isShampoo = spec.goodsId === 'home-care-small';
    const isCan = spec.goodsId === 'beverages' && itemH <= 0.14;
    const isTin = spec.goodsId === 'milk-formula' || spec.goodsId === 'coffee-tea' || (spec.goodsId === 'snacks-candy') || (spec.goodsId === 'fresh-food');
    const bodyRatio = isWine ? 0.66 : isShampoo ? 0.78 : isCan ? 0.92 : isTin ? 0.88 : 0.78;
    const bodyH = itemH * bodyRatio;
    const capH = Math.max(0.01, itemH - bodyH);

    stock.bottles.push({ at: [x, yFloor + bodyH / 2, z], size: [r, bodyH, r], color });
    if (!s.backRow || isWine || isShampoo || itemH > 0.16) {
      stock.caps.push({
        at: [x, yFloor + bodyH + capH / 2, z],
        size: [r * (isCan ? 0.94 : isTin ? 0.96 : isWine ? 0.34 : isShampoo ? 0.38 : 0.48), capH, r * (isCan ? 0.94 : isTin ? 0.96 : isWine ? 0.34 : isShampoo ? 0.38 : 0.48)],
        color: spec.capColor,
      });
    }
    if (!s.backRow && isShampoo) {
      // Pump dispenser spout pointing forward
      stock.accents.push({
        at: [x, yFloor + itemH - 0.008, frontZ(r * 0.32)],
        size: [r * 0.28, 0.01, r * 0.72],
        color: spec.capColor,
      });
    } else if (!s.backRow && isWine) {
      // Foil neck collar
      stock.accents.push({
        at: [x, yFloor + bodyH + capH * 0.45, z],
        size: [r * 0.8, capH * 0.42, r * 0.8],
        color: spec.accentColor,
      });
    }
    const labelD = 0.003;
    const lz = frontZ(r + 0.001);
    if (!s.backRow && Math.abs(lz) + labelD / 2 < d / 2) {
      stock.labels.push({
        at: [x, yFloor + bodyH * 0.54, lz],
        size: [r * 1.42, bodyH * (isCan ? 0.52 : 0.36), labelD],
        color: spec.labelColor,
      });
    }
  } else {
    const isBag = spec.goodsId === 'snacks-candy';
    const isCard = spec.goodsId === 'accessories' || spec.goodsId === 'razors-personal';
    const isRice = spec.goodsId === 'rice-grain';
    const isBook = spec.goodsId === 'stationery';
    const rot: Triple | undefined = isBag
      ? [side * -0.14, 0, 0]
      : isCard
        ? [side * -0.07, 0, 0]
        : isRice
          ? [0, ((s.col + stackIndex) % 2 === 0 ? 0.04 : -0.04), 0]
          : isBook
            ? [0, 0, (s.col % 4 === 3 ? 0.08 : 0)]
            : undefined;

    stock.cartons.push({ at: [x, yFloor + itemH / 2, z], size: [itemW, itemH, itemD], color, rot });

    const frontFace = itemD / 2 + 0.002;
    const lz = frontZ(frontFace);
    const labelW = Math.min(itemW * 0.78, Math.max(0.018, itemW - 0.01));
    if (!s.backRow && Math.abs(lz) + 0.002 < d / 2) {
      stock.labels.push({
        at: [x, yFloor + itemH * (isCard ? 0.72 : 0.55), lz],
        size: [labelW, itemH * (isCard ? 0.26 : 0.38), 0.003],
        color: spec.labelColor,
        rot,
      });
    }

    if (!s.backRow && isBag) {
      // Top & bottom crimped foil seal strips
      stock.accents.push({
        at: [x, yFloor + itemH - 0.008, frontZ(itemD * 0.14)],
        size: [itemW * 0.96, 0.014, 0.006],
        color: spec.accentColor, rot,
      });
    } else if (!s.backRow && isCard && Math.abs(lz) + 0.008 < d / 2) {
      // Raised blister bubble on lower half of card
      stock.accents.push({
        at: [x, yFloor + itemH * 0.34, frontZ(itemD / 2 + 0.006)],
        size: [itemW * 0.62, itemH * 0.4, 0.011],
        color: spec.accentColor, rot,
      });
    } else if (!s.backRow && spec.goodsId === 'pharma-otc' && Math.abs(lz) + 0.003 < d / 2) {
      // Distinct clinical pharmacy header band
      stock.accents.push({
        at: [x, yFloor + itemH * 0.82, frontZ(itemD / 2 + 0.0025)],
        size: [itemW * 0.92, itemH * 0.16, 0.003],
        color: spec.accentColor,
      });
    } else if (!s.backRow && spec.goodsId === 'detergent-jug') {
      // Jug spout cap + side handle cutout accent
      stock.caps.push({
        at: [x + itemW * 0.2, yFloor + itemH + 0.012, z],
        size: [0.018, 0.024, 0.018],
        color: spec.capColor,
      });
    } else if (!s.backRow && spec.goodsId === 'water-pack') {
      // Visible blue bottle cap tops protruding inside shrink pack
      for (const cx of [-itemW * 0.25, 0, itemW * 0.25]) {
        stock.caps.push({
          at: [x + cx, yFloor + itemH + 0.006, z],
          size: [0.014, 0.012, 0.014],
          color: spec.capColor,
        });
      }
    } else if (!s.backRow && (spec.goodsId === 'fresh-food' || spec.goodsId === 'tissue-diapers' || isRice)) {
      // Top dome lid / carry handle / stitched bag seam
      stock.accents.push({
        at: [x, yFloor + itemH + 0.004, z],
        size: [itemW * 0.88, 0.008, itemD * 0.82],
        color: spec.accentColor, rot,
      });
    }
  }

  stock.itemCount++;
  return true;
}

/** Bounded stock built once per fixture, aligned inside bays and stacked across tiers. */
export function buildShelfStock(
  w: number,
  d: number,
  shelfYs: number[],
  thickness: number,
  oneSided: boolean,
  limit: number,
  tiers?: ShelfTier[],
  dividerCount = 0,
): ShelfStock {
  const stock: ShelfStock = { cartons: [], bottles: [], caps: [], labels: [], accents: [], itemCount: 0 };
  if (limit <= 0 || w < 0.14 || d < 0.13 || shelfYs.length < 2) return stock;

  const sides = oneSided ? [1] : [-1, 1];
  const rows = shelfYs.length - 1;
  const bays = Math.max(1, dividerCount + 1);
  const postMargin = 0.038;
  const usableW = Math.max(0.06, w - postMargin * 2);
  const baySpan = usableW / bays;
  const divMargin = dividerCount > 0 ? 0.022 : 0.006;

  const frontPass: PendingSlot[] = [];
  const stackAndBackPass: PendingSlot[] = [];

  for (let row = 0; row < rows; row++) {
    const available = shelfYs[row + 1] - shelfYs[row] - thickness;
    if (available < 0.08) continue;

    const tier = tiers?.length
      ? tiers[Math.min(tiers.length - 1, Math.floor((row / Math.max(1, rows)) * tiers.length))]
      : undefined;
    const tierGoods = tier?.goodsIds
      .map((id) => GOODS_BY_ID.get(id))
      .filter((g): g is GoodsProfile => Boolean(g)) ?? [];

    const sideMaxDepth = oneSided ? d * 0.72 : d * 0.42;

    for (const side of sides) {
      for (let bay = 0; bay < bays; bay++) {
        const bayLeft = -w / 2 + postMargin + bay * baySpan + (bay > 0 ? divMargin : 0);
        const bayRight = -w / 2 + postMargin + (bay + 1) * baySpan - (bay < bays - 1 ? divMargin : 0);
        const innerBayW = bayRight - bayLeft;
        if (innerBayW < 0.06) continue;

        const leadGoods = tierGoods.length ? tierGoods[(bay + row) % tierGoods.length] : undefined;
        const baseSpec = specForGoods(leadGoods, available, sideMaxDepth, bay, row);
        const colsPerBay = Math.max(1, Math.min(18, Math.floor(innerBayW / baseSpec.pitch)));
        const colStep = innerBayW / colsPerBay;

        const maxDepthRows = sideMaxDepth >= baseSpec.d * 2.15 && (baseSpec.d <= 0.12 || oneSided) ? 2 : 1;

        for (let depthIdx = 0; depthIdx < maxDepthRows; depthIdx++) {
          const depthRatio = maxDepthRows === 1
            ? (oneSided ? 0.14 : 0.27)
            : (oneSided
                ? (depthIdx === 0 ? 0.26 : -0.14)
                : (depthIdx === 0 ? 0.34 : 0.14));
          const z = oneSided ? d * depthRatio : side * d * depthRatio;
          if (Math.abs(z) + 0.015 >= d / 2) continue;

          const blockCount = tierGoods.length > 1 && bays < tierGoods.length
            ? tierGoods.length
            : Math.max(1, Math.min(3, Math.floor(colsPerBay / 2)));

          for (let col = 0; col < colsPerBay; col++) {
            const blockIdx = Math.min(blockCount - 1, Math.floor((col * blockCount) / colsPerBay));
            const gIdx = tierGoods.length
              ? (bays >= tierGoods.length ? (bay + row) % tierGoods.length : blockIdx % tierGoods.length)
              : 0;
            const g = tierGoods[gIdx];
            const spec = specForGoods(g, available, sideMaxDepth / maxDepthRows, blockIdx + bay, row);
            const x = bayLeft + (col + 0.5) * colStep;
            if (Math.abs(x) + Math.min(spec.w, colStep * 0.85) / 2 >= w / 2) continue;

            const color = spec.colors[(blockIdx + bay + row) % spec.colors.length];
            const effectiveSpec: ItemSpec = { ...spec, w: Math.min(spec.w, colStep * 0.88) };
            const base = shelfYs[row] + thickness / 2;

            for (let stackIdx = 0; stackIdx < effectiveSpec.maxStack; stackIdx++) {
              const slot: PendingSlot = {
                x, z, side, base, available,
                maxDepth: sideMaxDepth / maxDepthRows,
                spec: effectiveSpec, color, bayW: innerBayW, col, row, stackIndex: stackIdx,
                backRow: depthIdx > 0,
              };
              if (depthIdx === 0 && stackIdx === 0) frontPass.push(slot);
              else stackAndBackPass.push(slot);
            }
          }
        }
      }
    }
  }

  for (const slot of frontPass) {
    if (stock.itemCount >= limit) break;
    appendProduct(stock, slot, w, d, slot.base + slot.available);
  }
  for (const slot of stackAndBackPass) {
    if (stock.itemCount >= limit) break;
    appendProduct(stock, slot, w, d, slot.base + slot.available);
  }

  return stock;
}

let cachedBottleGeo: LatheGeometry | null = null;
function getSharedBottleGeometry(): LatheGeometry {
  if (!cachedBottleGeo) {
    const profile: [number, number][] = [
      [0.0, -0.5],
      [0.95, -0.5],
      [1.0, 0.18],
      [0.82, 0.3],
      [0.42, 0.5],
      [0.0, 0.5],
    ];
    cachedBottleGeo = new LatheGeometry(profile.map(([x, y]) => new Vector2(x, y)), 7);
    cachedBottleGeo.dispose = () => {};
  }
  return cachedBottleGeo;
}

let cachedLabelTex: Texture | null | undefined;
function getSharedLabelTexture(): Texture | null {
  if (cachedLabelTex === undefined) {
    cachedLabelTex = createPackagingLabelTexture();
    if (cachedLabelTex) cachedLabelTex.dispose = () => {};
  }
  return cachedLabelTex;
}

export interface ObstacleProductBatchItem {
  stock: ShelfStock;
  cx: number;
  cz: number;
  yaw: number;
  offsetZ: number;
}

export function mergeFloorShelfStock(items: ObstacleProductBatchItem[]): ShelfStock {
  const merged: ShelfStock = { cartons: [], bottles: [], caps: [], labels: [], accents: [], itemCount: 0 };
  const qYaw = new Quaternion();
  const qPart = new Quaternion();
  const euler = new Euler();
  const yAxis = new Vector3(0, 1, 0);

  const transformList = (
    src: ProductPart[],
    dst: ProductPart[],
    cx: number,
    cz: number,
    cos: number,
    sin: number,
    offsetZ: number
  ) => {
    for (const part of src) {
      const lx = part.at[0];
      const ly = part.at[1];
      const lz = part.at[2] + offsetZ;
      const wx = cx + lx * cos + lz * sin;
      const wz = cz - lx * sin + lz * cos;
      if (part.rot) {
        euler.set(part.rot[0], part.rot[1], part.rot[2], 'XYZ');
        qPart.setFromEuler(euler);
        qPart.premultiply(qYaw);
      } else {
        qPart.copy(qYaw);
      }
      dst.push({
        at: [wx, ly, wz],
        size: part.size,
        color: part.color,
        quat: [qPart.x, qPart.y, qPart.z, qPart.w],
      });
    }
  };

  for (const item of items) {
    const cos = Math.cos(item.yaw);
    const sin = Math.sin(item.yaw);
    qYaw.setFromAxisAngle(yAxis, item.yaw);
    transformList(item.stock.cartons, merged.cartons, item.cx, item.cz, cos, sin, item.offsetZ);
    transformList(item.stock.bottles, merged.bottles, item.cx, item.cz, cos, sin, item.offsetZ);
    transformList(item.stock.caps, merged.caps, item.cx, item.cz, cos, sin, item.offsetZ);
    transformList(item.stock.labels, merged.labels, item.cx, item.cz, cos, sin, item.offsetZ);
    transformList(item.stock.accents, merged.accents, item.cx, item.cz, cos, sin, item.offsetZ);
    merged.itemCount += item.stock.itemCount;
  }
  return merged;
}

function ProductInstances({
  parts,
  cylindrical = false,
  geometry,
  map = null,
  roughness = 0.73,
  metalness = 0.02,
  receiveShadow = false,
}: {
  parts: ProductPart[];
  cylindrical?: boolean;
  geometry?: BufferGeometry;
  map?: Texture | null;
  roughness?: number;
  metalness?: number;
  receiveShadow?: boolean;
}) {
  const ref = useRef<InstancedMesh>(null);
  const resolvedGeo = geometry ?? (cylindrical ? UNIT_CYL_8 : UNIT_BOX);
  const sharedMat = useMemo(
    () => getSharedStandardMaterial({ color: '#ffffff', map, roughness, metalness }),
    [map, roughness, metalness]
  );

  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const item = new Object3D();
    const color = new Color();
    parts.forEach((part, index) => {
      item.position.set(...part.at);
      if (part.quat) item.quaternion.set(...part.quat);
      else if (part.rot) item.rotation.set(...part.rot);
      else item.rotation.set(0, 0, 0);
      item.scale.set(...part.size);
      item.updateMatrix();
      mesh.setMatrixAt(index, item.matrix);
      mesh.setColorAt(index, color.set(part.color));
    });
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    mesh.computeBoundingSphere();
  }, [parts]);

  if (!parts.length) return null;
  return (
    <instancedMesh
      ref={ref}
      args={[resolvedGeo, sharedMat, parts.length]}
      receiveShadow={receiveShadow}
    />
  );
}

export const FloorShelfProducts3D = memo(function FloorShelfProducts3D({ stock }: { stock: ShelfStock }) {
  const bottleGeo = useMemo(() => getSharedBottleGeometry(), []);
  const labelTex = useMemo(() => getSharedLabelTexture(), []);
  return (
    <group>
      <ProductInstances parts={stock.cartons} roughness={0.68} metalness={0.04} receiveShadow />
      <ProductInstances parts={stock.bottles} geometry={bottleGeo} roughness={0.24} metalness={0.14} receiveShadow />
      <ProductInstances parts={stock.caps} cylindrical roughness={0.34} metalness={0.24} />
      <ProductInstances parts={stock.labels} map={labelTex} roughness={0.56} metalness={0.02} />
      <ProductInstances parts={stock.accents} roughness={0.42} metalness={0.16} />
    </group>
  );
});

export function ShelfProducts3D({ w, d, shelfYs, thickness, oneSided, limit = Number.POSITIVE_INFINITY, tiers, dividerCount = 0 }: {
  w: number; d: number; shelfYs: number[]; thickness: number; oneSided: boolean; limit?: number; tiers?: ShelfTier[]; dividerCount?: number;
}) {
  const stock = useMemo(
    () => buildShelfStock(w, d, shelfYs, thickness, oneSided, Math.max(0, limit), tiers, dividerCount),
    [w, d, shelfYs, thickness, oneSided, limit, tiers, dividerCount],
  );
  return <FloorShelfProducts3D stock={stock} />;
}
