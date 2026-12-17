import { act, create, type ReactTestRenderer } from 'react-test-renderer';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { OptiCamCanvas, type CanvasProps } from './OptiCamCanvas';
import { OptVisualizerHud } from '../OptVisualizerHud';
import { SmoothProgressView } from '../SmoothLoadingOverlay';
import { PRESETS, withManualCams } from '../../data/presets';
import { CameraNode } from './CameraNode';
import { makeCamera } from '../../core/optimizer';

vi.mock('react-konva', () => Object.fromEntries(['Stage','Layer','Shape','Group','Circle','Line','Rect','Text','Wedge','Ellipse','Image'].map(name => [name, name.toLowerCase()])));
let renderer: ReactTestRenderer | undefined;
afterEach(() => { if (renderer) act(() => renderer!.unmount()); renderer = undefined; });

describe('Plan preview editing guards', () => {
  it('disables object dragging, person placement, and Alt-wheel rotation in the before view', () => {
    const props: CanvasProps = {
      layout: withManualCams(PRESETS[0]), cells: [], view: 'dori', tool: 'person', brush: null,
      selected: null, people: [], riskFilter: null, focusCell: null, readOnly: true,
      showGrid: true, showAnchors: false, measure: null, stageRef: { current: null }, drawMsRef: { current: 0 },
      onRiskFilter: vi.fn(), onCamera: vi.fn(), onObstacle: vi.fn(), onPaint: vi.fn(),
      onAddPerson: vi.fn(), onPerson: vi.fn(), onInvalidPerson: vi.fn(), onSelect: vi.fn(), onRotate: vi.fn(), onMeasure: vi.fn()
    };
    act(() => { renderer = create(<OptiCamCanvas {...props} />); });
    const stage = renderer!.root.findByType('stage' as any);
    const event = { evt: { preventDefault: vi.fn(), altKey: true, deltaY: -1 }, target: { getStage: () => ({ getPointerPosition: () => ({ x: 10, y: 10 }) }) } };
    act(() => { stage.props.onPointerClick(event); stage.props.onWheel(event); });
    expect(props.onAddPerson).not.toHaveBeenCalled();
    expect(props.onRotate).not.toHaveBeenCalled();
    const objectLayers = renderer!.root.findAllByType('layer' as any).filter(n => n.props.x !== undefined && n.props.listening !== undefined);
    expect(objectLayers.every(n => n.props.listening === false)).toBe(true);
  });
});

describe('Numbered camera markers', () => {
  it.each([.3, 1, 2])('shows an upright number without floating specifications at zoom %s', zoom => {
    const scale = 1 / Math.max(.55, zoom);
    act(() => { renderer = create(<CameraNode number="02" cam={makeCamera('CUSTOM-ID', 0, 0, 135)} ppm={68} roomW={10} roomH={6} grid={.5} selected={false} labelScale={scale} onSelect={vi.fn()} onCamera={vi.fn()} />); });
    const labels = renderer!.root.findAllByType('text' as any);
    expect(labels).toHaveLength(1);
    expect(labels[0].props.text).toBe('02');
    expect(labels[0].props.rotation).toBeUndefined();
    expect(labels[0].props.listening).toBe(false);
    expect(labels[0].props.fontSize).toBeCloseTo(11 * scale);
  });
});

describe('Optimization visualizer canvas overlay and HUD', () => {
  it('renders ghost marker, dashed movement arrow, and pulse ring during optAnim while locking interactions', () => {
    const camFrom = makeCamera('CAM-01', 1, 1, 45);
    const camTo = makeCamera('CAM-01', 4, 2, 120);
    const props: CanvasProps = {
      layout: withManualCams(PRESETS[0]), cells: [], view: 'off', tool: 'select', brush: null,
      selected: null, people: [], riskFilter: null, focusCell: null, readOnly: false,
      optAnim: { cameras: [camTo], activeCamId: 'CAM-01', ghostFrom: camFrom, moveTo: camTo, actionTag: 'CAM-01 · Dời vị trí', pulsePhase: 0.4 },
      showGrid: true, showAnchors: false, measure: null, stageRef: { current: null }, drawMsRef: { current: 0 },
      onRiskFilter: vi.fn(), onCamera: vi.fn(), onObstacle: vi.fn(), onPaint: vi.fn(),
      onAddPerson: vi.fn(), onPerson: vi.fn(), onInvalidPerson: vi.fn(), onSelect: vi.fn(), onRotate: vi.fn(), onMeasure: vi.fn()
    };
    act(() => { renderer = create(<OptiCamCanvas {...props} />); });
    const objectLayers = renderer!.root.findAllByType('layer' as any).filter(n => n.props.x !== undefined && n.props.listening !== undefined);
    expect(objectLayers.every(n => n.props.listening === false)).toBe(true);
    const tags = renderer!.root.findAllByType('text' as any).filter(n => n.props.text === 'CAM-01 · Dời vị trí');
    expect(tags).toHaveLength(1);
  });

  it('highlights multiple cameras simultaneously when optAnim.activeCamIds contains a batch', () => {
    const cam1 = makeCamera('CAM-01', 1, 1, 45);
    const cam2 = makeCamera('CAM-02', 4, 2, 135);
    const cam3 = makeCamera('CAM-03', 6, 2, 225);
    const props: CanvasProps = {
      layout: withManualCams(PRESETS[0]), cells: [], view: 'off', tool: 'select', brush: null,
      selected: null, people: [], riskFilter: null, focusCell: null, readOnly: false,
      optAnim: { cameras: [cam1, cam2, cam3], activeCamId: 'CAM-03', activeCamIds: ['CAM-02', 'CAM-03'], actionTag: '+2 camera', pulsePhase: 0.3 },
      showGrid: true, showAnchors: false, measure: null, stageRef: { current: null }, drawMsRef: { current: 0 },
      onRiskFilter: vi.fn(), onCamera: vi.fn(), onObstacle: vi.fn(), onPaint: vi.fn(),
      onAddPerson: vi.fn(), onPerson: vi.fn(), onInvalidPerson: vi.fn(), onSelect: vi.fn(), onRotate: vi.fn(), onMeasure: vi.fn()
    };
    act(() => { renderer = create(<OptiCamCanvas {...props} />); });
    const pulseRings = renderer!.root.findAllByType('circle' as any).filter(n => n.props.stroke === '#2e6448' && n.props.opacity === undefined);
    expect(pulseRings).toHaveLength(2);
    const tags = renderer!.root.findAllByType('text' as any).filter(n => n.props.text === '+2 camera');
    expect(tags).toHaveLength(1);
  });

  it('renders OptVisualizerHud stepper, smooth 90%+ Red KPI color, and triggers Skip/Cancel', () => {
    const onSkip = vi.fn();
    const onCancel = vi.fn();
    act(() => {
      renderer = create(
        <OptVisualizerHud
          hud={{
            phase: 'move',
            stepIndex: 4,
            totalSteps: 6,
            placeCount: 3,
            placeTotal: 3,
            swapPass: 1,
            activeCamId: 'CAM-02',
            callout: 'CAM-02 dời sang vị trí tối ưu hơn',
            detail: '(1.0, 2.0) → (3.5, 2.0)',
            red: 92.5,
            yellow: 85,
            hand: 82,
            dualHeight: true,
            handTarget: 80,
            canSkip: true,
          }}
          onSkip={onSkip}
          onCancel={onCancel}
        />
      );
    });
    const redBadge = renderer!.root.findAllByType('span').find(n => n.children.join('').includes('Đỏ 92.5%'))!;
    expect(redBadge.props.style.color).toBe('#558e69');
    const buttons = renderer!.root.findAllByType('button');
    act(() => { buttons[0].props.onClick(); buttons[1].props.onClick(); });
    expect(onSkip).toHaveBeenCalledOnce();
    expect(onCancel).toHaveBeenCalledOnce();
  });

  it('renders SmoothProgressView as a floating step HUD with completed/active/pending steps and percentage', () => {
    act(() => {
      renderer = create(
        <SmoothProgressView
          label="Đang tính PPM & tầm tay 1.0 m…"
          pct={58}
          steps={['Phân tích lưới', 'Tính PPM & tầm tay', 'Phủ bản đồ DORI']}
          activeStep={1}
        />
      );
    });
    const stepNodes = renderer!.root.findAll(n => typeof n.props.className === 'string' && n.props.className.startsWith('opt-hud-step '));
    expect(stepNodes).toHaveLength(3);
    expect(stepNodes[0].props.className).toContain('done');
    expect(stepNodes[1].props.className).toContain('active');
    expect(stepNodes[2].props.className).toContain('pending');
    const msg = renderer!.root.findByProps({ className: 'opt-hud-msg' });
    expect(msg.children.join('')).toContain('58%');
  });
});
