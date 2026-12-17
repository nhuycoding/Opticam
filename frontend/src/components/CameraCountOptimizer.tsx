import type { Layout } from '../types';
import { useEffect, useState } from 'react';
import { OpticalPipelineCard } from './motion/OpticalGraphics';

export const CAMERA_OPTIMIZATION_FORM = 'camera-optimization';

export interface FloorBudgetAllocation {
  id: string;
  name: string;
  cameras: number;
  riskPct: number;
  overridden?: boolean;
}

type Mounts = NonNullable<Layout['optimization']>['mounts'];

export function CameraCountOptimizer({
  count,
  mounts,
  onCountChange,
  onMounts,
  onOptimize,
  onInvalid,
  disabled,
  redPct = 0,
  yellowPct = 0,
  handPct = 0,
  currentCams = 0,
  areaM2 = 0,
  widthM = 0,
  heightM = 0,
  floorAllocations,
  onFloorBudgetChange,
  onResetFloorBudgets,
}: {
  count: number; mounts: Mounts; dualHeight?: boolean; handTarget?: number;
  onCountChange: (count: number) => void; onMounts: (mounts: Mounts) => void; onDualHeight?: (enabled: boolean) => void;
  onOptimize: (count: number) => void | Promise<void>; onMinimize?: () => void | Promise<void>;
  onInvalid: () => void; disabled: boolean;
  redPct?: number; yellowPct?: number; handPct?: number; currentCams?: number;
  areaM2?: number; widthM?: number; heightM?: number;
  floorAllocations?: FloorBudgetAllocation[];
  onFloorBudgetChange?: (floorIndex: number, count: number) => void;
  onResetFloorBudgets?: () => void;
}) {
  const [draft, setDraft] = useState(String(count));
  const [error, setError] = useState('');
  useEffect(() => { setDraft(String(count)); setError(''); }, [count]);
  const parse = (value: string) => /^\d+$/.test(value.trim()) && Number(value) >= 1 ? Number(value) : null;
  const optimize = () => {
    const value = parse(draft);
    if (value === null) { setError('Nhập số nguyên từ 1 trở lên.'); onInvalid(); return; }
    setError(''); onCountChange(value); return onOptimize(value);
  };
  return <form id={CAMERA_OPTIMIZATION_FORM} className="panel custom-camera-count" data-tour="camera-optimizer" onSubmit={event => { event.preventDefault(); return optimize(); }}>
    <h3>Thiết lập tối ưu</h3>
    <OpticalPipelineCard
      variant="compact"
      areaM2={areaM2}
      widthM={widthM}
      heightM={heightM}
      cameraCount={currentCams}
      highRiskCount={count}
      redPct={redPct}
      yellowPct={yellowPct}
      handPct={handPct}
    />
    <div className="field">
      <span>Vị trí cho phép tối ưu</span>
      <div className="segmented-pills segmented-3" role="group" aria-label="Vị trí cho phép tối ưu">
        {([['mixed', 'Tường + trần'], ['wall', 'Chỉ tường'], ['ceiling', 'Chỉ trần']] as const).map(([value, label]) => (
          <button
            key={value}
            type="button"
            disabled={disabled}
            className={mounts === value ? 'active' : ''}
            aria-pressed={mounts === value}
            onClick={() => onMounts(value)}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
    <label className="field">Số camera muốn bố trí
      <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
        <input aria-label="Số camera tùy chỉnh" type="text" inputMode="numeric" value={draft} disabled={disabled} style={{ flex: 1, minWidth: 0 }}
          aria-invalid={Boolean(error)} aria-describedby={error ? 'camera-count-error' : undefined}
          onChange={event => {
            const value = event.target.value;
            setDraft(value);
            setError('');
            const count = parse(value);
            if (count !== null) onCountChange(count);
          }} />
        <button type="submit" form={CAMERA_OPTIMIZATION_FORM} disabled={disabled} className="btn-secondary-accent">
          Tối ưu theo số cam
        </button>
      </div>
    </label>
    {floorAllocations && floorAllocations.length > 1 && (
      <div className="floor-budget-split" aria-label="Phân bổ camera theo tầng">
        <div className="floor-budget-header">
          <span>Chia theo rủi ro từng tầng</span>
          {floorAllocations.some((f) => f.overridden) && onResetFloorBudgets && (
            <button type="button" className="floor-budget-reset" disabled={disabled} onClick={onResetFloorBudgets}>
              Chia tự động
            </button>
          )}
        </div>
        <div className="floor-budget-list">
          {floorAllocations.map((f, idx) => (
            <div key={f.id} className="floor-budget-row">
              <span className="floor-budget-name" title={`${f.name} · ${f.riskPct}% tổng trọng số rủi ro`}>
                <strong>{f.name}</strong>
                <small>{f.riskPct}%</small>
              </span>
              <input
                type="number"
                min={1}
                max={999}
                aria-label={`Số camera ${f.name}`}
                disabled={disabled}
                value={f.cameras}
                onChange={(e) => {
                  const val = Math.floor(Number(e.target.value));
                  if (Number.isFinite(val) && val >= 1) onFloorBudgetChange?.(idx, val);
                }}
              />
            </div>
          ))}
        </div>
      </div>
    )}
    {error && <p id="camera-count-error" className="fail small" role="alert">{error}</p>}
  </form>;
}
