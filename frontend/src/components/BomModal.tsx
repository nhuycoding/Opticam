import { useEffect, useRef, useState } from 'react';
import type { Layout, Score } from '../types';
import { buildCameraSchedule, scheduleToCsv } from '../core/bom';
import { download } from '../core/io';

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
        className="modal-box"
        role="dialog"
        aria-modal="true"
        aria-labelledby="bom-title"
        aria-describedby="bom-description"
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="bom-title">Bảng thông số lắp đặt camera</h2>
        <p id="bom-description" className="muted">{layout.name} · tiêu chuẩn IEC 62676-4 DORI</p>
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
                <th scope="col">Mục tiêu</th>
              </tr>
            </thead>
            <tbody>
              {schedule.rows.map((r) => (
                <tr key={r.id}>
                  <td>{r.id}</td>
                  <td>{r.name}</td>
                  <td>{r.mountLabel}</td>
                  <td>({r.x.toFixed(1)}, {r.y.toFixed(1)}, {r.z.toFixed(1)}) m</td>
                  <td>{r.pan}°</td>
                  <td>{r.tilt}°</td>
                  <td>{r.fov}°</td>
                  <td>{r.res} px</td>
                  <td>{r.range} m</td>
                  <td>{r.target}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p>
          <b>{summary.totalCameras}</b> camera ({summary.wallCameras} tường / {summary.ceilingCameras} trần)
          {' · '}Đỏ <b>{summary.redPct.toFixed(1)}%</b>
          {' · '}Vàng <b>{summary.yellowPct.toFixed(1)}%</b>
          {summary.handCoveragePct != null && <> · Tầm tay 1.0 m <b>{summary.handCoveragePct.toFixed(1)}%</b></>}
          {' · '}Điểm <b>{summary.weightedScore.toFixed(1)}</b>
        </p>
        <div className="row">
          <button onClick={() => {
            download('opticam_camera_schedule.csv', scheduleToCsv(layout, score), 'text/csv;charset=utf-8');
            setCsvSaved(true);
            setTimeout(() => setCsvSaved(false), 1800);
          }}>{csvSaved ? 'Đã tải CSV ✓' : 'Tải CSV'}</button>
          <button ref={closeButton} onClick={onClose}>Đóng</button>
        </div>
      </div>
    </div>
  );
}
