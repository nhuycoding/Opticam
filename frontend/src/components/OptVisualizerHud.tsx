import { Check, FastForward, X } from 'lucide-react';
import { redKpiColor } from '../core/kpiColor';
import { OpticalScanRadar } from './motion/OpticalGraphics';

export interface OptHudState {
  phase: 'scan' | 'place' | 'move';
  stepIndex: number;
  totalSteps: number;
  placeCount?: number;
  placeTotal?: number;
  swapPass?: number;
  activeCamId?: string | null;
  callout: string;
  detail?: string;
  red?: number;
  yellow?: number;
  hand?: number;
  dualHeight?: boolean;
  handTarget?: number;
  canSkip: boolean;
}

const STEPS = [
  { id: 'scan', num: 1, label: 'Quét mặt bằng' },
  { id: 'place', num: 2, label: 'Đặt camera' },
  { id: 'move', num: 3, label: 'Tinh chỉnh vị trí' },
] as const;

export function OptVisualizerHud({
  hud,
  onSkip,
  onCancel,
}: {
  hud: OptHudState;
  onSkip: () => void;
  onCancel: () => void;
}) {
  const phaseOrder = hud.phase === 'scan' ? 0 : hud.phase === 'place' ? 1 : 2;
  const redColor = hud.red !== undefined ? redKpiColor(hud.red) : null;
  const handTarget = hud.handTarget ?? 80;

  return (
    <div className="opt-hud" role="status" aria-live="polite" aria-label="Tiến trình tối ưu vị trí camera">
      <div className="opt-hud-top">
        <div className="opt-hud-stepper" aria-label="Các giai đoạn thuật toán">
          {STEPS.map((st, idx) => {
            const state = idx < phaseOrder ? 'done' : idx === phaseOrder ? 'active' : 'pending';
            const suffix =
              st.id === 'place' && hud.placeTotal
                ? ` (${hud.placeCount ?? 0}/${hud.placeTotal})`
                : st.id === 'move' && hud.swapPass
                  ? ` · vòng ${hud.swapPass}`
                  : '';
            return (
              <span key={st.id} className={`opt-hud-step ${state}`}>
                <span className="opt-hud-step-badge">
                  {state === 'done' ? <Check size={10} strokeWidth={2.8} aria-hidden="true" /> : st.num}
                </span>
                <span>{st.label}{suffix}</span>
              </span>
            );
          })}
        </div>
        <div className="opt-hud-actions">
          <button
            type="button"
            className="opt-hud-btn opt-hud-skip"
            disabled={!hud.canSkip}
            onClick={onSkip}
            title="Chuyển thẳng tới kết quả cuối cùng"
          >
            <FastForward size={12} aria-hidden="true" />
            <span>Bỏ qua</span>
          </button>
          <button
            type="button"
            className="opt-hud-btn opt-hud-cancel"
            onClick={onCancel}
            title="Hủy tối ưu"
          >
            <X size={12} aria-hidden="true" />
            <span>Hủy</span>
          </button>
        </div>
      </div>

      <div className="opt-hud-body">
        <div className="opt-hud-callout">
          <OpticalScanRadar active phase={hud.phase} />
          {hud.activeCamId && <span className="opt-hud-cam-badge">{hud.activeCamId}</span>}
          <strong className="opt-hud-msg">{hud.callout}</strong>
          {hud.detail && <span className="opt-hud-detail">{hud.detail}</span>}
        </div>

        {hud.red !== undefined && (
          <div className="opt-hud-kpis" aria-label="Chỉ số KPI trực tiếp">
            <span
              className={`opt-hud-kpi ${redColor ? 'smooth' : 'fail'}`}
              style={
                redColor
                  ? {
                      color: redColor,
                      borderColor: redColor,
                      backgroundColor: `${redColor}1a`,
                    }
                  : undefined
              }
            >
              Đỏ {hud.red.toFixed(1)}%
            </span>
            {hud.yellow !== undefined && (
              <span className={`opt-hud-kpi ${hud.yellow >= 80 ? 'pass' : 'warn'}`}>
                Vàng {hud.yellow.toFixed(1)}%
              </span>
            )}
            {hud.dualHeight && hud.hand !== undefined && (
              <span className={`opt-hud-kpi ${hud.hand >= handTarget ? 'pass' : 'warn'}`}>
                Tầm tay {hud.hand.toFixed(1)}%
              </span>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
