import { useMemo, useState } from 'react';
import { X } from 'lucide-react';
import type { Layout } from '../types';
import { floorArea } from '../core/footprint';
import { layoutFloorCount } from '../core/io';

type SizeFilter = 'all' | 'small' | 'medium' | 'large';

export function PresetPickerModal({
  open,
  presets,
  selectedIndex,
  activeFloorCount,
  onSelect,
  onClose,
}: {
  open: boolean;
  presets: Layout[];
  selectedIndex: number;
  activeFloorCount?: number;
  onSelect: (index: number) => void;
  onClose: () => void;
}) {
  const [filter, setFilter] = useState<SizeFilter>('all');
  const [query, setQuery] = useState('');

  const items = useMemo(() => {
    const q = query.trim().toLowerCase();
    return presets
      .map((preset, index) => ({ preset, index, area: floorArea(preset) }))
      .filter(({ preset, area }) => {
        if (filter === 'small' && area > 80) return false;
        if (filter === 'medium' && (area <= 80 || area >= 1000)) return false;
        if (filter === 'large' && area < 1000) return false;
        if (q && !preset.name.toLowerCase().includes(q)) return false;
        return true;
      })
      .sort((a, b) => a.area - b.area || a.index - b.index);
  }, [presets, filter, query]);

  if (!open) return null;

  return (
    <div className="modal" role="presentation" onClick={onClose}>
      <div
        className="modal-box"
        role="dialog"
        aria-modal="true"
        aria-label="Thư viện mẫu mặt bằng"
        style={{ width: 'min(1100px, 95vw)', maxHeight: '88vh', display: 'flex', flexDirection: 'column', gap: 14, padding: 20 }}
        onClick={(e) => e.stopPropagation()}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>Chọn mẫu mặt bằng ({presets.length})</h2>
            <p style={{ margin: '2px 0 0', fontSize: 12, color: '#6b7060' }}>Phân loại theo cấu trúc kiến trúc và diện tích</p>
          </div>
          <button type="button" onClick={onClose} aria-label="Đóng chọn mặt bằng" style={{ padding: 8 }}>
            <X size={16} />
          </button>
        </div>

        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center', justifyContent: 'space-between' }}>
          <div className="segmented-pills" role="group" aria-label="Lọc theo diện tích" style={{ display: 'inline-flex', width: 'auto' }}>
            {([
              ['all', `Tất cả (${presets.length})`],
              ['small', 'Nhỏ (≤80 m²)'],
              ['medium', 'Vừa (81–999 m²)'],
              ['large', 'Đại siêu thị (≥1.000 m²)'],
            ] as const).map(([key, label]) => (
              <button
                key={key}
                type="button"
                className={filter === key ? 'active' : ''}
                onClick={() => setFilter(key)}
                style={{ paddingInline: 12 }}
              >
                {label}
              </button>
            ))}
          </div>
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Tìm theo cấu trúc hoặc diện tích…"
            aria-label="Tìm mẫu mặt bằng"
            style={{ width: 'min(260px, 100%)', minHeight: 36 }}
          />
        </div>

        <div
          role="listbox"
          aria-label="Danh sách mẫu mặt bằng"
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fill, minmax(225px, 1fr))',
            gap: 12,
            overflowY: 'auto',
            paddingRight: 4,
          }}
        >
          {items.map(({ preset, index, area }) => {
            const active = index === selectedIndex;
            const floorCount = active && activeFloorCount ? activeFloorCount : layoutFloorCount(preset);
            const scale = Math.min(186 / Math.max(1, preset.widthM), 98 / Math.max(1, preset.heightM));
            const svgW = Math.max(28, preset.widthM * scale);
            const svgH = Math.max(28, preset.heightM * scale);
            return (
              <button
                key={preset.name + index}
                type="button"
                role="option"
                aria-label={preset.name}
                aria-selected={active}
                onClick={() => {
                  onClose();
                  onSelect(index);
                }}
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 10,
                  padding: 10,
                  textAlign: 'left',
                  borderRadius: 'var(--radius-sm)',
                  border: active ? '1.5px solid #4d6b47' : '1px solid #dfdcd0',
                  background: active ? '#eef2e7' : '#fbfaf4',
                  cursor: 'pointer',
                  minHeight: 186,
                }}
              >
                <div
                  style={{
                    position: 'relative',
                    height: 118,
                    width: '100%',
                    flexShrink: 0,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    background: '#f2eee0',
                    border: '1px solid #e4dfc9',
                    borderRadius: 6,
                    padding: 8,
                    boxSizing: 'border-box',
                    overflow: 'hidden',
                  }}
                >
                  <span className="preset-floor-badge" aria-label={`${floorCount} tầng`}>
                    {floorCount} tầng
                  </span>
                  <svg width={svgW} height={svgH} viewBox={`-2 -2 ${svgW + 4} ${svgH + 4}`} aria-hidden="true">
                    {preset.floorPolygon?.length ? (
                      <polygon
                        points={preset.floorPolygon.map(([x, y]) => `${x * scale},${y * scale}`).join(' ')}
                        fill="#fcfaf0"
                        stroke="#4f5d43"
                        strokeWidth={1.6}
                      />
                    ) : (
                      <rect x={0} y={0} width={svgW} height={svgH} fill="#fcfaf0" stroke="#4f5d43" strokeWidth={1.6} />
                    )}
                    {(preset.rooms ?? []).map((rm) => (
                      <polygon
                        key={rm.id}
                        points={rm.polygon.map(([x, y]) => `${x * scale},${y * scale}`).join(' ')}
                        fill={rm.monitor ? 'rgba(130, 160, 110, 0.08)' : 'rgba(120, 120, 120, 0.16)'}
                        stroke="rgba(100, 113, 86, 0.3)"
                        strokeWidth={0.7}
                      />
                    ))}
                    {preset.obstacles.map((o) => {
                      const cx = (o.x + o.w / 2) * scale;
                      const cy = (o.y + o.h / 2) * scale;
                      const rw = Math.max(1.6, o.w * scale);
                      const rh = Math.max(1.6, o.h * scale);
                      const f = o.fixture;
                      const fill = o.type === 'entrance'
                        ? '#3a8d5c'
                        : o.type === 'pos' && !f
                          ? '#c27d38'
                          : f === 'snack-bar' || f === 'food-counter' || f === 'bakery-case'
                            ? '#d48a46'
                            : f === 'fridge' || f === 'freezer'
                              ? '#4d94a8'
                              : f === 'locked-cabinet'
                                ? '#b55656'
                                : f === 'endcap' || f === 'promo-island' || f === 'checkout-rack'
                                  ? '#c9a23f'
                                  : f === 'locker' || f === 'basket-stand' || f === 'atm'
                                    ? '#6b7d94'
                                    : f === 'seating' || f === 'chair'
                                      ? '#a88462'
                                      : f === 'partition' || f === 'column'
                                        ? '#4a5244'
                                        : f === 'stairs'
                                          ? '#8f7a5b'
                                          : f === 'wall-shelf'
                                          ? '#5d7d57'
                                          : '#748a62';
                      return (
                        <rect
                          key={o.id}
                          x={o.x * scale}
                          y={o.y * scale}
                          width={rw}
                          height={rh}
                          rx={0.6}
                          fill={fill}
                          stroke="rgba(35, 42, 30, 0.28)"
                          strokeWidth={0.45}
                          transform={o.angle ? `rotate(${o.angle} ${cx} ${cy})` : undefined}
                        />
                      );
                    })}
                  </svg>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                  <strong style={{ display: 'block', fontSize: 13, color: '#2b3328', lineHeight: 1.25 }}>{preset.name}</strong>
                  <small style={{ color: '#6b7060', fontSize: 11 }}>
                    {preset.widthM}×{preset.heightM} m · {area} m² · {preset.obstacles.length} vật thể
                  </small>
                </div>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
