import { act, create } from 'react-test-renderer';
import { describe, expect, it, vi } from 'vitest';
import { ObstacleNode } from './ObstacleNode';
import { resizeObstacleClamped } from '../../core/editor';
import type { Layout, Obstacle } from '../../types';

vi.mock('react-konva', () => Object.fromEntries(['Group', 'Circle', 'Line', 'Rect', 'Shape', 'Text'].map(name => [name, name.toLowerCase()])));

it.each([0.5, 1, 2])('rotates from an adjacent upright control without dragging at scale %s', labelScale => {
  const obstacle: Obstacle = { id: 's', type: 'shelf', label: 'Kệ', x: 2, y: 2, w: 2, h: 0.5, angle: 45, elev: 1.5 };
  const onRotate = vi.fn(), onSelect = vi.fn();
  let renderer!: ReturnType<typeof create>;
  act(() => { renderer = create(<ObstacleNode obs={obstacle} all={[obstacle]} ppm={68} roomW={10} roomH={6} grid={0.5} selected labelScale={labelScale} onRotate={onRotate} onSelect={onSelect} onObstacle={vi.fn()} />); });
  try {
    const control = renderer.root.findByProps({ name: 'obstacle-rotate-control' });
    const down = { cancelBubble: false }, click = { cancelBubble: false };
    act(() => { control.props.onPointerDown(down); control.props.onPointerClick(click); });
    expect(down.cancelBubble).toBe(true);
    expect(click.cancelBubble).toBe(true);
    expect(onRotate).toHaveBeenCalledWith(1);
    expect(onSelect).not.toHaveBeenCalled();
    expect(control.props.rotation).toBeUndefined();
    expect(control.props.scaleX).toBe(labelScale);
  } finally { act(() => renderer.unmount()); }
});

describe('Canva-style 8-handle live resize', () => {
  it('renders 4 middle-edge pills + 4 corner handles and shows live size pill while stretching', () => {
    const obstacle: Obstacle = { id: 's1', type: 'shelf', label: 'Kệ A', x: 2, y: 2, w: 2, h: 0.6, angle: 0, elev: 1.5 };
    const onObstacle = vi.fn();
    const onResizeActive = vi.fn();
    let renderer!: ReturnType<typeof create>;
    act(() => {
      renderer = create(
        <ObstacleNode
          obs={obstacle}
          all={[obstacle]}
          ppm={100}
          roomW={10}
          roomH={6}
          grid={0.5}
          selected
          onSelect={vi.fn()}
          onObstacle={onObstacle}
          onResizeActive={onResizeActive}
        />,
      );
    });
    try {
      for (const h of ['n', 's', 'w', 'e', 'nw', 'ne', 'sw']) {
        expect(renderer.root.findByProps({ name: `obstacle-resize-handle-${h}` })).toBeTruthy();
      }
      expect(renderer.root.findByProps({ name: 'obstacle-resize-handle' })).toBeTruthy();

      // Drag right middle pill ('e') +0.5m -> width grows 2.0 -> 2.5, left edge stays at x=2.0
      const eastPill = renderer.root.findByProps({ name: 'obstacle-resize-handle-e' });
      const posMock = vi.fn();
      act(() => {
        eastPill.props.onDragStart({ cancelBubble: false, target: { getStage: () => null } });
        eastPill.props.onDragMove({
          cancelBubble: false,
          evt: { shiftKey: false, altKey: false },
          target: { x: () => 250, y: () => 30, position: posMock, getStage: () => null },
        });
      });
      expect(onResizeActive).toHaveBeenCalledWith(true);
      expect(onObstacle).toHaveBeenCalled();
      const updated = onObstacle.mock.calls[0][0] as Obstacle;
      expect(updated.w).toBe(2.5);
      expect(updated.h).toBe(0.6);
      expect(updated.x).toBe(2);
      // Floating live size pill is visible while dragging
      expect(renderer.root.findByProps({ name: 'obstacle-live-size-pill' })).toBeTruthy();

      act(() => {
        eastPill.props.onDragEnd({ cancelBubble: false, target: { position: posMock, getStage: () => null } });
      });
      expect(onResizeActive).toHaveBeenCalledWith(false);
    } finally {
      act(() => renderer.unmount());
    }
  });

  it('anchors opposite edge on left-pill resize and clamps cleanly at neighboring shelf', () => {
    const s1: Obstacle = { id: 's1', type: 'shelf', label: 'A', x: 2, y: 2, w: 2, h: 0.6, angle: 0, elev: 1.5 };
    const neighbor: Obstacle = { id: 's2', type: 'shelf', label: 'B', x: 5.0, y: 2, w: 1, h: 0.6, angle: 0, elev: 1.5 };
    const layout: Layout = {
      version: '1.0', name: 'Test', widthM: 10, heightM: 6, gridM: 0.5, pixelsPerMeter: 60,
      targetHeight: 1.6, obstacles: [s1, neighbor], cameras: [], risk: {}, riskStrokes: [],
    };
    // Stretch left edge ('w', anchorX=1): right edge stays fixed at x=4.0
    const leftRes = resizeObstacleClamped(layout, 's1', 2.5, 0.6, { anchorX: 1, anchorY: 0 }, 0.05);
    expect(leftRes.obstacle).not.toBeNull();
    expect(leftRes.obstacle!.w).toBe(2.5);
    expect(leftRes.obstacle!.x).toBe(1.5);

    // Stretch right edge ('e', anchorX=-1) past neighbor at x=5.0 -> clamps cleanly near w=3.0
    const clampedRes = resizeObstacleClamped(layout, 's1', 4.2, 0.6, { anchorX: -1, anchorY: 0 }, 0.05);
    expect(clampedRes.clamped).toBe(true);
    expect(clampedRes.obstacle).not.toBeNull();
    expect(clampedRes.obstacle!.w).toBeGreaterThan(2.5);
    expect(clampedRes.obstacle!.x + clampedRes.obstacle!.w).toBeLessThanOrEqual(5.0);
  });
});
