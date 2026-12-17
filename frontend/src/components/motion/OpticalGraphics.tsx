import { memo, useId, useRef, useState } from 'react';
import { Pause, Play } from 'lucide-react';
import { useRollingValue } from './useSlidingIndicator';

/**
 * Brand header aperture reticle: concentric optical ring, slow-drifting shutter ticks,
 * and sweeping sighting scanline that tightens subtly on hover.
 */
export const OpticalApertureMark = memo(function OpticalApertureMark() {
  return (
    <svg
      className="optical-aperture-svg"
      width="22"
      height="22"
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="9.5" stroke="currentColor" strokeWidth="1.35" strokeOpacity="0.35" />
      <g className="optical-aperture-ring">
        <path
          d="M12 2.5A9.5 9.5 0 0 1 19.8 6.7M21.5 12A9.5 9.5 0 0 1 17.3 19.8M12 21.5A9.5 9.5 0 0 1 4.2 17.3M2.5 12A9.5 9.5 0 0 1 6.7 4.2"
          stroke="currentColor"
          strokeWidth="1.65"
          strokeLinecap="round"
        />
      </g>
      <path d="M8.5 12H15.5M12 8.5V15.5" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" strokeOpacity="0.6" />
      <circle cx="12" cy="12" r="2.2" fill="currentColor" className="optical-aperture-core" />
      <line x1="5" y1="12" x2="19" y2="12" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" className="optical-aperture-sweep" />
    </svg>
  );
});

/**
 * Smooth rolling numeric indicator with tabular digits.
 */
export function RollingNumber({
  value,
  suffix = '',
  decimals = 0,
}: {
  value: number;
  suffix?: string;
  decimals?: number;
}) {
  const animated = useRollingValue(value);
  const formatted = decimals > 0 ? animated.toFixed(decimals) : String(Math.round(animated));
  return (
    <>
      {formatted}
      {suffix}
    </>
  );
}

/**
 * Precision semi-arc gauge for KPI scorecard tiles with exact target tick marker.
 */
export function KpiArcGauge({
  value,
  target,
  color,
  muted = false,
}: {
  value: number;
  target: number;
  color?: string;
  muted?: boolean;
}) {
  const clamped = Math.max(0, Math.min(100, value));
  const targetClamped = Math.max(0, Math.min(100, target));
  const r = 20;
  const arcLen = Math.PI * r;
  const dashOffset = arcLen * (1 - (muted ? 0 : clamped / 100));
  const targetRad = Math.PI * (1 - targetClamped / 100);
  const tx1 = 26 + (r - 4) * Math.cos(targetRad);
  const ty1 = 27 - (r - 4) * Math.sin(targetRad);
  const tx2 = 26 + (r + 3.5) * Math.cos(targetRad);
  const ty2 = 27 - (r + 3.5) * Math.sin(targetRad);
  const strokeColor = muted
    ? 'var(--line-strong)'
    : color ?? (clamped >= target ? 'var(--pass)' : 'var(--fail)');

  return (
    <svg
      className="kpi-arc-svg"
      width="52"
      height="32"
      viewBox="0 0 52 32"
      fill="none"
      aria-hidden="true"
    >
      <path
        d="M 6 27 A 20 20 0 0 1 46 27"
        stroke="var(--line)"
        strokeWidth="4"
        strokeLinecap="round"
      />
      <path
        className="kpi-arc-fill"
        d="M 6 27 A 20 20 0 0 1 46 27"
        stroke={strokeColor}
        strokeWidth="4"
        strokeLinecap="round"
        strokeDasharray={arcLen.toFixed(2)}
        strokeDashoffset={dashOffset.toFixed(2)}
      />
      <line
        x1={tx1.toFixed(2)}
        y1={ty1.toFixed(2)}
        x2={tx2.toFixed(2)}
        y2={ty2.toFixed(2)}
        stroke="var(--ink)"
        strokeOpacity="0.65"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}

/**
 * Compact optical telemetry radar for live optimization & 3D warmup HUDs.
 */
export const OpticalScanRadar = memo(function OpticalScanRadar({
  active = true,
  phase = 'scan',
}: {
  active?: boolean;
  phase?: 'scan' | 'place' | 'move' | 'load';
}) {
  const toneColor =
    phase === 'move' ? 'var(--pass)' : phase === 'place' ? 'var(--accent)' : 'var(--accent)';
  return (
    <svg
      className={`optical-radar${active ? ' is-active' : ''}`}
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      style={{ color: toneColor }}
    >
      <circle cx="12" cy="12" r="9.5" stroke="currentColor" strokeOpacity="0.28" strokeWidth="1.25" />
      <circle cx="12" cy="12" r="5.5" stroke="currentColor" strokeOpacity="0.2" strokeWidth="1" strokeDasharray="2 2" />
      <g className="optical-radar-sweep">
        <path d="M12 12 L12 2.8 A9.2 9.2 0 0 1 19.9 7.4 Z" fill="currentColor" fillOpacity="0.24" />
        <line x1="12" y1="12" x2="12" y2="2.6" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      </g>
      <circle cx="12" cy="12" r="2" fill="currentColor" />
    </svg>
  );
});

/**
 * Directional camera heading & FOV wedge compass for CameraSchedule and BomModal.
 */
export const CameraFovCompass = memo(function CameraFovCompass({
  size = 28,
  pan,
  fov,
  mount,
  active = false,
}: {
  size?: number;
  pan: number;
  fov: number;
  mount: 'wall' | 'ceiling';
  active?: boolean;
}) {
  const cx = 16;
  const cy = 16;
  const r = 11.5;
  const half = Math.max(12, Math.min(165, fov)) / 2;
  const rad1 = ((pan - half) * Math.PI) / 180;
  const rad2 = ((pan + half) * Math.PI) / 180;
  const x1 = cx + r * Math.cos(rad1);
  const y1 = cy + r * Math.sin(rad1);
  const x2 = cx + r * Math.cos(rad2);
  const y2 = cy + r * Math.sin(rad2);
  const largeArc = half * 2 > 180 ? 1 : 0;
  const wedgePath = `M ${cx} ${cy} L ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 ${largeArc} 1 ${x2.toFixed(2)} ${y2.toFixed(2)} Z`;

  return (
    <svg
      className={`optical-compass${active ? ' is-active' : ''}`}
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      aria-hidden="true"
    >
      <circle cx={cx} cy={cy} r={13} stroke="currentColor" strokeOpacity="0.22" strokeWidth="1.1" />
      <path d={wedgePath} className="optical-compass-wedge" fill="currentColor" fillOpacity="0.22" stroke="currentColor" strokeOpacity="0.55" strokeWidth="1" />
      {mount === 'ceiling' ? (
        <circle cx={cx} cy={cy} r="3" fill="none" stroke="currentColor" strokeWidth="1.5" />
      ) : (
        <circle cx={cx} cy={cy} r="2.6" fill="currentColor" />
      )}
    </svg>
  );
});

/**
 * Pulsing optical pipeline card (node-and-route SVG diagram with 3.2s comet pulses,
 * hover restart, and pause/play toggle for >5s ambient motion).
 */
export function OpticalPipelineCard({
  areaM2,
  widthM,
  heightM,
  cameraCount,
  highRiskCount,
  redPct,
  yellowPct,
  handPct,
  variant = 'overview',
  onJumpSection,
  onOpenResults,
}: {
  areaM2: number;
  widthM: number;
  heightM: number;
  cameraCount: number;
  highRiskCount: number;
  redPct: number;
  yellowPct: number;
  handPct?: number;
  variant?: 'overview' | 'compact';
  onJumpSection?: (group: 'room' | 'furniture' | 'priority' | 'camera') => void;
  onOpenResults?: () => void;
}) {
  const [paused, setPaused] = useState(false);
  const [cycleSeed, setCycleSeed] = useState(0);
  const lastRestartRef = useRef(0);
  const titleId = useId();

  const handleRestart = () => {
    if (paused) return;
    const now = Date.now();
    if (now - lastRestartRef.current < 800) return;
    lastRestartRef.current = now;
    setCycleSeed((s) => s + 1);
  };

  const handVal = handPct ?? 100;

  return (
    <section
      className={`optical-card optical-pipeline-card${variant === 'compact' ? ' is-compact' : ''}`}
      data-paused={paused ? 'true' : 'false'}
      aria-labelledby={titleId}
      onMouseEnter={handleRestart}
      onFocus={handleRestart}
    >
      <div className="optical-card-head">
        <div>
          <span className="eyebrow">LUỒNG PHÂN TÍCH QUANG HỌC</span>
          <h3 id={titleId}>
            {variant === 'overview' ? 'Tổng quan hệ thống DORI' : 'Chuỗi tối ưu đa tiêu chí'}
          </h3>
        </div>
        <button
          type="button"
          className="optical-pause-btn"
          aria-pressed={paused}
          aria-label={paused ? 'Phát hoạt ảnh sơ đồ' : 'Tạm dừng hoạt ảnh sơ đồ'}
          title={paused ? 'Phát lại hoạt ảnh sơ đồ' : 'Tạm dừng hoạt ảnh sơ đồ'}
          onClick={() => setPaused((p) => !p)}
        >
          {paused ? <Play size={12} aria-hidden="true" /> : <Pause size={12} aria-hidden="true" />}
        </button>
      </div>

      <div className="optical-diagram-stage" key={cycleSeed}>
        <svg
          className="optical-pipeline-svg"
          viewBox="0 0 340 128"
          role="img"
          aria-label="Sơ đồ luồng tính toán từ Mặt bằng, CRAVED và Tầm tay 1.0 m qua bộ giải OptiCam ra chỉ số Đỏ, Vàng và số camera"
        >
          {/* Base architectural hairline routes */}
          <g className="optical-routes-base">
            <path d="M 88 24 C 122 24, 126 64, 148 64" />
            <path d="M 88 64 L 148 64" />
            <path d="M 88 104 C 122 104, 126 64, 148 64" />
            <path d="M 192 64 C 214 64, 218 24, 252 24" />
            <path d="M 192 64 L 252 64" />
            <path d="M 192 64 C 214 64, 218 104, 252 104" />
          </g>

          {/* Animated comet pulses travelling along the optical routes */}
          <g className="optical-routes-pulses">
            <path className="optical-pulse-line pulse-1" pathLength={100} d="M 88 24 C 122 24, 126 64, 148 64" />
            <path className="optical-pulse-line pulse-2" pathLength={100} d="M 88 64 L 148 64" />
            <path className="optical-pulse-line pulse-3" pathLength={100} d="M 88 104 C 122 104, 126 64, 148 64" />
            <path className="optical-pulse-line pulse-4" pathLength={100} d="M 192 64 C 214 64, 218 24, 252 24" />
            <path className="optical-pulse-line pulse-5" pathLength={100} d="M 192 64 L 252 64" />
            <path className="optical-pulse-line pulse-6" pathLength={100} d="M 192 64 C 214 64, 218 104, 252 104" />
          </g>

          {/* Left input nodes */}
          <g className="optical-node">
            <rect x="6" y="10" width="82" height="28" rx="6" />
            <circle cx="17" cy="24" r="3" className="optical-node-dot" />
            <text x="25" y="22" className="optical-node-title">Mặt bằng</text>
            <text x="25" y="32" className="optical-node-meta">
            {areaM2 > 0 ? `${widthM}×${heightM}m · ${areaM2}m²` : 'Lưới sàn & tường'}
          </text>
          </g>
          <g className="optical-node">
            <rect x="6" y="50" width="82" height="28" rx="6" />
            <circle cx="17" cy="64" r="3" className="optical-node-dot is-warn" />
            <text x="25" y="62" className="optical-node-title">CRAVED</text>
            <text x="25" y="72" className="optical-node-meta">
              {variant === 'compact' ? `Ngân sách ${highRiskCount} cam` : `${highRiskCount} ô ưu tiên`}
            </text>
          </g>
          <g className="optical-node">
            <rect x="6" y="90" width="82" height="28" rx="6" />
            <circle cx="17" cy="104" r="3" className="optical-node-dot" />
            <text x="25" y="102" className="optical-node-title">Tầm tay</text>
            <text x="25" y="112" className="optical-node-meta">1.6m / 1.0m</text>
          </g>

          {/* Central OptiCam optical core */}
          <g className="optical-core-node">
            <circle cx="170" cy="64" r="24" className="optical-core-halo" />
            <rect x="148" y="42" width="44" height="44" rx="10" className="optical-core-box" />
            <circle cx="170" cy="59" r="6.5" stroke="currentColor" strokeOpacity="0.45" strokeWidth="1.2" fill="none" />
            <circle cx="170" cy="59" r="2.2" fill="currentColor" />
            <text x="170" y="77" textAnchor="middle" className="optical-core-label">DORI</text>
          </g>

          {/* Right output KPI nodes */}
          <g className="optical-node">
            <rect x="252" y="10" width="82" height="28" rx="6" />
            <circle cx="263" cy="24" r="3" className={`optical-node-dot ${redPct >= 95 ? 'is-pass' : 'is-fail'}`} />
            <text x="271" y="22" className="optical-node-title">Vùng Đỏ</text>
            <text x="271" y="32" className="optical-node-meta">{redPct}% / 95%</text>
          </g>
          <g className="optical-node">
            <rect x="252" y="50" width="82" height="28" rx="6" />
            <circle cx="263" cy="64" r="3" className={`optical-node-dot ${yellowPct >= 80 ? 'is-pass' : 'is-warn'}`} />
            <text x="271" y="62" className="optical-node-title">Vùng Vàng</text>
            <text x="271" y="72" className="optical-node-meta">{yellowPct}% / 80%</text>
          </g>
          <g className="optical-node">
            <rect x="252" y="90" width="82" height="28" rx="6" />
            <circle cx="263" cy="104" r="3" className={`optical-node-dot ${handVal >= 80 ? 'is-pass' : 'is-warn'}`} />
            <text x="271" y="102" className="optical-node-title">Bố trí</text>
            <text x="271" y="112" className="optical-node-meta">{cameraCount} cam · {handVal}%</text>
          </g>
        </svg>
      </div>

      {variant === 'overview' && (
        <>
          <div className="optical-readiness-grid" aria-label="Trạng thái đạt chuẩn hiện tại">
            <div className="optical-readiness-item">
              <span className="optical-readiness-label">Đỏ ≥250</span>
              <strong className={redPct >= 95 ? 'pass' : 'fail'}>{redPct}%</strong>
            </div>
            <div className="optical-readiness-item">
              <span className="optical-readiness-label">Vàng ≥125</span>
              <strong className={yellowPct >= 80 ? 'pass' : 'fail'}>{yellowPct}%</strong>
            </div>
            <div className="optical-readiness-item">
              <span className="optical-readiness-label">Tầm tay 1.0m</span>
              <strong className={handVal >= 80 ? 'pass' : 'fail'}>{handVal}%</strong>
            </div>
          </div>

          {(onJumpSection || onOpenResults) && (
            <div className="optical-quick-links">
              {onJumpSection && (
                <>
                  <button type="button" onClick={() => onJumpSection('room')}>Kích thước</button>
                  <button type="button" onClick={() => onJumpSection('furniture')}>Nội thất</button>
                  <button type="button" onClick={() => onJumpSection('priority')}>Ưu tiên</button>
                  <button type="button" onClick={() => onJumpSection('camera')}>Camera</button>
                </>
              )}
              {onOpenResults && (
                <button type="button" className="is-accent" onClick={onOpenResults}>
                  Xem Kết quả
                </button>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}

/**
 * Live architectural cross-section graphic inside PlanningSettings:
 * dynamically tracks room width & ceiling height with 1.6m / 1.0m dual-height ray lines.
 */
export function RoomElevationGraphic({
  widthM,
  heightM,
  ceilingM,
  gridM,
}: {
  widthM: number;
  heightM: number;
  ceilingM: number;
  gridM: number;
}) {
  const [paused, setPaused] = useState(false);
  const floorY = 98;
  const maxRoomH = 72;
  const pxPerM = maxRoomH / 6.0;
  const ceilY = Math.max(18, floorY - ceilingM * pxPerM);
  const faceY = floorY - 1.6 * pxPerM;
  const handY = floorY - 1.0 * pxPerM;
  const spanRatio = Math.max(0.45, Math.min(1, widthM / 20));
  const roomW = Math.round(140 + spanRatio * 124);
  const x0 = Math.round((320 - roomW) / 2);
  const x1 = x0 + roomW;
  const camX = x0 + 18;
  const ceilCamX = Math.round((x0 + x1) / 2) + 28;
  const personX = Math.round((x0 + x1) / 2) - 18;

  return (
    <div className="optical-elevation-card" data-paused={paused ? 'true' : 'false'}>
      <div className="optical-mini-head">
        <span>Mặt cắt cao độ · {widthM}×{heightM} m · Lưới {gridM} m</span>
        <button
          type="button"
          className="optical-pause-btn is-sm"
          aria-pressed={paused}
          aria-label={paused ? 'Phát mô phỏng tia quan sát' : 'Tạm dừng mô phỏng tia quan sát'}
          onClick={() => setPaused((p) => !p)}
        >
          {paused ? <Play size={11} aria-hidden="true" /> : <Pause size={11} aria-hidden="true" />}
        </button>
      </div>
      <svg
        className="optical-elevation-svg"
        viewBox="0 0 320 116"
        role="img"
        aria-label={`Mặt cắt phòng cao ${ceilingM} mét với tia kiểm tra mặt 1.6 mét và tầm tay 1.0 mét`}
      >
        {/* Room structural frame */}
        <rect
          x={x0}
          y={ceilY}
          width={roomW}
          height={floorY - ceilY}
          rx="3"
          className="optical-elev-room"
        />
        {/* Ceiling & floor datum lines */}
        <line x1={x0 - 8} y1={ceilY} x2={x1 + 8} y2={ceilY} className="optical-elev-ceiling" />
        <line x1={x0 - 8} y1={floorY} x2={x1 + 8} y2={floorY} className="optical-elev-floor" />

        {/* Dual-height datum rays: 1.6m face & 1.0m hand */}
        <line x1={x0} y1={faceY} x2={x1} y2={faceY} className="optical-datum-face" />
        <line x1={x0} y1={handY} x2={x1} y2={handY} className="optical-datum-hand" />

        {/* Wall camera sweeping optical cone */}
        <g className="optical-elev-cone-wall" style={{ transformOrigin: `${camX}px ${ceilY + 5}px` }}>
          <polygon
            points={`${camX},${ceilY + 5} ${personX + 42},${floorY} ${personX - 18},${floorY}`}
            className="optical-cone-fill"
          />
          <line x1={camX} y1={ceilY + 5} x2={personX} y2={faceY} className="optical-ray-line" />
          <line x1={camX} y1={ceilY + 5} x2={personX} y2={handY} className="optical-ray-line is-hand" />
        </g>

        {/* Ceiling camera optical cone */}
        <g className="optical-elev-cone-ceil" style={{ transformOrigin: `${ceilCamX}px ${ceilY + 4}px` }}>
          <polygon
            points={`${ceilCamX},${ceilY + 4} ${ceilCamX - 28},${floorY} ${ceilCamX + 28},${floorY}`}
            className="optical-cone-fill is-secondary"
          />
        </g>

        {/* Minimalist human figure & shelf obstacle */}
        <g className="optical-elev-person">
          <circle cx={personX} cy={faceY} r="2.8" />
          <line x1={personX} y1={faceY + 3} x2={personX} y2={floorY - 6} strokeWidth="2.4" />
          <circle cx={personX + 4} cy={handY} r="1.8" className="optical-hand-marker" />
        </g>
        <rect x={personX + 26} y={floorY - 22} width="18" height="22" rx="2" className="optical-elev-shelf" />

        {/* Camera nodes */}
        <circle cx={camX} cy={ceilY + 5} r="3.2" className="optical-cam-dot" />
        <circle cx={ceilCamX} cy={ceilY + 3.5} r="3" className="optical-cam-dot" />

        {/* Crisp dimension callouts */}
        <text x={x0 + 4} y={faceY - 3} className="optical-elev-tag">1.6m Mặt</text>
        <text x={x0 + 4} y={handY + 9} className="optical-elev-tag is-hand">1.0m Tay</text>
        <text x={x1 - 4} y={ceilY - 4} textAnchor="end" className="optical-elev-tag is-accent">Trần {ceilingM.toFixed(1)}m</text>
      </svg>
    </div>
  );
}

/**
 * Priority spectrum radar & CRAVED band visual inside Vùng ưu tiên.
 */
export function PrioritySpectrumGraphic({
  activeBrush,
  strokeCount,
}: {
  activeBrush: number | null;
  strokeCount: number;
}) {
  const bands: Array<{ weight: 5 | 3 | 1; label: string; sub: string; cx: number; cls: string }> = [
    { weight: 5, label: 'W = 5 · Cao', sub: 'POS / Khóa', cx: 56, cls: 'is-high' },
    { weight: 3, label: 'W = 3 · Vừa', sub: 'Kệ trưng bày', cx: 160, cls: 'is-med' },
    { weight: 1, label: 'W = 1 · Thấp', sub: 'Lối đi chung', cx: 264, cls: 'is-low' },
  ];

  return (
    <div className="optical-priority-card">
      <div className="optical-mini-head">
        <span>Phổ trọng số CRAVED</span>
        <span>{strokeCount} nét tô</span>
      </div>
      <svg
        className="optical-priority-svg"
        viewBox="0 0 320 64"
        role="img"
        aria-label="Biểu đồ vùng trọng số ưu tiên Cao, Vừa và Thấp"
      >
        <line x1="20" y1="30" x2="300" y2="30" stroke="var(--line)" strokeWidth="1.2" />
        <line x1="20" y1="30" x2="300" y2="30" stroke="var(--accent)" strokeOpacity="0.45" strokeWidth="1.5" strokeDasharray="18 260" className="optical-spectrum-sweep" />
        {bands.map((b) => {
          const isSelected = activeBrush === b.weight;
          return (
            <g key={b.weight} className={`optical-band-node ${b.cls}${isSelected ? ' is-selected' : ''}`}>
              <circle cx={b.cx} cy="30" r="15" className="optical-band-ring" />
              <circle cx={b.cx} cy="30" r="7" className="optical-band-core" />
              <text x={b.cx} y="54" textAnchor="middle" className="optical-band-label">{b.label}</text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

/**
 * Bespoke animated optical mini-scenes for each of the 6 TutorialModal steps.
 */
export const TutorialOpticalScene = memo(function TutorialOpticalScene({ stepId }: { stepId: number }) {
  return (
    <div className="tour-scene-stage" aria-hidden="true">
      <svg className="tour-scene-svg" viewBox="0 0 320 72" fill="none">
        {stepId === 0 && (
          <g>
            <rect x="20" y="14" width="66" height="44" rx="4" className="tour-gfx-shape" />
            <polygon points="122,14 164,14 164,34 190,34 190,58 122,58" className="tour-gfx-shape" />
            <polygon points="224,14 276,14 294,30 294,58 224,58" className="tour-gfx-shape" />
            <line x1="12" y1="36" x2="308" y2="36" className="tour-gfx-scan-h" />
          </g>
        )}
        {stepId === 1 && (
          <g>
            <rect x="52" y="12" width="84" height="48" rx="4" className="tour-gfx-shape" />
            <path d="M164 36H196" stroke="var(--accent)" strokeWidth="1.6" strokeDasharray="3 3" />
            <rect x="218" y="10" width="52" height="52" rx="4" className="tour-gfx-shape tour-gfx-pulse" />
            <line x1="210" y1="22" x2="278" y2="22" className="tour-gfx-laser" />
          </g>
        )}
        {stepId === 2 && (
          <g>
            <line x1="36" y1="54" x2="284" y2="54" stroke="var(--line-strong)" strokeWidth="1.5" />
            <path d="M52 20 L132 20 L132 48" className="tour-gfx-wall-draw" pathLength={100} />
            <circle cx="52" cy="20" r="3" fill="var(--accent)" />
            <circle cx="132" cy="20" r="3" fill="var(--accent)" />
            <circle cx="132" cy="48" r="3" fill="var(--accent)" />
            <line x1="176" y1="22" x2="254" y2="32" className="tour-gfx-ray" />
            <line x1="176" y1="22" x2="254" y2="45" className="tour-gfx-ray is-hand" />
            <circle cx="176" cy="22" r="3.5" fill="var(--accent)" />
            <circle cx="254" cy="30" r="3.2" fill="var(--ink)" />
            <line x1="254" y1="34" x2="254" y2="54" stroke="var(--ink)" strokeWidth="2.5" strokeLinecap="round" />
          </g>
        )}
        {stepId === 3 && (
          <g>
            <rect x="44" y="12" width="108" height="14" rx="3" className="tour-gfx-tier-high" />
            <rect x="44" y="29" width="108" height="14" rx="3" className="tour-gfx-tier-med" />
            <rect x="44" y="46" width="108" height="14" rx="3" className="tour-gfx-tier-low" />
            <rect x="40" y="10" width="116" height="18" rx="4" className="tour-gfx-tier-scanner" />
            <line x1="178" y1="19" x2="276" y2="19" stroke="var(--fail)" strokeWidth="3" strokeLinecap="round" />
            <line x1="178" y1="36" x2="246" y2="36" stroke="var(--warning)" strokeWidth="3" strokeLinecap="round" />
            <line x1="178" y1="53" x2="218" y2="53" stroke="var(--pass)" strokeWidth="3" strokeLinecap="round" />
          </g>
        )}
        {stepId === 4 && (
          <g>
            <rect x="34" y="10" width="252" height="52" rx="5" className="tour-gfx-shape" />
            <rect x="134" y="26" width="52" height="20" rx="3" fill="var(--fail)" fillOpacity="0.18" stroke="var(--fail)" strokeWidth="1.2" />
            <g className="tour-gfx-fov-left">
              <path d="M44 18 L142 26 L94 56 Z" fill="var(--pass)" fillOpacity="0.22" />
              <circle cx="44" cy="18" r="3.2" fill="var(--accent)" />
            </g>
            <g className="tour-gfx-fov-right">
              <path d="M276 18 L178 26 L226 56 Z" fill="var(--pass)" fillOpacity="0.22" />
              <circle cx="276" cy="18" r="3.2" fill="var(--accent)" />
            </g>
          </g>
        )}
        {stepId === 5 && (
          <g>
            <rect x="28" y="14" width="62" height="44" rx="4" fill="var(--pass)" fillOpacity="0.24" stroke="var(--pass)" />
            <rect x="96" y="14" width="62" height="44" rx="4" fill="var(--dori-recognition)" fillOpacity="0.22" stroke="var(--dori-recognition)" />
            <rect x="164" y="14" width="62" height="44" rx="4" fill="var(--warning)" fillOpacity="0.22" stroke="var(--warning)" />
            <path d="M244 58 L268 18 L292 58 Z" fill="var(--accent)" fillOpacity="0.2" stroke="var(--accent)" strokeWidth="1.3" className="tour-gfx-pulse" />
            <line x1="28" y1="36" x2="226" y2="36" className="tour-gfx-scan-h" />
          </g>
        )}
      </svg>
    </div>
  );
});

/**
 * Clean 3-bar optical telemetry pulse for the bottom status bar.
 */
export const FooterSignalWave = memo(function FooterSignalWave({ live }: { live: boolean }) {
  return (
    <svg
      className={`footer-signal-wave${live ? ' is-live' : ''}`}
      width="20"
      height="14"
      viewBox="0 0 20 14"
      fill="none"
      aria-hidden="true"
    >
      <rect x="2" y="5" width="2.5" height="7" rx="1.25" className="wave-bar bar-1" />
      <rect x="7.5" y="2" width="2.5" height="10" rx="1.25" className="wave-bar bar-2" />
      <rect x="13" y="4" width="2.5" height="8" rx="1.25" className="wave-bar bar-3" />
    </svg>
  );
});
