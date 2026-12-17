import { ChevronRight, SlidersHorizontal } from 'lucide-react';
import { CAMERA_QUALITY_PRESETS, cameraQualityForResolution } from '../core/camera';
import { NumberField } from './NumberField';

export interface DefaultCameraSpec {
  res: number;
  fov: number;
  range: number;
  model: string;
}

const FOV_QUICK = [85, 95, 105] as const;
const RANGE_QUICK = [10, 12, 15, 20] as const;

export function BatchCameraSettings({
  spec,
  cameraCount,
  disabled,
  onChangeSpec,
  onApplyAll,
}: {
  spec: DefaultCameraSpec;
  cameraCount: number;
  disabled?: boolean;
  onChangeSpec: (next: DefaultCameraSpec) => void;
  onApplyAll: (spec: DefaultCameraSpec) => void;
}) {
  const quality = cameraQualityForResolution(spec.res);

  return (
    <details className="accordion-card advanced-panel">
      <summary className="accordion-summary">
        <span className="accordion-title-with-icon">
          <SlidersHorizontal size={14} /> Cài đặt camera
        </span>
        <span className="accordion-pill">{spec.range}m · {spec.fov}°</span>
        <ChevronRight size={14} className="accordion-chevron" aria-hidden="true" />
      </summary>
      <div className="accordion-body">
        <fieldset className="dimension-fields" disabled={disabled}>
        <div className="field">
          <span>Chất lượng mặc định (cam mới &amp; áp dụng hàng loạt)</span>
          <div className="segmented-pills segmented-3" role="group" aria-label="Chất lượng mặc định cho camera">
            {CAMERA_QUALITY_PRESETS.map((preset) => {
              const active = quality === preset.id;
              return (
                <button
                  key={preset.id}
                  type="button"
                  disabled={disabled}
                  className={active ? 'active' : ''}
                  aria-pressed={active}
                  onClick={() => onChangeSpec({ ...spec, res: preset.resolution, model: preset.model })}
                  title={preset.label}
                >
                  <strong>{preset.id.toUpperCase()}</strong>
                  <small>{preset.resolution}p</small>
                </button>
              );
            })}
          </div>
        </div>
        <div className="row">
          <NumberField
            label="FOV mặc định (°)"
            value={spec.fov}
            min={30}
            max={140}
            step={5}
            unit="°"
            onChange={(fov) => onChangeSpec({ ...spec, fov })}
          />
          <NumberField
            label="Tầm xa mặc định (m)"
            value={spec.range}
            min={1}
            max={30}
            step={0.5}
            unit="m"
            onChange={(range) => onChangeSpec({ ...spec, range })}
          />
        </div>
        <div className="field">
          <span>Chọn nhanh góc nhìn (FOV)</span>
          <div className="segmented-pills segmented-3" role="group" aria-label="Chọn nhanh FOV mặc định">
            {FOV_QUICK.map((fov) => (
              <button
                key={fov}
                type="button"
                disabled={disabled}
                className={Math.abs(spec.fov - fov) < 0.5 ? 'active' : ''}
                onClick={() => onChangeSpec({ ...spec, fov })}
              >
                {fov}°
              </button>
            ))}
          </div>
        </div>
        <div className="field">
          <span>Chọn nhanh tầm xa</span>
          <div className="segmented-pills segmented-4" role="group" aria-label="Chọn nhanh tầm xa mặc định">
            {RANGE_QUICK.map((range) => (
              <button
                key={range}
                type="button"
                disabled={disabled}
                className={Math.abs(spec.range - range) < 0.1 ? 'active' : ''}
                onClick={() => onChangeSpec({ ...spec, range })}
              >
                {range} m
              </button>
            ))}
          </div>
        </div>
        <button
          type="button"
          className="primary"
          disabled={disabled || cameraCount === 0}
          onClick={() => onApplyAll(spec)}
          style={{ width: '100%', marginTop: 6 }}
        >
          Áp dụng cho tất cả ({cameraCount} camera)
        </button>
        </fieldset>
      </div>
    </details>
  );
}
