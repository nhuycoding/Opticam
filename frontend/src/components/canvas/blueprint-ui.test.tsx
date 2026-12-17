import { act, create, type ReactTestInstance } from 'react-test-renderer';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ObstacleNode } from './ObstacleNode';
import { createContainedWizardWall, CustomLayoutModal, type CustomBuilderDraft } from '../CustomLayoutModal';
import { footprintFits } from '../../core/footprint';
import { exportBundle, normalizeLayout, parseBundle } from '../../core/io';
import type { Layout, Obstacle } from '../../types';

vi.mock('react-konva', () => Object.fromEntries(['Group', 'Circle', 'Line', 'Rect', 'Shape', 'Text'].map(name => [name, name.toLowerCase()])));

const findText = (n: ReactTestInstance | string): string =>
  typeof n === 'string' ? n : n.children.map(findText).join('');

describe('Blueprint UI downstream components', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('keeps custom polygon obstacles clickable (listening=true) and renders unrotated vertical doors', () => {
    const polyCounter: Obstacle = {
      id: 'POLY-1',
      type: 'pos',
      fixture: 'food-counter',
      label: 'L Counter',
      x: 1,
      y: 1,
      w: 3,
      h: 3,
      elev: 1.1,
      angle: 0,
      polygon: [[0, 0], [1, 0], [1, 2], [3, 2], [3, 3], [0, 3]],
    };
    let r1!: ReturnType<typeof create>;
    act(() => {
      r1 = create(
        <ObstacleNode
          obs={polyCounter}
          all={[polyCounter]}
          ppm={68}
          roomW={10}
          roomH={8}
          grid={0.5}
          selected={false}
          onSelect={vi.fn()}
          onObstacle={vi.fn()}
        />,
      );
    });
    try {
      const groups = r1.root.findAllByType('group');
      expect(groups.length).toBeGreaterThanOrEqual(2);
      expect(groups[1].props.listening).toBe(true);
    } finally {
      act(() => r1.unmount());
    }

    const vertDoor: Obstacle = {
      id: 'DOOR-V',
      type: 'entrance',
      label: 'Side Door',
      x: 0,
      y: 2,
      w: 0.25,
      h: 1.4,
      elev: 2.2,
      angle: 0,
    };
    let r2!: ReturnType<typeof create>;
    act(() => {
      r2 = create(
        <ObstacleNode
          obs={vertDoor}
          all={[vertDoor]}
          ppm={68}
          roomW={10}
          roomH={8}
          grid={0.5}
          selected={false}
          onSelect={vi.fn()}
          onObstacle={vi.fn()}
        />,
      );
    });
    try {
      const rects = r2.root.findAllByType('rect');
      // Cutout rect widens horizontally (wPx + 22) around vertical wall edge instead of top/bottom
      expect(rects[0].props.x).toBe(-11);
      expect(rects[0].props.y).toBe(0);
    } finally {
      act(() => r2.unmount());
    }
  });

  it('fetches preview & page switcher for multi-page PDF and avoids Escape stale closure', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          pageCount: 3,
          recommendedPage: 1,
          pageIndex: 1,
          widthPx: 800,
          heightPx: 600,
          previewDataUrl: 'data:image/jpeg;base64,ZmFrZQ==',
          format: 'pdf',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    const listeners = new Map<string, (e: any) => void>();
    vi.stubGlobal('window', {
      addEventListener: (ev: string, fn: (e: any) => void) => listeners.set(ev, fn),
      removeEventListener: (ev: string) => listeners.delete(ev),
      setTimeout: globalThis.setTimeout.bind(globalThis),
      clearTimeout: globalThis.clearTimeout.bind(globalThis),
    });

    const onSaveDraft = vi.fn();
    const onCancel = vi.fn();
    let r!: ReturnType<typeof create>;
    act(() => {
      r = create(
        <CustomLayoutModal
          onSaveDraft={onSaveDraft}
          onCancel={onCancel}
          onCreate={vi.fn()}
          onStartPolygonDraw={vi.fn()}
        />,
      );
    });
    try {
      const bpTab = r.root.findAllByType('button').find((b) => findText(b).includes('Từ Bản vẽ'))!;
      act(() => { bpTab.props.onClick(); });

      const fileInput = r.root.findByProps({ type: 'file' });
      const pdfFile = new File([new Uint8Array([37, 80, 68, 70])], 'floors.pdf', { type: 'application/pdf' });
      await act(async () => {
        fileInput.props.onChange({ target: { files: [pdfFile] } });
        await Promise.resolve();
        await Promise.resolve();
      });

      expect(fetchSpy).toHaveBeenCalledWith(
        '/api/v1/import/blueprint/preview',
        expect.objectContaining({ method: 'POST' }),
      );
      const pageSelect = r.root.findByProps({ 'aria-label': 'Chọn trang PDF' });
      expect(pageSelect.props.value).toBe(1);

      // Update optional width input, then trigger Escape via window keydown listener
      const widthInput = r.root.findAllByProps({ placeholder: 'Tự nhận diện' })[0];
      act(() => { widthInput.props.onChange({ target: { value: '24.5' } }); });

      const onKeyDown = listeners.get('keydown');
      expect(onKeyDown).toBeDefined();
      act(() => { onKeyDown!({ key: 'Escape', preventDefault: vi.fn() }); });

      expect(onCancel).toHaveBeenCalledTimes(1);
      expect(onSaveDraft).toHaveBeenCalledWith(
        expect.objectContaining({
          modalTab: 'blueprint',
          bpWidthOpt: '24.5',
          bpPageCount: 3,
          bpPageIndex: 1,
        }),
      );
    } finally {
      act(() => r.unmount());
      vi.unstubAllGlobals();
    }
  });

  it('shows rotate control on interior doors and hides it on exterior doors', () => {
    const interiorDoor: Obstacle = {
      id: 'DOOR-INT',
      type: 'entrance',
      label: 'Interior Door',
      x: 4,
      y: 4,
      w: 0.9,
      h: 0.2,
      elev: 2.2,
      angle: 0,
    };
    const exteriorDoor: Obstacle = {
      id: 'DOOR-EXT',
      type: 'entrance',
      label: 'Front Door',
      x: 4,
      y: 0,
      w: 0.9,
      h: 0.2,
      elev: 2.2,
      angle: 0,
    };

    let rInt!: ReturnType<typeof create>;
    act(() => {
      rInt = create(
        <ObstacleNode
          obs={interiorDoor}
          all={[interiorDoor]}
          ppm={68}
          roomW={10}
          roomH={8}
          grid={0.5}
          selected={true}
          onSelect={vi.fn()}
          onObstacle={vi.fn()}
          onRotate={vi.fn()}
        />,
      );
    });
    try {
      expect(rInt.root.findAllByProps({ name: 'obstacle-rotate-control' })).toHaveLength(1);
    } finally {
      act(() => rInt.unmount());
    }

    let rExt!: ReturnType<typeof create>;
    act(() => {
      rExt = create(
        <ObstacleNode
          obs={exteriorDoor}
          all={[exteriorDoor]}
          ppm={68}
          roomW={10}
          roomH={8}
          grid={0.5}
          selected={true}
          onSelect={vi.fn()}
          onObstacle={vi.fn()}
          onRotate={vi.fn()}
        />,
      );
    });
    try {
      expect(rExt.root.findAllByProps({ name: 'obstacle-rotate-control' })).toHaveLength(0);
    } finally {
      act(() => rExt.unmount());
    }
  });

  it('contains wizard-drawn walls inside concave L-shaped floorPolygon and round-trips cleanly through normalizeLayout', () => {
    const lPoly: [number, number][] = [[0, 0], [6, 0], [6, 5], [12, 5], [12, 10], [0, 10]];
    const baseL: Layout = {
      version: '1.0',
      name: 'Concave L Blueprint',
      widthM: 12,
      heightM: 10,
      gridM: 0.5,
      pixelsPerMeter: 68,
      targetHeight: 1.6,
      ceilingHeight: 3.2,
      floorPolygon: lPoly,
      obstacles: [
        {
          id: 'IMP-1',
          type: 'pos',
          label: 'Cashier',
          x: 1,
          y: 6,
          w: 2,
          h: 0.8,
          elev: 1.1,
          angle: 0,
        },
      ],
      risk: {},
      riskStrokes: [],
      cameras: [],
    };

    // 1. Unit tests on createContainedWizardWall
    // Wall crossing from inside L (3, 2) into top-right exterior notch (9, 2) -> clamped to x <= 6
    const clampedWall = createContainedWizardWall(baseL, 3, 2, 9, 2, 3.2, 'W-CLAMP');
    expect(clampedWall).not.toBeNull();
    expect(footprintFits(clampedWall!, lPoly)).toBe(true);
    expect(clampedWall!.x + clampedWall!.w).toBeLessThanOrEqual(6.001);

    // Wall drawn entirely inside the top-right exterior notch (7.5, 1) -> (11, 1) -> rejected
    expect(createContainedWizardWall(baseL, 7.5, 1, 11, 1, 3.2, 'W-OUT')).toBeNull();

    // Wall drawn right along the L-notch boundary edge (6, 1) -> (6, 4) -> nudged inward so thickness fits inside L
    const edgeWall = createContainedWizardWall(baseL, 6, 1, 6, 4, 3.2, 'W-EDGE');
    expect(edgeWall).not.toBeNull();
    expect(footprintFits(edgeWall!, lPoly)).toBe(true);

    // Diagonal wall crossing the notch boundary (1, 6) -> (8, 3) -> clipped & trimmed inside L
    const diagWall = createContainedWizardWall(baseL, 1, 6, 8, 3, 3.2, 'W-DIAG');
    expect(diagWall).not.toBeNull();
    expect(footprintFits(diagWall!, lPoly)).toBe(true);

    // 2. End-to-end CustomLayoutModal draw-wall + submitBuilder + normalizeLayout/parseBundle round-trip
    const draft: CustomBuilderDraft = {
      modalTab: 'blueprint',
      name: 'L Blueprint',
      shape: 'rect',
      widthM: 12,
      heightM: 10,
      ceilingHeight: 3.2,
      gridM: 0.5,
      turns90: 0,
      starterKit: 'empty',
      bpFile: new File([new Uint8Array([137, 80, 78, 71])], 'lshape.png', { type: 'image/png' }),
      bpWidthOpt: '',
      bpHeightOpt: '',
      bpCalPts: [],
      bpCalMeters: '5',
      bpCalUnit: 'm',
      keepUnderlay: false,
      photoFiles: [],
      activePhotoIdx: 0,
      phWidthOpt: '',
      phHeightOpt: '',
      phCalPts: [],
      phCalMeters: '3',
      phCalUnit: 'm',
      importedResult: {
        layout: baseL,
        meta: { mode: 'local-opencv', confidence: 0.85, warnings: [] },
      },
      selectedWizardRoomId: null,
    };

    const onCreate = vi.fn();
    let r!: ReturnType<typeof create>;
    act(() => {
      r = create(
        <CustomLayoutModal
          draft={draft}
          onCancel={vi.fn()}
          onCreate={onCreate}
          onStartPolygonDraw={vi.fn()}
        />,
        {
          createNodeMock: (el) => {
            if (el.type === 'svg') {
              // pad=1.4 -> vbW=14.8, vbH=12.8; map 1px = 0.01m so (x+1.4)*100 client coords
              return {
                getBoundingClientRect: () => ({ left: 0, top: 0, width: 1480, height: 1280 }),
                setPointerCapture: () => {},
              };
            }
            if (el.type === 'button') return { focus: () => {} };
            return null;
          },
        },
      );
    });
    try {
      // Verify bpCalMeters allows imperial values > 150 (max="1500")
      const calInput = r.root.findByProps({ 'aria-label': 'Chiều dài chuẩn' });
      expect(calInput.props.max).toBe('1500');

      const drawWallBtn = r.root.findAllByType('button').find((b) => findText(b).includes('Vẽ tường'))!;
      act(() => { drawWallBtn.props.onClick(); });

      const previewSvg = r.root.findByProps({ 'aria-label': 'Xem trước mặt bằng' });
      // Drag from inside L (3, 2) into exterior notch (9, 2) -> clamped wall added
      act(() => { previewSvg.props.onPointerDown({ clientX: (3 + 1.4) * 100, clientY: (2 + 1.4) * 100, pointerId: 1, currentTarget: { setPointerCapture: vi.fn() } }); });
      act(() => { previewSvg.props.onPointerMove({ clientX: (9 + 1.4) * 100, clientY: (2 + 1.4) * 100 }); });
      act(() => { previewSvg.props.onPointerUp(); });

      // Drag completely inside exterior notch (8, 1) -> (11, 1) -> rejected (count stays 2)
      act(() => { previewSvg.props.onPointerDown({ clientX: (8 + 1.4) * 100, clientY: (1 + 1.4) * 100, pointerId: 1, currentTarget: { setPointerCapture: vi.fn() } }); });
      act(() => { previewSvg.props.onPointerMove({ clientX: (11 + 1.4) * 100, clientY: (1 + 1.4) * 100 }); });
      act(() => { previewSvg.props.onPointerUp(); });

      const applyBtn = r.root.findAllByType('button').find((b) => findText(b).includes('Áp dụng vào mặt bằng'))!;
      act(() => { applyBtn.props.onClick(); });

      expect(onCreate).toHaveBeenCalledTimes(1);
      const built = onCreate.mock.calls[0][0];
      expect(built.layout.obstacles).toHaveLength(2);
      expect(built.layout.obstacles.every((o: Obstacle) => footprintFits(o, lPoly))).toBe(true);

      // Must pass normalizeLayout and App.tsx autosave/reload (exportBundle -> parseBundle) cleanly
      const normalized = normalizeLayout(built.layout);
      expect(normalized.obstacles).toHaveLength(2);
      const reloaded = parseBundle(
        exportBundle(normalized, { red: 0, yellow: 0, redMinPpm: 0, weighted: 0, cams: 0, ms: 0 }),
      );
      expect(reloaded.obstacles).toHaveLength(2);
      expect(reloaded.floorPolygon).toEqual(lPoly);
    } finally {
      act(() => r.unmount());
    }
  });
});
