import { act, create, type ReactTestRenderer, type ReactTestRendererJSON } from 'react-test-renderer';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  CameraFovCompass,
  FooterSignalWave,
  KpiArcGauge,
  OpticalApertureMark,
  OpticalPipelineCard,
  OpticalScanRadar,
  PrioritySpectrumGraphic,
  RollingNumber,
  RoomElevationGraphic,
  TutorialOpticalScene,
} from './OpticalGraphics';

let renderer: ReactTestRenderer;

afterEach(() => {
  if (renderer) {
    act(() => renderer.unmount());
  }
});

function flattenText(node: ReactTestRendererJSON | ReactTestRendererJSON[] | string | null): string {
  if (node === null) return '';
  if (typeof node === 'string') return node;
  if (Array.isArray(node)) return node.map(flattenText).join('');
  return (node.children ?? []).map((child) => flattenText(child as ReactTestRendererJSON | string | null)).join('');
}

describe('OpticalGraphics suite', () => {
  it('renders OpticalApertureMark, OpticalScanRadar, KpiArcGauge, RollingNumber, and FooterSignalWave', () => {
    act(() => {
      renderer = create(
        <div>
          <OpticalApertureMark />
          <OpticalScanRadar active phase="place" />
          <KpiArcGauge value={96} target={95} />
          <KpiArcGauge value={0} target={80} muted />
          <RollingNumber value={97} suffix="%" />
          <FooterSignalWave live={true} />
          <FooterSignalWave live={false} />
        </div>,
      );
    });

    const tree = renderer.toJSON();
    const json = JSON.stringify(tree);
    expect(json).toContain('optical-aperture-svg');
    expect(json).toContain('optical-radar');
    expect(json).toContain('kpi-arc-svg');
    expect(json).toContain('footer-signal-wave is-live');
    expect(flattenText(tree)).toContain('97%');
  });

  it('toggles pause state and triggers quick-jump actions on OpticalPipelineCard', () => {
    const onJumpSection = vi.fn();
    const onOpenResults = vi.fn();
    act(() => {
      renderer = create(
        <OpticalPipelineCard
          variant="overview"
          areaM2={75}
          widthM={10}
          heightM={7.5}
          cameraCount={4}
          highRiskCount={28}
          redPct={96}
          yellowPct={84}
          handPct={88}
          onJumpSection={onJumpSection}
          onOpenResults={onOpenResults}
        />,
      );
    });

    const section = renderer.root.findByType('section');
    expect(section.props['data-paused']).toBe('false');

    const pauseBtn = renderer.root.findByProps({ className: 'optical-pause-btn' });
    expect(pauseBtn.props['aria-pressed']).toBe(false);
    act(() => pauseBtn.props.onClick());
    expect(renderer.root.findByType('section').props['data-paused']).toBe('true');
    expect(renderer.root.findByProps({ className: 'optical-pause-btn' }).props['aria-pressed']).toBe(true);

    const buttons = renderer.root.findAllByType('button');
    const roomBtn = buttons.find((b) => b.children.includes('Kích thước'));
    const resultsBtn = buttons.find((b) => b.children.includes('Xem Kết quả'));
    act(() => roomBtn!.props.onClick());
    act(() => resultsBtn!.props.onClick());
    expect(onJumpSection).toHaveBeenCalledWith('room');
    expect(onOpenResults).toHaveBeenCalledTimes(1);
  });

  it('renders compact OpticalPipelineCard without quick-links and hides 0x0 area text', () => {
    act(() => {
      renderer = create(
        <OpticalPipelineCard
          variant="compact"
          areaM2={0}
          widthM={0}
          heightM={0}
          cameraCount={3}
          highRiskCount={5}
          redPct={91}
          yellowPct={79}
          handPct={82}
        />,
      );
    });

    const tree = renderer.toJSON();
    const text = flattenText(tree);
    expect(text).toContain('Lưới sàn & tường');
    expect(text).toContain('Ngân sách 5 cam');
    expect(JSON.stringify(tree)).not.toContain('optical-readiness-grid');
  });

  it('renders RoomElevationGraphic with pause toggle and PrioritySpectrumGraphic', () => {
    act(() => {
      renderer = create(
        <div>
          <RoomElevationGraphic widthM={12} heightM={8} ceilingM={3.4} gridM={0.5} />
          <PrioritySpectrumGraphic activeBrush={5} strokeCount={14} />
        </div>,
      );
    });

    const tree = renderer.toJSON();
    const text = flattenText(tree);
    expect(text).toContain('Trần 3.4m');
    expect(text).toContain('14 nét tô');
    expect(JSON.stringify(tree)).toContain('is-high is-selected');

    const pauseBtn = renderer.root.findByProps({ className: 'optical-pause-btn is-sm' });
    act(() => pauseBtn.props.onClick());
    expect(renderer.root.findByProps({ className: 'optical-elevation-card' }).props['data-paused']).toBe('true');
  });

  it('renders CameraFovCompass for wall and ceiling cameras and all 6 TutorialOpticalScene steps', () => {
    act(() => {
      renderer = create(
        <div>
          <CameraFovCompass pan={45} fov={90} mount="wall" active />
          <CameraFovCompass pan={270} fov={105} mount="ceiling" />
          {[0, 1, 2, 3, 4, 5].map((stepId) => (
            <TutorialOpticalScene key={stepId} stepId={stepId} />
          ))}
        </div>,
      );
    });

    const compasses = renderer.root.findAllByType('svg').filter((el) => String(el.props.className).includes('optical-compass'));
    expect(compasses).toHaveLength(2);
    const scenes = renderer.root.findAllByProps({ className: 'tour-scene-stage' });
    expect(scenes).toHaveLength(6);
  });
});
