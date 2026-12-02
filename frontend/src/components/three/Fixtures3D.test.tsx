import { act, create } from 'react-test-renderer';
import { describe, expect, it, vi } from 'vitest';
import { Block, Cyl, Fixture3D } from './Fixtures3D';
import { findNearbySeat, PersonModel3D } from './PersonModel3D';
import { canPlacePerson, findCashierSpot } from '../../core/person';
import type { Obstacle, ShelfTier } from '../../types';
import { GOODS_CATALOG } from '../../core/craved';
import { buildShelfStock } from './ShelfProducts3D';
import { createPackagingLabelTexture, createSoftShadowTexture } from './proceduralTextures';

describe.each(['fridge', 'freezer'] as const)('%s roof geometry', fixture => {
  it.each([0.1, 0.9, 2.1, 3])('has one exposed top at height %s m', height => {
    const obstacle: Obstacle = { id: 'cabinet', type: 'shelf', fixture, label: 'Tủ', x: 1, y: 1, w: 2, h: 0.7, elev: height, angle: 15 };
    let renderer!: ReturnType<typeof create>;
    act(() => { renderer = create(<Fixture3D obstacle={obstacle} selected={false} outline={[[0, 0], [10, 0], [10, 6], [0, 6]]} onSelect={vi.fn()} />); });
    try {
      const blocks = renderer.root.findAllByType(Block);
      const body = blocks.find(block => block.props.color === '#c9d6d4')!.props;
      const cap = blocks.find(block => block.props.color === '#728c88')!.props;
      const bodyTop = body.at[1] + body.size[1] / 2;
      const capBottom = cap.at[1] - cap.size[1] / 2;
      const capTop = cap.at[1] + cap.size[1] / 2;
      expect(body.size[1]).toBeGreaterThan(0);
      expect(bodyTop).toBeCloseTo(capBottom);
      expect(bodyTop).toBeLessThan(capTop - 0.01);
      expect(capTop).toBeCloseTo(height);
    } finally { act(() => renderer.unmount()); }
  });
});

describe('shelf product budget', () => {
  it.each([8, 24, 72])('fits items inside shelves with a %s product limit', limit => {
    const stock = buildShelfStock(4, 0.6, [0.15, 0.55, 0.95, 1.35, 1.8], 0.035, false, limit);
    expect(stock.itemCount).toBeGreaterThan(0);
    expect(stock.itemCount).toBeLessThanOrEqual(limit);
    expect(stock.cartons.length + stock.bottles.length).toBe(stock.itemCount);
    for (const part of [...stock.cartons, ...stock.bottles, ...stock.caps, ...stock.labels]) {
      expect(part.size.every(dimension => dimension > 0)).toBe(true);
      expect(Math.abs(part.at[0]) + part.size[0] / 2).toBeLessThan(2);
      expect(part.at[1]).toBeLessThan(1.8);
      expect(Math.abs(part.at[2])).toBeLessThan(0.3);
    }
  });

  it('omits stock on shelves too low or shallow to hold products', () => {
    expect(buildShelfStock(0.2, 0.1, [0.01, 0.03], 0.001, true, 72).itemCount).toBe(0);
  });

  it('stocks user-chosen CRAVED goods cleanly per tier, stacks items, and avoids bay dividers', () => {
    const shelfYs = [0.12, 0.52, 0.92, 1.32, 1.78];
    const tiers: ShelfTier[] = [
      { id: 't1', name: 'Bottom', zMin: 0.12, zMax: 0.52, goodsIds: ['rice-grain'] },
      { id: 't2', name: 'Hand', zMin: 0.52, zMax: 0.92, goodsIds: ['pharma-otc'] },
      { id: 't3', name: 'Chest', zMin: 0.92, zMax: 1.32, goodsIds: ['snacks-candy'] },
      { id: 't4', name: 'Eye', zMin: 1.32, zMax: 1.78, goodsIds: ['beverages'] },
    ];
    const stock = buildShelfStock(3.0, 0.5, shelfYs, 0.03, true, 360, tiers, 2);
    expect(stock.itemCount).toBeGreaterThan(40);
    expect(stock.cartons.length + stock.bottles.length).toBe(stock.itemCount);
    // Bay dividers at -0.5 and +0.5 must not be clipped by products
    const divXs = [-0.5, 0.5];
    for (const part of [...stock.cartons, ...stock.bottles]) {
      for (const divX of divXs) {
        expect(Math.abs(part.at[0] - divX)).toBeGreaterThan(0.012);
      }
    }
    // Stacked tiers place upper-layer items cleanly above the base deck
    expect(stock.cartons.some(p => p.at[1] > 0.22 && p.at[1] < 0.49)).toBe(true);
    // Every goods profile in GOODS_CATALOG builds valid geometry without throwing
    for (const goods of GOODS_CATALOG) {
      const gStock = buildShelfStock(1.6, 0.5, [0.12, 0.55, 0.98], 0.03, true, 120, [
        { id: 't1', name: 'T1', zMin: 0.12, zMax: 0.55, goodsIds: [goods.id] },
        { id: 't2', name: 'T2', zMin: 0.55, zMax: 0.98, goodsIds: [goods.id] },
      ], 0);
      expect(gStock.itemCount, goods.id).toBeGreaterThan(0);
    }
  });
});

describe('convenience-store 3D furniture geometry', () => {
  it('places snack-bar countertop equipment cleanly without overlapping blocks', () => {
    const obstacle: Obstacle = { id: 'snack-1', type: 'shelf', fixture: 'snack-bar', label: 'Quầy cà phê & đồ nóng', x: 1, y: 1, w: 2.2, h: 0.65, elev: 1.05, angle: 0 };
    let renderer!: ReturnType<typeof create>;
    act(() => { renderer = create(<Fixture3D obstacle={obstacle} selected={false} outline={[[0, 0], [10, 0], [10, 6], [0, 6]]} onSelect={vi.fn()} />); });
    try {
      const blocks = renderer.root.findAllByType(Block).map(b => b.props);
      // Deck blocks stop at y <= deckH (~0.903); equipment sits above deckH (y > 0.903)
      const deckH = Math.min(0.92, 1.05 * 0.85);
      const topBlocks = blocks.filter(b => b.at[1] - b.size[1] / 2 >= deckH - 1e-4);
      // Verify espresso unit, heated steamer case, and cup caddy occupy disjoint X intervals
      const espresso = topBlocks.find(b => b.color === '#495953')!;
      const steamer = topBlocks.find(b => b.color === '#7c5b43')!;
      const caddy = topBlocks.find(b => b.color === '#e6decb')!;
      expect(espresso && steamer && caddy).toBeTruthy();
      expect(espresso.at[0] + espresso.size[0] / 2).toBeLessThan(steamer.at[0] - steamer.size[0] / 2);
      expect(steamer.at[0] + steamer.size[0] / 2).toBeLessThan(caddy.at[0] - caddy.size[0] / 2);
    } finally { act(() => renderer.unmount()); }
  });

  it.each(['snack-bar', 'bakery-case', 'chair', 'atm', 'basket-stand', 'checkout-rack', 'endcap'] as const)('renders dedicated 3D geometry for %s', fixture => {
    const obstacle: Obstacle = { id: `fix-${fixture}`, type: 'shelf', fixture, label: fixture, x: 2, y: 2, w: 1.0, h: 0.55, elev: 1.15, angle: 0 };
    let renderer!: ReturnType<typeof create>;
    act(() => { renderer = create(<Fixture3D obstacle={obstacle} selected={false} outline={[[0, 0], [10, 0], [10, 6], [0, 6]]} onSelect={vi.fn()} />); });
    try {
      const partCount = renderer.root.findAllByType(Block).length + renderer.root.findAllByType(Cyl).length;
      expect(partCount).toBeGreaterThanOrEqual(4);
    } finally { act(() => renderer.unmount()); }
  });

  it('dresses people stationed near POS counters in store apron and cap', () => {
    const pos: Obstacle = { id: 'pos-1', type: 'pos', label: 'POS', x: 1, y: 1, w: 1.8, h: 0.7, elev: 1.0, angle: 0 };
    let staffRenderer!: ReturnType<typeof create>;
    let shopperRenderer!: ReturnType<typeof create>;
    act(() => {
      staffRenderer = create(<PersonModel3D person={{ id: 'P1', x: 1.8, y: 2.1 }} obstacles={[pos]} selected={false} onSelect={vi.fn()} />);
      shopperRenderer = create(<PersonModel3D person={{ id: 'P1', x: 6.5, y: 5.5 }} obstacles={[pos]} selected={false} onSelect={vi.fn()} />);
    });
    try {
      const apronColor = (node: ReturnType<typeof create>) => node.root.findAllByType('meshStandardMaterial' as any).some(m => m.props.color === '#2b453d');
      expect(apronColor(staffRenderer)).toBe(true);
      expect(apronColor(shopperRenderer)).toBe(false);
    } finally {
      act(() => { staffRenderer.unmount(); shopperRenderer.unmount(); });
    }
  });

  it('renders dedicated 3D subtypes for restroom toilet, slush freezer, and open grab-and-go chiller', () => {
    const outline: [number, number][] = [[0, 0], [10, 0], [10, 6], [0, 6]];
    const toilet: Obstacle = { id: 'wc-1', type: 'shelf', fixture: 'food-counter', label: 'Toilet', x: 1, y: 1, w: 0.55, h: 0.65, elev: 0.65, angle: 0 };
    const slush: Obstacle = { id: 'slush-1', type: 'shelf', fixture: 'freezer', label: 'Frozen Beverages', x: 3, y: 1, w: 1.1, h: 1.6, elev: 1.1, angle: 0 };
    const openChiller: Obstacle = { id: 'open-1', type: 'shelf', fixture: 'fridge', label: 'Tủ mở Salad & Sushi', x: 5, y: 1, w: 0.65, h: 1.25, elev: 1.85, angle: 0 };
    let rToilet!: ReturnType<typeof create>, rSlush!: ReturnType<typeof create>, rOpen!: ReturnType<typeof create>;
    act(() => {
      rToilet = create(<Fixture3D obstacle={toilet} selected={false} outline={outline} onSelect={vi.fn()} />);
      rSlush = create(<Fixture3D obstacle={slush} selected={false} outline={outline} onSelect={vi.fn()} />);
      rOpen = create(<Fixture3D obstacle={openChiller} selected={false} outline={outline} onSelect={vi.fn()} />);
    });
    try {
      expect(rToilet.root.findAllByType(Block).some(b => b.props.color === '#ffffff')).toBe(true);
      expect(rSlush.root.findAllByType(Block).some(b => b.props.opacity === 0.78)).toBe(true);
      expect(rOpen.root.findAllByType(Block).some(b => b.props.opacity === 0.22)).toBe(false);
    } finally {
      act(() => { rToilet.unmount(); rSlush.unmount(); rOpen.unmount(); });
    }
  });

  it('renders a curved glass dome on bakery cases and builds procedural shadow & label textures under minimal canvas stubs', () => {
    const bakery: Obstacle = { id: 'bak-1', type: 'shelf', fixture: 'bakery-case', label: 'Tủ bánh', x: 1, y: 1, w: 1.2, h: 0.65, elev: 1.25, angle: 0 };
    let renderer!: ReturnType<typeof create>;
    act(() => { renderer = create(<Fixture3D obstacle={bakery} selected={false} outline={[[0, 0], [10, 0], [10, 6], [0, 6]]} onSelect={vi.fn()} />); });
    try {
      const dome = renderer.root.findAllByType('cylinderGeometry' as any).find(g => g.props.args?.[7] === Math.PI);
      expect(dome).toBeTruthy();
    } finally {
      act(() => renderer.unmount());
    }

    const fakeCtx: Record<string, unknown> = { fillStyle: '' };
    for (const method of ['clearRect', 'fillRect']) fakeCtx[method] = vi.fn();
    vi.stubGlobal('document', { createElement: () => ({ width: 0, height: 0, getContext: () => fakeCtx }) });
    try {
      expect(createSoftShadowTexture()).toBeTruthy();
      expect(createPackagingLabelTexture()).toBeTruthy();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('keeps shared shelf block and bottle geometries intact across unmounts', () => {
    const shelf: Obstacle = { id: 'sh-1', type: 'shelf', fixture: 'gondola', label: 'Kệ', x: 1, y: 1, w: 1.8, h: 0.6, elev: 1.8, angle: 0 };
    let renderer!: ReturnType<typeof create>;
    act(() => { renderer = create(<Fixture3D obstacle={shelf} selected={false} outline={[[0, 0], [10, 0], [10, 6], [0, 6]]} onSelect={vi.fn()} />); });
    try {
      const boxMesh = renderer.root.findAllByType('mesh' as any).find(m => m.props.geometry);
      expect(boxMesh).toBeTruthy();
      const onDispose = vi.fn();
      boxMesh!.props.geometry.addEventListener('dispose', onDispose);
      boxMesh!.props.geometry.dispose();
      expect(onDispose).not.toHaveBeenCalled();

      const instancedMeshes = renderer.root.findAllByType('instancedMesh' as any);
      expect(instancedMeshes.length).toBeGreaterThanOrEqual(2);
      const bottleMesh = instancedMeshes.find(m => m.props.args?.[0]);
      expect(bottleMesh).toBeTruthy();
      const onBottleDispose = vi.fn();
      bottleMesh!.props.args[0].addEventListener('dispose', onBottleDispose);
      bottleMesh!.props.args[0].dispose();
      expect(onBottleDispose).not.toHaveBeenCalled();
    } finally {
      act(() => renderer.unmount());
    }
  });

  it('allows placing a shopper on a chair or waiting bench and bends legs into a seated pose', () => {
    const chair: Obstacle = { id: 'ch-1', type: 'shelf', fixture: 'chair', label: 'Ghế', x: 2, y: 2, w: 0.5, h: 0.5, elev: 0.78, angle: 0 };
    const shelf: Obstacle = { id: 'sh-1', type: 'shelf', fixture: 'gondola', label: 'Kệ', x: 5, y: 2, w: 1.4, h: 0.6, elev: 1.6, angle: 0 };
    expect(canPlacePerson(2.25, 2.25, 10, 6, [chair, shelf])).toBe(true);
    expect(canPlacePerson(5.7, 2.3, 10, 6, [chair, shelf])).toBe(false);

    const seat = findNearbySeat({ id: 'P-sit', x: 2.3, y: 2.2 }, [chair, shelf]);
    expect(seat).not.toBeNull();
    expect(seat!.x).toBeCloseTo(2.25);
    expect(seat!.y).toBeCloseTo(2.25);
    expect(seat!.seatY).toBeGreaterThan(0.4);
    expect(findNearbySeat({ id: 'P-stand', x: 2.3, y: 2.2, posture: 'standing' }, [chair])).toBeNull();

    let seatedRenderer!: ReturnType<typeof create>;
    act(() => {
      seatedRenderer = create(<PersonModel3D person={{ id: 'P-sit', x: 2.3, y: 2.2 }} obstacles={[chair]} selected={false} onSelect={vi.fn()} />);
    });
    try {
      const bentThighs = seatedRenderer.root.findAllByType('group' as any).filter(
        (g) => Array.isArray(g.props.rotation) && typeof g.props.rotation[0] === 'number' && g.props.rotation[0] < -1.2
      );
      expect(bentThighs.length).toBeGreaterThanOrEqual(2);
    } finally {
      act(() => seatedRenderer.unmount());
    }
  });

  it('supports explicit cashier placement near POS and wears staff apron regardless of distance', () => {
    const pos: Obstacle = { id: 'pos-1', type: 'pos', label: 'POS', x: 1, y: 1.5, w: 1.8, h: 0.7, elev: 1.0, angle: 0 };
    const spot = findCashierSpot(10, 6, [pos], []);
    expect(spot).not.toBeNull();
    expect(canPlacePerson(spot![0], spot![1], 10, 6, [pos])).toBe(true);
    expect(Math.hypot(spot![0] - 1.9, spot![1] - 1.85)).toBeLessThan(1.5);

    let cashierRenderer!: ReturnType<typeof create>;
    let explicitShopperRenderer!: ReturnType<typeof create>;
    act(() => {
      cashierRenderer = create(<PersonModel3D person={{ id: 'P-cash', x: 7.5, y: 4.5, role: 'cashier' }} obstacles={[pos]} selected={false} onSelect={vi.fn()} />);
      explicitShopperRenderer = create(<PersonModel3D person={{ id: 'P-shop', x: 1.8, y: 2.5, role: 'shopper' }} obstacles={[pos]} selected={false} onSelect={vi.fn()} />);
    });
    try {
      const hasApron = (node: ReturnType<typeof create>) =>
        node.root.findAllByType('meshStandardMaterial' as any).some((m) => m.props.color === '#2b453d');
      expect(hasApron(cashierRenderer)).toBe(true);
      expect(hasApron(explicitShopperRenderer)).toBe(false);
    } finally {
      act(() => { cashierRenderer.unmount(); explicitShopperRenderer.unmount(); });
    }
  });
});
