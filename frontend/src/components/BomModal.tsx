import { useEffect, useRef, useState } from 'react';
import type { Layout, Score } from '../types';
import { buildCameraSchedule, scheduleToCsv } from '../core/bom';
import { download } from '../core/io';
import { CameraFovCompass } from './motion/OpticalGraphics';

export function BomModal({ layout, score, onClose }: { layout: Layout; score?: Score; onClose: () => void }) {
  const schedule = buildCameraSchedule(layout, score);
  const { summary } = schedule;
  const closeButton = useRef<HTMLButtonElement>(null);
  const [csvSaved, setCsvSaved] = useState(false);

  useEffect(() => {
    const previouslyFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    closeButton.current?.focus();

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
        return;
      }
      if (event.key !== 'Tab') return;

      const dialog = closeButton.current?.closest('[role="dialog"]');
      const focusable = dialog?.querySelectorAll<HTMLElement>(
        'button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'
      );
      if (!focusable?.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && (document.activeElement === first || !dialog?.contains(document.activeElement))) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (document.activeElement === last || !dialog?.contains(document.activeElement))) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);

    return () => {
      document.removeEventListener('keydown', onKeyDown);
      document.body.style.overflow = previousOverflow;
      if (previouslyFocused?.isConnected) previouslyFocused.focus();
    };
  }, [onClose]);

  return (
    <div className="modal" role="presentation" onClick={onClose}>
      <div
        className="modal-box bom-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="bom-title"
        aria-describedby="bom-description"
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="bom-head">
          <div>
            <span className="eyebrow">HỒ SƠ LẮP ĐẶT KỸ THUẬT</span>
            <h2 id="bom-title">Bảng thông số lắp đặt camera</h2>
            <p id="bom-description" className="muted">{layout.name} · tiêu chuẩn IEC 62676-4 DORI</p>
          </div>
        </div>
        <div className="bom-summary-strip" aria-label="Tóm tắt thông số hệ thống">
          <div className="bom-stat-card">
            <span>Tổng camera</span>
            <strong>{summary.totalCameras} ({summary.wallCameras} tường / {summary.ceilingCameras} trần)</strong>
          </div>
          <div className="bom-stat-card">
            <span>Độ phủ Đỏ / Vàng</span>
            <strong className={summary.redPct >= 95 ? 'pass' : undefined}>
              {summary.redPct.toFixed(1)}% / {summary.yellowPct.toFixed(1)}%
            </strong>
          </div>
          <div className="bom-stat-card">
            <span>Tầm tay 1.0 m</span>
            <strong className={(summary.handCoveragePct ?? 0) >= 80 ? 'pass' : undefined}>
              {summary.handCoveragePct != null ? `${summary.handCoveragePct.toFixed(1)}%` : '—'}
            </strong>
          </div>
          <div className="bom-stat-card">
            <span>Điểm Σ W × DORI</span>
            <strong>{summary.weightedScore.toFixed(1)}</strong>
          </div>
        </div>
        <div className="scroll-x">
          <table aria-label="Bảng thông số lắp đặt camera">
            <thead>
              <tr>
                <th scope="col">Mã</th>
                <th scope="col">Tên / Model</th>
                <th scope="col">Kiểu lắp</th>
                <th scope="col">Tọa độ (X, Y, Z)</th>
                <th scope="col">Pan°</th>
                <th scope="col">Tilt°</th>
                <th scope="col">FOV°</th>
                <th scope="col">Độ phân giải</th>
                <th scope="col">Tầm xa</th>
              </tr>
            </thead>
            <tbody>
              {schedule.rows.map((r) => (
                <tr key={r.id}>
                  <td>{r.id}</td>
                  <td>{r.name}</td>
                  <td>{r.mountLabel}</td>
                  <td>({r.x.toFixed(1)}, {r.y.toFixed(1)}, {r.z.toFixed(1)}) m</td>
                  <td>
                    <span className="bom-compass-cell">
                      <CameraFovCompass size={22} pan={r.pan} fov={r.fov} mount={r.mount} />
                      {r.pan}°
                    </span>
                  </td>
                  <td>{r.tilt}°</td>
                  <td>{r.fov}°</td>
                  <td>{r.res} px</td>
                  <td>{r.range} m</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="bom-footer">
          <button
            className="primary"
            onClick={() => {
              download('opticam_camera_schedule.csv', scheduleToCsv(layout, score), 'text/csv;charset=utf-8');
              setCsvSaved(true);
              setTimeout(() => setCsvSaved(false), 1800);
            }}
          >
            {csvSaved ? 'Đã tải CSV ✓' : 'Tải CSV'}
          </button>
          <button ref={closeButton} onClick={onClose}>Đóng</button>
        </div>
      </div>
    </div>
  );
}
