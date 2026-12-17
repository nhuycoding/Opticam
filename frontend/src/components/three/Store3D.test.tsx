import { act, create, type ReactTestRenderer } from 'react-test-renderer';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Store3D from './Store3D';
import { StoreScene, type StoreSceneProps } from './StoreScene';
import { PRESETS } from '../../data/presets';

vi.mock('@react-three/fiber', () => ({
  Canvas: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  useThree: (selector: (state: any) => unknown) => selector({ gl: { domElement: { addEventListener: vi.fn(), removeEventListener: vi.fn() } } })
}));
vi.mock('./StoreScene', () => ({ StoreScene: () => null }));
let renderer: ReactTestRenderer;
beforeEach(() => { vi.stubGlobal('window', { addEventListener: vi.fn(), removeEventListener: vi.fn() }); vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} }); });
afterEach(() => { if (renderer) act(() => renderer.unmount()); vi.unstubAllGlobals(); });

const CAMERA = { id: 'CAM-01', x: 0, y: 0, pan: 45, height: 2.4, fov: 85, res: 2560, range: 12 };
function props() {
  return {
    layout: { ...PRESETS[0], cameras: [CAMERA] }, cells: [], view: 'off', selected: null, people: [], showGrid: true, showAnchors: true,
    riskFilter: null, focusCell: null, cameraView: null, onSelect: vi.fn(), onCameraView: vi.fn(), onOverview: vi.fn(), onEditPlan: vi.fn(), onAddObstacle: vi.fn()
  } satisfies Omit<StoreSceneProps, 'reset' | 'cutaway'> & { onOverview: () => void; onEditPlan: () => void };
}
const buttonWith = (text: string) => renderer.root.findAllByType('button').find(button => button.children.includes(text))!;

describe('3D observation view controls', () => {
  it('toggles the combined surface view and returns to the editing toolbar', () => {
    act(() => { renderer = create(<Store3D {...props()} />); });
    expect(renderer.root.findByType(StoreScene).props.observationView).toBe(false);
    act(() => buttonWith(' Vùng quan sát').props.onClick());
    expect(renderer.root.findByType(StoreScene).props.observationView).toBe(true);
    expect(buttonWith(' Vùng quan sát').props['aria-pressed']).toBe(true);
    expect(renderer.root.findAllByProps({ 'aria-label': 'Nội thất cần thêm trong 3D' })).toHaveLength(0);
    act(() => buttonWith(' Vùng quan sát').props.onClick());
    expect(renderer.root.findByType(StoreScene).props.observationView).toBe(false);
    expect(renderer.root.findByProps({ 'aria-label': 'Nội thất cần thêm trong 3D' }).props.disabled).toBe(false);
  });

  it('applies fixed POV quality and preserves the combined view when returning to overview', () => {
    const p = props();
    act(() => { renderer = create(<Store3D {...p} />); });
    act(() => buttonWith(' Vùng quan sát').props.onClick());
    act(() => renderer.update(<Store3D {...p} cameraView={CAMERA} />));
    expect(buttonWith(' Vùng quan sát').props.disabled).toBe(true);
    expect(renderer.root.findByType(StoreScene).props.observationView).toBe(false);
    expect(renderer.root.findAllByType('input')).toHaveLength(0);
    act(() => renderer.update(<Store3D {...p} />));
    expect(renderer.root.findByType(StoreScene).props.observationView).toBe(true);
  });
  it('activates ceiling placement with a grid, and cancels placement for read-only or observation modes', () => {
    const p = { ...props(), onAddCamera: vi.fn() };
    act(() => { renderer = create(<Store3D {...p} />); });
    act(() => buttonWith(' Camera trần').props.onClick());
    expect(renderer.root.findByType(StoreScene).props.editMode).toBe('ceiling');
    expect(renderer.root.findByType(StoreScene).props.showCeilingGrid).toBe(true);
    act(() => buttonWith(' Vùng quan sát').props.onClick());
    expect(renderer.root.findByType(StoreScene).props.editMode).toBe('orbit');
    act(() => buttonWith(' Vùng quan sát').props.onClick());
    act(() => renderer.update(<Store3D {...p} readOnly />));
    expect(buttonWith(' Camera trần').props.disabled).toBe(true);
  });

  it('toggles between realistic interior lighting and full-bright inspection mode', () => {
    const p = props();
    act(() => { renderer = create(<Store3D {...p} />); });
    expect(renderer.root.findByType(StoreScene).props.fullBright).toBe(false);
    expect(buttonWith(' Sáng đều').props['aria-pressed']).toBe(false);
    act(() => buttonWith(' Sáng đều').props.onClick());
    expect(renderer.root.findByType(StoreScene).props.fullBright).toBe(true);
    expect(buttonWith(' Sáng đều').props['aria-pressed']).toBe(true);
    act(() => buttonWith(' Sáng đều').props.onClick());
    expect(renderer.root.findByType(StoreScene).props.fullBright).toBe(false);
  });

  it('keeps the workspace hidden during background pre-warming and shows continued progress when revealed early', () => {
    const p = props();
    act(() => { renderer = create(<Store3D {...p} hidden warmupStage={2} loadingProgress={45} loadingLabel="Đang dựng nội thất cửa hàng…" />); });
    const root = renderer.root.findByProps({ 'aria-hidden': true });
    expect(root.props.className).toContain('three-workspace');
    expect(renderer.root.findByType(StoreScene).props.hidden).toBe(true);
    expect(renderer.root.findByType(StoreScene).props.warmupStage).toBe(2);
    expect(renderer.root.findAllByProps({ className: 'three-warmup-overlay' })).toHaveLength(0);
    act(() => renderer.update(<Store3D {...p} hidden={false} warmupStage={4} loadingProgress={72} loadingLabel="Đang bày sản phẩm lên kệ…" />));
    const overlay = renderer.root.findByProps({ className: 'three-warmup-overlay' });
    const text = overlay.findAllByType('span').map(s => s.children.join('')).join(' ');
    expect(text).toContain('72%');
    act(() => renderer.update(<Store3D {...p} hidden={false} warmupStage={7} />));
    expect(renderer.root.findAllByProps({ className: 'three-warmup-overlay' })).toHaveLength(0);
  });

  it('switches cleanly between orbit, first-person walk, and freecam with HUD controls', () => {
    const p = props(), onNav = vi.fn();
    act(() => { renderer = create(<Store3D {...p} onNavigationModeChange={onNav} />); });
    expect(renderer.root.findByType(StoreScene).props.navMode).toBe('orbit');
    act(() => buttonWith(' Đi bộ').props.onClick());
    expect(renderer.root.findByType(StoreScene).props.navMode).toBe('walk');
    expect(onNav).toHaveBeenLastCalledWith('walk');
    expect(renderer.root.findAllByProps({ className: 'three-freecam-hud' })).toHaveLength(1);
    act(() => buttonWith(' Tự do').props.onClick());
    expect(renderer.root.findByType(StoreScene).props.navMode).toBe('freecam');
    expect(onNav).toHaveBeenLastCalledWith('freecam');
    act(() => buttonWith(' Thoát').props.onClick());
    expect(renderer.root.findByType(StoreScene).props.navMode).toBe('orbit');
    expect(renderer.root.findAllByProps({ className: 'three-freecam-hud' })).toHaveLength(0);
  });

  it('switches cleanly between Low, Medium, and High 3D quality tiers and updates render distance', () => {
    act(() => { renderer = create(<Store3D {...props()} />); });
    expect(renderer.root.findByType(StoreScene).props.quality).toBe('medium');
    expect(renderer.root.findByType(StoreScene).props.shelfDrawDist).toBe(90);

    act(() => buttonWith('Thấp').props.onClick());
    expect(renderer.root.findByType(StoreScene).props.quality).toBe('low');
    expect(renderer.root.findByType(StoreScene).props.shelfDrawDist).toBe(46);

    act(() => buttonWith('Cao').props.onClick());
    expect(renderer.root.findByType(StoreScene).props.quality).toBe('high');
    expect(renderer.root.findByType(StoreScene).props.shelfDrawDist).toBe(140);
  });

});
