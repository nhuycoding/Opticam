import { act, create, type ReactTestRenderer } from 'react-test-renderer';
import { afterEach, describe, expect, it } from 'vitest';
import {
  CURSOR_HOTSPOTS,
  CursorGlyph,
  normalizeCursorValue,
  OptiCamCursor,
  type CursorKind,
} from './OptiCamCursor';

const ALL_KINDS: CursorKind[] = [
  'default',
  'pointer',
  'text',
  'crosshair',
  'grab',
  'grabbing',
  'move',
  'ew-resize',
  'ns-resize',
  'nwse-resize',
  'nesw-resize',
  'not-allowed',
  'wait',
  'progress',
  'zoom-in',
  'zoom-out',
];

describe('OptiCamCursor', () => {
  let renderer: ReactTestRenderer | null = null;

  afterEach(() => {
    if (renderer) {
      act(() => renderer!.unmount());
      renderer = null;
    }
  });
  it('normalizes all standard CSS cursor aliases into OptiCam cursor kinds', () => {
    expect(normalizeCursorValue('pointer')).toBe('pointer');
    expect(normalizeCursorValue('  CROSSHAIR ')).toBe('crosshair');
    expect(normalizeCursorValue('cell')).toBe('crosshair');
    expect(normalizeCursorValue('col-resize')).toBe('ew-resize');
    expect(normalizeCursorValue('row-resize')).toBe('ns-resize');
    expect(normalizeCursorValue('nw-resize')).toBe('nwse-resize');
    expect(normalizeCursorValue('se-resize')).toBe('nwse-resize');
    expect(normalizeCursorValue('ne-resize')).toBe('nesw-resize');
    expect(normalizeCursorValue('sw-resize')).toBe('nesw-resize');
    expect(normalizeCursorValue('all-scroll')).toBe('move');
    expect(normalizeCursorValue('no-drop')).toBe('not-allowed');
    expect(normalizeCursorValue('vertical-text')).toBe('text');
    expect(normalizeCursorValue('zoom-in')).toBe('zoom-in');
    expect(normalizeCursorValue('zoom-out')).toBe('zoom-out');
    expect(normalizeCursorValue('auto')).toBeNull();
    expect(normalizeCursorValue('none')).toBeNull();
    expect(normalizeCursorValue('')).toBeNull();
    expect(normalizeCursorValue(undefined)).toBeNull();
  });

  it('renders an SVG glyph with valid hotspot and optical animation classes for every cursor kind', () => {
    for (const kind of ALL_KINDS) {
      const [hx, hy] = CURSOR_HOTSPOTS[kind];
      expect(hx).toBeGreaterThanOrEqual(0);
      expect(hy).toBeGreaterThanOrEqual(0);

      act(() => {
        renderer = create(<CursorGlyph kind={kind} />);
      });
      const json = JSON.stringify(renderer!.toJSON());
      expect(json).toContain('oc-svg');
      expect(json).toMatch(/oc-spin-|oc-core-pulse|oc-reticle-breathe|oc-nudge-/);
      act(() => renderer!.unmount());
      renderer = null;
    }
  });

  it('embeds the OptiCam aperture emblem inside default, pointer, grab, grabbing, move, resize, wait, progress, and not-allowed cursors', () => {
    const emblemKinds: CursorKind[] = [
      'default',
      'pointer',
      'grab',
      'grabbing',
      'move',
      'ew-resize',
      'ns-resize',
      'nwse-resize',
      'nesw-resize',
      'not-allowed',
      'wait',
      'progress',
    ];
    for (const kind of emblemKinds) {
      act(() => {
        renderer = create(<CursorGlyph kind={kind} />);
      });
      const json = JSON.stringify(renderer!.toJSON());
      expect(json).toContain('oc-emblem');
      act(() => renderer!.unmount());
      renderer = null;
    }
  });

  it('renders safely in SSR / non-pointer environments without throwing', () => {
    act(() => {
      renderer = create(<OptiCamCursor />);
    });
    expect(renderer!.toJSON()).toBeNull();
  });
});
