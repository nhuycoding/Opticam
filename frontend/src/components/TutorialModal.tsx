import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import {
  ArrowRight,
  Box,
  BrickWall,
  Camera,
  Eye,
  FilePlus2,
  FileUp,
  Layers,
  Map,
  PenTool,
  RotateCw,
  Ruler,
  ScanLine,
  Sparkles,
  Sun,
  X,
} from 'lucide-react';
import { SpotlightOverlay } from './SpotlightOverlay';
import { TutorialOpticalScene } from './motion/OpticalGraphics';

export interface TutorialStep {
  id: number;
  num: string;
  tag: string;
  title: string;
  targetSelector: string;
  preferredSide: 'left' | 'right' | 'top' | 'bottom' | 'center';
  groupNeeded?: 'room' | 'furniture' | 'priority' | 'camera';
  ensureCatalogOpen?: boolean;
  icon: typeof Map;
  description: string;
  bullets?: readonly ReactNode[];
  visual?: ReactNode;
  swatches?: readonly { cls: string; label: string }[];
  actionKey?: 'open-builder' | 'wall-tool';
  actionLabel?: string;
}

export const TUTORIAL_STEPS: readonly TutorialStep[] = [
  {
    id: 0,
    num: '01',
    tag: 'Bước 1/6',
    title: 'Chọn mẫu sẵn hoặc Tự tạo layout',
    targetSelector: '[data-tour="project-bar"]',
    preferredSide: 'bottom',
    icon: FilePlus2,
    description: 'Chọn từ 30 mẫu mặt bằng phân nhóm theo diện tích hoặc mở trình Tự tạo layout.',
    visual: (
      <div className="tour-mini-shapes" aria-hidden="true">
        <span className="tour-shape-pill"><Layers size={12} /> 30 Mẫu sẵn</span>
        <span className="tour-shape-pill"><PenTool size={12} /> Dáng / Vẽ tay</span>
        <span className="tour-shape-pill"><FileUp size={12} /> PDF / DXF</span>
      </div>
    ),
    actionKey: 'open-builder',
    actionLabel: 'Mở Tự tạo layout & xem hướng dẫn',
  },
  {
    id: 1,
    num: '02',
    tag: 'Bước 2/6',
    title: 'Kích thước, Xoay 90° & Trần',
    targetSelector: '[data-tour="planning-settings"]',
    preferredSide: 'left',
    groupNeeded: 'room',
    icon: Ruler,
    description: 'Chỉnh Rộng × Dài (m), xoay nhanh cả mặt bằng và đổi độ cao trần.',
    visual: (
      <div className="tour-flow">
        <span className="tour-flow-step">5×12 · 8×8 · 10×6</span>
        <span className="tour-flow-arrow">·</span>
        <span className="tour-flow-step"><RotateCw size={12} /> Xoay 90°</span>
        <span className="tour-flow-arrow">·</span>
        <span className="tour-flow-step">Trần 2.4–6m</span>
        <span className="tour-flow-arrow">·</span>
        <span className="tour-flow-step">Ô 0.25–1m</span>
      </div>
    ),
  },
  {
    id: 2,
    num: '03',
    tag: 'Bước 3/6',
    title: 'Dựng vách (W), Đo & Đặt người',
    targetSelector: '[data-tour="tool-rail"]',
    preferredSide: 'right',
    icon: BrickWall,
    description: 'Vẽ tường ngăn kho, thêm camera thủ công hoặc đặt người thử tầm nhìn.',
    visual: (
      <div className="tour-flow">
        <span className="tour-flow-step"><BrickWall size={12} /> <kbd>W</kbd> Vách</span>
        <span className="tour-flow-arrow">→</span>
        <span className="tour-flow-step">Chấm 2 điểm</span>
        <span className="tour-flow-arrow">→</span>
        <span className="tour-flow-step">Người 1.6m / 1.0m</span>
      </div>
    ),
    actionKey: 'wall-tool',
    actionLabel: 'Thử bật công cụ Dựng vách',
  },
  {
    id: 3,
    num: '04',
    tag: 'Bước 4/6',
    title: '20 Nội thất & Tầng kệ CRAVED',
    targetSelector: '[data-tour="fixture-catalog"]',
    preferredSide: 'left',
    groupNeeded: 'furniture',
    ensureCatalogOpen: true,
    icon: Box,
    description: 'Đặt kệ/tủ/ghế (xoay bằng R), đổi tên tùy ý & gán phân loại CRAVED theo từng tầng kệ.',
    visual: (
      <div className="tour-flow">
        <span className="tour-flow-step">20 loại nội thất</span>
        <span className="tour-flow-arrow">→</span>
        <span className="tour-flow-step">Cách tường m</span>
        <span className="tour-flow-arrow">→</span>
        <span className="tour-flow-step">CRAVED theo tầng</span>
      </div>
    ),
    swatches: [
      { cls: 'risk-high', label: 'Đỏ (W≥4): POS / Giá trị cao' },
      { cls: 'risk-med', label: 'Vàng (2–3.9): Kệ hàng' },
      { cls: 'risk-low', label: 'Nền (<2): Lối đi' },
    ],
  },
  {
    id: 4,
    num: '05',
    tag: 'Bước 5/6',
    title: 'Tối ưu phương án & Tầm tay 1.0 m',
    targetSelector: '[data-tour="camera-optimizer"]',
    preferredSide: 'left',
    groupNeeded: 'camera',
    icon: Camera,
    description: 'Tự tìm số cam ít nhất đạt KPI hoặc tối ưu theo số cam cố định, luôn kiểm tra tầm tay 1.0 m.',
    visual: (
      <>
        <div className="tour-kpi-demo">
          <div className="tour-kpi-box"><strong>Đỏ ≥ 95%</strong><span>Khóa POS · Cửa</span></div>
          <div className="tour-kpi-box warn"><strong>Vàng ≥ 80%</strong><span>Giữ kệ hàng</span></div>
        </div>
        <div className="tour-flow">
          <span className="tour-flow-step"><Sparkles size={12} /> Tối ưu phương án</span>
          <span className="tour-flow-arrow">·</span>
          <span className="tour-flow-step">Theo số cam</span>
          <span className="tour-flow-arrow">+</span>
          <span className="tour-flow-step"><kbd>O</kbd> Tối ưu</span>
        </div>
      </>
    ),
  },
  {
    id: 5,
    num: '06',
    tag: 'Bước 6/6',
    title: 'Bản đồ DORI, 3D & Góc nhìn POV',
    targetSelector: '[data-tour="workspace-layers"]',
    preferredSide: 'bottom',
    icon: Layers,
    description: 'Soi nét từng mét sàn trên 2.5D, chuyển 3D đi bộ/tự do, chỉnh Tầm nhìn kệ & xem POV từng cam.',
    visual: (
      <>
        <div className="tour-dori-bar" aria-hidden="true">
          <span className="id">≥ 250 Mặt</span>
          <span className="rec">≥ 125 Tay</span>
          <span className="hatch">Gạch khuất 1.0m</span>
        </div>
        <div className="tour-flow">
          <span className="tour-flow-step">3D Tổng thể / Đi bộ</span>
          <span className="tour-flow-arrow">·</span>
          <span className="tour-flow-step"><Eye size={12} /> POV từng cam</span>
          <span className="tour-flow-arrow">·</span>
          <span className="tour-flow-step"><Sun size={12} /> Tầm nhìn kệ</span>
        </div>
      </>
    ),
    swatches: undefined,
  },
];

export function TutorialModal({
  onClose,
  onFocusStep,
  onOpenCustomBuilder,
  onActivateWallTool,
}: {
  onClose: (dontShowAgain: boolean) => void;
  onFocusStep?: (step: TutorialStep) => void;
  onOpenCustomBuilder?: (dontShowAgain: boolean) => void;
  onActivateWallTool?: (dontShowAgain: boolean) => void;
}) {
  const [stepIndex, setStepIndex] = useState(0);
  const [dontShowAgain, setDontShowAgain] = useState(true);
  const nextBtnRef = useRef<HTMLButtonElement>(null);

  const current = TUTORIAL_STEPS[stepIndex];
  const StepIcon = current.icon;

  useLayoutEffect(() => {
    onFocusStep?.(current);
  }, [current, onFocusStep]);

  useEffect(() => {
    nextBtnRef.current?.focus();
    if (typeof window === 'undefined') return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose(dontShowAgain);
      } else if (event.key === 'ArrowRight') {
        setStepIndex((i) => Math.min(TUTORIAL_STEPS.length - 1, i + 1));
      } else if (event.key === 'ArrowLeft') {
        setStepIndex((i) => Math.max(0, i - 1));
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [dontShowAgain, onClose]);

  return (
    <SpotlightOverlay
      targetSelector={current.targetSelector}
      preferredSide={current.preferredSide}
      zIndex={45}
      ariaLabel={`Hướng dẫn tương tác · ${current.tag}`}
      onBackdropClick={() => onClose(dontShowAgain)}
    >
      <div className="tour-card-inner" role="tabpanel">
        <div className="tour-card-header">
          <span className="tour-step-pill">
            <ScanLine size={12} /> {current.tag}
          </span>
          <div className="tour-dots" role="tablist" aria-label="Các bước hướng dẫn">
            {TUTORIAL_STEPS.map((item, idx) => (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={idx === stepIndex}
                aria-label={`${item.tag}: ${item.title}`}
                className={`tour-dot${idx === stepIndex ? ' active' : idx < stepIndex ? ' done' : ''}`}
                onClick={() => setStepIndex(idx)}
              >
                {item.num}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="tour-close-btn"
            aria-label="Đóng hướng dẫn"
            onClick={() => onClose(dontShowAgain)}
          >
            <X size={14} />
          </button>
        </div>

        <div className="tour-title-row">
          <span className="tour-title-icon"><StepIcon size={16} /></span>
          <div>
            <h3>{current.title}</h3>
            <p className="tour-desc">{current.description}</p>
          </div>
        </div>

        {current.visual && (
          <div className="tour-visual">
            <TutorialOpticalScene stepId={current.id} />
            {current.visual}
          </div>
        )}

        {current.bullets && current.bullets.length > 0 && (
          <ul className="tour-bullets">
            {current.bullets.map((line, idx) => <li key={idx}>{line}</li>)}
          </ul>
        )}

        {current.swatches && (
          <div className="tour-swatches">
            {current.swatches.map((swatch) => (
              <span className="tutorial-swatch" key={swatch.label}>
                <i className={`swatch-box ${swatch.cls}`} aria-hidden="true" />
                {swatch.label}
              </span>
            ))}
          </div>
        )}

        {current.actionKey && (
          <button
            type="button"
            className="tour-try-btn"
            onClick={() => {
              if (current.actionKey === 'open-builder') onOpenCustomBuilder?.(dontShowAgain);
              else if (current.actionKey === 'wall-tool') onActivateWallTool?.(dontShowAgain);
            }}
          >
            <Sparkles size={13} /> {current.actionLabel} <ArrowRight size={13} />
          </button>
        )}

        <p className="tour-live-tip">Vùng sáng đang mở tương tác — bấm thử trực tiếp trên giao diện.</p>

        <div className="tour-footer">
          <label className="field-check">
            <input type="checkbox" checked={dontShowAgain} onChange={(event) => setDontShowAgain(event.target.checked)} />
            <span>Đừng hiện lại</span>
          </label>
          <div className="tour-nav-actions">
            {stepIndex > 0 && (
              <button type="button" onClick={() => setStepIndex((i) => Math.max(0, i - 1))}>Quay lại</button>
            )}
            {stepIndex < TUTORIAL_STEPS.length - 1 ? (
              <>
                <button type="button" onClick={() => onClose(dontShowAgain)}>Bỏ qua</button>
                <button ref={nextBtnRef} type="button" className="primary" onClick={() => setStepIndex((i) => Math.min(TUTORIAL_STEPS.length - 1, i + 1))}>
                  Tiếp theo
                </button>
              </>
            ) : (
              <button ref={nextBtnRef} type="button" className="primary" onClick={() => onClose(dontShowAgain)}>
                Bắt đầu thiết kế
              </button>
            )}
          </div>
        </div>
      </div>
    </SpotlightOverlay>
  );
}
