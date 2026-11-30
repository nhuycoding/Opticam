import type { Layout } from '../types';
import { useEffect, useState } from 'react';
import { Sparkles, Target } from 'lucide-react';

export const CAMERA_OPTIMIZATION_FORM = 'camera-optimization';

type Mounts = NonNullable<Layout['optimization']>['mounts'];

export function CameraCountOptimizer({ count, mounts, dualHeight, handTarget = 80, onCountChange, onMounts, onDualHeight, onOptimize, onMinimize, onInvalid, disabled, redPct, yellowPct, handPct, currentCams }: {
  count: number; mounts: Mounts; dualHeight: boolean; handTarget?: number;
  onCountChange: (count: number) => void; onMounts: (mounts: Mounts) => void; onDualHeight: (enabled: boolean) => void;
  onOptimize: (count: number) => void | Promise<void>; onMinimize?: () => void | Promise<void>;
  onInvalid: () => void; disabled: boolean;
  redPct?: number; yellowPct?: number; handPct?: number; currentCams?: number;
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
    {onMinimize && (
      <div className="kpi-hero-card">
        <div className="kpi-hero-head">
          <span className="kpi-hero-badge"><Sparkles size={11} /> Đề xuất chính</span>
          {currentCams !== undefined && <span className="kpi-hero-count">{currentCams} cam hiện tại</span>}
        </div>
        <strong className="kpi-hero-title">Giảm số camera theo KPI</strong>
        <p className="kpi-hero-desc">Tự động lược bỏ camera dư mà vẫn giữ chuẩn nhận dạng từng khu vực.</p>
        <div className="kpi-hero-targets">
          <span className={`kpi-chip${redPct !== undefined && redPct >= 95 ? ' ok' : ''}`}>
            <Target size={11} /> Đỏ ≥ 95%{redPct !== undefined ? ` (${redPct}%)` : ''}
          </span>
          <span className={`kpi-chip${yellowPct !== undefined && yellowPct >= 80 ? ' ok' : ''}`}>
            <Target size={11} /> Vàng ≥ 80%{yellowPct !== undefined ? ` (${yellowPct}%)` : ''}
          </span>
          {dualHeight && (
            <span className={`kpi-chip${handPct !== undefined && handPct >= handTarget ? ' ok' : ''}`}>
              <Target size={11} /> Tầm tay ≥ {handTarget}%{handPct !== undefined ? ` (${handPct}%)` : ''}
            </span>
          )}
        </div>
        <button type="button" className="kpi-hero-btn" disabled={disabled} onClick={() => onMinimize()}>
          <Sparkles size={14} /> Giảm cam theo KPI tối thiểu
        </button>
      </div>
    )}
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
    <label className={`toggle-card${dualHeight ? ' on' : ''}${disabled ? ' disabled' : ''}`}>
      <span className="toggle-card-copy">
        <strong>Chống khuất tầm tay (1.0 m)</strong>
        <small>{dualHeight ? `Bắt buộc ≥ ${handTarget}% vùng W ≥ 3 đạt ≥ 62,5 PPM` : `Bật ngưỡng bắt buộc ≥ ${handTarget}% tầm tay ≥ 62,5 PPM tại vùng W ≥ 3`}</small>
      </span>
      <span className="toggle-switch">
        <input type="checkbox" className="toggle-switch-input" aria-label="Chống khuất tầm tay (1.0 m)" checked={dualHeight} disabled={disabled} onChange={event => onDualHeight(event.target.checked)} />
        <span className="toggle-switch-track" aria-hidden="true"><span className="toggle-switch-thumb" /></span>
      </span>
    </label>
    <label className="field">Số camera muốn bố trí<input aria-label="Số camera tùy chỉnh" type="text" inputMode="numeric" value={draft} disabled={disabled}
      aria-invalid={Boolean(error)} aria-describedby={error ? 'camera-count-error' : undefined}
      onChange={event => {
        const value = event.target.value;
        setDraft(value);
        setError('');
        const count = parse(value);
        if (count !== null) onCountChange(count);
      }} /></label>
    {error && <p id="camera-count-error" className="fail small" role="alert">{error}</p>}
  </form>;
}
