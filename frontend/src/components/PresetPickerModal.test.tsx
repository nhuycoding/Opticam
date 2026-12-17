import { act, create, type ReactTestRenderer } from 'react-test-renderer';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { PRESETS } from '../data/presets';
import { PresetPickerModal } from './PresetPickerModal';

let renderer: ReactTestRenderer;
afterEach(() => {
  if (renderer) act(() => renderer.unmount());
});

describe('PresetPickerModal floor count badge', () => {
  it('renders a corner floor-count badge on each preset preview card', () => {
    const p1 = { ...structuredClone(PRESETS[0]), name: 'Mẫu một tầng 60 m²' };
    const p2 = { ...structuredClone(PRESETS[1]), name: 'Mẫu hai tầng 75 m²', floorCount: 2 };

    act(() => {
      renderer = create(
        <PresetPickerModal
          open={true}
          presets={[p1, p2]}
          selectedIndex={0}
          activeFloorCount={3}
          onSelect={vi.fn()}
          onClose={vi.fn()}
        />
      );
    });

    const badges = renderer.root.findAllByProps({ className: 'preset-floor-badge' });
    expect(badges).toHaveLength(2);
    const texts = badges.map((b) => b.children.join(''));
    expect(texts).toContain('3 tầng');
    expect(texts).toContain('2 tầng');
  });
});
