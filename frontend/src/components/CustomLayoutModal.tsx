import { useEffect, useMemo, useRef, useState } from 'react';
import { Camera, FileUp, HelpCircle, Layers, PenTool, RotateCw, Ruler, Sparkles, X } from 'lucide-react';
import { importBlueprintLayout, importPhotosLayout, type ImportedLayoutResponse } from '../core/api';
import { buildCustomLayout, type CustomRoomShape } from '../core/editor';
import { floorArea, floorOutline } from '../core/footprint';
import type { Layout, Person } from '../types';
import { NumberField } from './NumberField';
import { SpotlightOverlay } from './SpotlightOverlay';

export type CustomBuilderMode = CustomRoomShape | 'draw';
type ModalTab = 'shapes' | 'blueprint' | 'photos';
type CalUnit = 'm' | 'ft' | 'in';

function toMeters(value: number, unit: CalUnit): number {
  if (unit === 'ft') return value * 0.3048;
  if (unit === 'in') return value * 0.0254;
  return value;
}

const SHAPE_OPTIONS: Array<{ id: CustomBuilderMode; label: string; hint: string }> = [
  { id: 'rect', label: 'Chữ nhật', hint: 'Phổ thông' },
  { id: 'l-shape', label: 'Chữ L', hint: 'Khuyết góc' },
  { id: 'chamfer', label: 'Vát góc', hint: 'Góc phố' },
  { id: 'trapezoid', label: 'Hình thang', hint: 'Mặt tiền xéo' },
  { id: 'draw', label: 'Tự vẽ tường bao', hint: 'Chấm đỉnh trên lưới' },
];

const BUILDER_TOUR_STEPS = [
  {
    id: 0,
    tag: 'Bước 1/3',
    title: 'Chọn dáng tường bao hoặc Tự vẽ đa giác',
    selector: '[data-layout-tour="shapes"]',
    side: 'right' as const,
    icon: PenTool,
    body: (
      <>
        Chọn nhanh <strong>4 khuôn phòng bán lẻ</strong> phổ biến (<strong>Chữ nhật, Chữ L, Vát góc, Hình thang</strong>) hoặc chọn <strong>Tự vẽ tường bao</strong> để chấm từng góc tường trực tiếp trên mặt bằng.
      </>
    ),
  },
  {
    id: 1,
    tag: 'Bước 2/3',
    title: 'Thiết lập Rộng × Dài, Trần & Độ mịn lưới',
    selector: '[data-layout-tour="dims"]',
    side: 'right' as const,
    icon: Ruler,
    body: (
      <>
        Chỉnh <strong>kích thước phủ ngoài (3–40 m)</strong>, <strong>cao độ trần (2.4–6.0 m)</strong> ảnh hưởng trực tiếp tầm camera trần, và <strong>độ mịn lưới tính toán (0.25–1.0 m)</strong>.
      </>
    ),
  },
  {
    id: 2,
    tag: 'Bước 3/3',
    title: 'Xoay khung 90° & Chọn gói khởi tạo',
    selector: '[data-layout-tour="preview"]',
    side: 'left' as const,
    icon: Layers,
    body: (
      <>
        Dùng nút <strong>Xoay 90°</strong> trên bản xem trước để đảo chiều cửa / góc khuyết chữ L, chọn <strong>Tường bao trống</strong> hoặc <strong>Cửa + Quầy POS + 4 Cam</strong>, rồi bấm <strong>Tạo mặt bằng</strong>.
      </>
    ),
  },
];

function LayoutPreviewSvg({ layout }: { layout: Layout }) {
  const outline = floorOutline(layout);
  const pad = 1.4;
  const vbW = layout.widthM + pad * 2;
  const vbH = layout.heightM + pad * 2;
  const polyPoints = outline.map(([x, y]) => `${x + pad},${y + pad}`).join(' ');
  return (
    <svg viewBox={`0 0 ${vbW} ${vbH}`} className="custom-preview-svg" aria-label="Xem trước mặt bằng">
      <polygon points={polyPoints} fill="#f3f3e9" stroke="#647156" strokeWidth={Math.max(0.12, Math.max(vbW, vbH) * 0.015)} strokeLinejoin="round" />
      {layout.rooms?.map((rm) => (
        <polygon
          key={rm.id}
          points={rm.polygon.map(([x, y]) => `${x + pad},${y + pad}`).join(' ')}
          fill={rm.monitor ? 'rgba(100, 113, 86, 0.05)' : 'rgba(120, 120, 120, 0.16)'}
          stroke="#7b876d"
          strokeDasharray={rm.monitor ? undefined : '0.25 0.18'}
          strokeWidth={Math.max(0.05, Math.max(vbW, vbH) * 0.006)}
        />
      ))}
      {layout.obstacles.map((obs) => (
        obs.polygon && obs.polygon.length >= 3 ? (
          <polygon
            key={obs.id}
            points={obs.polygon.map(([px, py]) => `${obs.x + px + pad},${obs.y + py + pad}`).join(' ')}
            fill={obs.type === 'pos' ? '#d6c4a5' : obs.type === 'entrance' ? '#b7d4c0' : '#fffefb'}
            stroke="#765d42"
            strokeWidth={Math.max(0.06, Math.max(vbW, vbH) * 0.008)}
            strokeLinejoin="round"
            transform={`rotate(${obs.angle} ${obs.x + obs.w / 2 + pad} ${obs.y + obs.h / 2 + pad})`}
          />
        ) : (
          <rect
            key={obs.id}
            x={obs.x + pad}
            y={obs.y + pad}
            width={obs.w}
            height={obs.h}
            fill={obs.type === 'pos' ? '#d6c4a5' : obs.type === 'entrance' ? '#b7d4c0' : '#fffefb'}
            stroke="#765d42"
            strokeWidth={Math.max(0.06, Math.max(vbW, vbH) * 0.008)}
            transform={`rotate(${obs.angle} ${obs.x + obs.w / 2 + pad} ${obs.y + obs.h / 2 + pad})`}
          />
        )
      ))}
      {layout.cameras.map((cam) => (
        <circle key={cam.id} cx={cam.x + pad} cy={cam.y + pad} r={Math.max(0.18, Math.max(vbW, vbH) * 0.022)} fill="#765d42" />
      ))}
      <text x={vbW / 2} y={pad * 0.55} textAnchor="middle" fontSize={Math.max(0.45, vbH * 0.055)} fill="#59634f">
        {layout.widthM} m
      </text>
      <text x={pad * 0.45} y={vbH / 2} textAnchor="middle" fontSize={Math.max(0.45, vbH * 0.055)} fill="#59634f" transform={`rotate(-90 ${pad * 0.45} ${vbH / 2})`}>
        {layout.heightM} m
      </text>
    </svg>
  );
}

export function CustomLayoutModal({
  initialShowTour = false,
  onCancel,
  onCreate,
  onStartPolygonDraw,
}: {
  initialShowTour?: boolean;
  onCancel: () => void;
  onCreate: (built: { layout: Layout; people: Person[]; underlayDataUrl?: string }) => void;
  onStartPolygonDraw: (seed: { name: string; widthM: number; heightM: number; ceilingHeight: number; gridM: number }) => void;
}) {
  const [modalTab, setModalTab] = useState<ModalTab>('shapes');
  const [name, setName] = useState('Mặt bằng tự thiết kế');
  const [shape, setShape] = useState<CustomBuilderMode>('rect');
  const [widthM, setWidthM] = useState(10);
  const [heightM, setHeightM] = useState(6);
  const [ceilingHeight, setCeilingHeight] = useState(3.2);
  const [gridM, setGridM] = useState(0.5);
  const [turns90, setTurns90] = useState(0);
  const [starterKit, setStarterKit] = useState<'empty' | 'basic'>('basic');
  const [tourStep, setTourStep] = useState<number | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement>(null);

  // Blueprint & Photo import state
  const [bpFile, setBpFile] = useState<File | null>(null);
  const [bpPreviewUrl, setBpPreviewUrl] = useState<string | null>(null);
  const [bpWidthOpt, setBpWidthOpt] = useState('');
  const [bpHeightOpt, setBpHeightOpt] = useState('');
  const [bpCalPts, setBpCalPts] = useState<Array<[number, number]>>([]);
  const [bpCalMeters, setBpCalMeters] = useState('5');
  const [bpCalUnit, setBpCalUnit] = useState<CalUnit>('m');
  const [keepUnderlay, setKeepUnderlay] = useState(true);

  const [photoFiles, setPhotoFiles] = useState<File[]>([]);
  const [photoPreviews, setPhotoPreviews] = useState<string[]>([]);
  const [activePhotoIdx, setActivePhotoIdx] = useState(0);
  const [phWidthOpt, setPhWidthOpt] = useState('');
  const [phHeightOpt, setPhHeightOpt] = useState('');
  const [phCalPts, setPhCalPts] = useState<Array<[number, number]>>([]);
  const [phCalMeters, setPhCalMeters] = useState('3');
  const [phCalUnit, setPhCalUnit] = useState<CalUnit>('m');

  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState('');
  const [importedResult, setImportedResult] = useState<ImportedLayoutResponse | null>(null);
  const [bpDragOver, setBpDragOver] = useState(false);
  const [phDragOver, setPhDragOver] = useState(false);

  useEffect(() => {
    if (!initialShowTour) return;
    if (typeof window === 'undefined') {
      setTourStep(0);
      return;
    }
    const timer = window.setTimeout(() => setTourStep(0), 60);
    return () => window.clearTimeout(timer);
  }, [initialShowTour]);

  useEffect(() => {
    closeBtnRef.current?.focus();
    if (typeof window === 'undefined') return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        if (tourStep !== null) setTourStep(null);
        else onCancel();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onCancel, tourStep]);

  useEffect(() => {
    return () => {
      if (bpPreviewUrl) URL.revokeObjectURL(bpPreviewUrl);
      photoPreviews.forEach((u) => URL.revokeObjectURL(u));
    };
  }, [bpPreviewUrl, photoPreviews]);

  const previewBuilt = useMemo(() => {
    if (shape === 'draw') return null;
    return buildCustomLayout({
      name,
      shape,
      widthM,
      heightM,
      gridM,
      ceilingHeight,
      turns90,
      starterKit,
    });
  }, [name, shape, widthM, heightM, gridM, ceilingHeight, turns90, starterKit]);

  const rotatePreview90 = () => {
    setTurns90((t) => (t + 1) % 4);
  };

  const submitBuilder = () => {
    if (modalTab !== 'shapes') {
      if (!importedResult) return;
      const rawLay = importedResult.layout;
      onCreate({
        layout: {
          ...rawLay,
          pixelsPerMeter: rawLay.pixelsPerMeter || 68,
          risk: rawLay.risk ?? {},
          riskStrokes: rawLay.riskStrokes ?? [],
          cameras: rawLay.cameras ?? [],
          obstacles: (rawLay.obstacles ?? []).map((o: any, idx: number) => ({
            ...o,
            id: o.id || `IMP-${idx + 1}`,
            label: o.label || o.name || (o.type === 'pos' ? 'POS' : o.type === 'entrance' ? 'Cửa' : 'Kệ'),
          })),
        },
        people: [],
        underlayDataUrl: keepUnderlay ? importedResult.meta.underlayDataUrl : undefined,
      });
      return;
    }
    if (shape === 'draw') {
      const rotatedW = turns90 % 2 === 1 ? heightM : widthM;
      const rotatedH = turns90 % 2 === 1 ? widthM : heightM;
      onStartPolygonDraw({ name, widthM: rotatedW, heightM: rotatedH, ceilingHeight, gridM });
      return;
    }
    if (previewBuilt) onCreate(previewBuilt);
  };

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    submitBuilder();
  };

  const onSelectBlueprint = (file: File | null) => {
    if (bpPreviewUrl) URL.revokeObjectURL(bpPreviewUrl);
    setBpFile(file);
    setBpCalPts([]);
    setImportedResult(null);
    setImportError('');
    if (file && file.type.startsWith('image/')) {
      setBpPreviewUrl(URL.createObjectURL(file));
    } else {
      setBpPreviewUrl(null);
    }
  };

  const onSelectPhotos = (files: FileList | null) => {
    photoPreviews.forEach((u) => URL.revokeObjectURL(u));
    const list = files ? Array.from(files).slice(0, 20) : [];
    setPhotoFiles(list);
    setPhotoPreviews(list.map((f) => URL.createObjectURL(f)));
    setActivePhotoIdx(0);
    setPhCalPts([]);
    setImportedResult(null);
    setImportError('');
  };

  const handleClickCalPoint = (
    e: React.MouseEvent<HTMLDivElement>,
    setter: React.Dispatch<React.SetStateAction<Array<[number, number]>>>
  ) => {
    const imgEl = e.currentTarget.querySelector('img');
    const rect = (imgEl ?? e.currentTarget).getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    setter((prev) => (prev.length >= 2 ? [[nx, ny]] : [...prev, [nx, ny]]));
  };

  const runBlueprintImport = async () => {
    if (!bpFile) return;
    setImporting(true);
    setImportError('');
    try {
      const fd = new FormData();
      fd.append('file', bpFile);
      fd.append('ceilingHeight', String(ceilingHeight));
      if (bpWidthOpt.trim()) fd.append('widthM', bpWidthOpt.trim());
      if (bpHeightOpt.trim()) fd.append('heightM', bpHeightOpt.trim());
      if (bpCalPts.length === 2 && Number(bpCalMeters) > 0) {
        fd.append('calibrationLine', JSON.stringify({
          x1: bpCalPts[0][0], y1: bpCalPts[0][1],
          x2: bpCalPts[1][0], y2: bpCalPts[1][1],
          meters: toMeters(Number(bpCalMeters), bpCalUnit),
        }));
      }
      const res = await importBlueprintLayout(fd);
      setImportedResult(res);
    } catch (err: any) {
      setImportError(err?.message || 'Không thể phân tích bản vẽ.');
    } finally {
      setImporting(false);
    }
  };

  const runPhotosImport = async () => {
    if (!photoFiles.length) return;
    setImporting(true);
    setImportError('');
    try {
      const fd = new FormData();
      photoFiles.forEach((f) => fd.append('files', f));
      fd.append('ceilingHeight', String(ceilingHeight));
      if (phWidthOpt.trim()) fd.append('widthM', phWidthOpt.trim());
      if (phHeightOpt.trim()) fd.append('heightM', phHeightOpt.trim());
      if (phCalPts.length === 2 && Number(phCalMeters) > 0) {
        fd.append('photoScaleLine', JSON.stringify({
          imageIndex: activePhotoIdx,
          x1: phCalPts[0][0], y1: phCalPts[0][1],
          x2: phCalPts[1][0], y2: phCalPts[1][1],
          meters: toMeters(Number(phCalMeters), phCalUnit),
        }));
      }
      const res = await importPhotosLayout(fd);
      setImportedResult(res);
    } catch (err: any) {
      setImportError(err?.message || 'Không thể tái tạo mô hình từ ảnh.');
    } finally {
      setImporting(false);
    }
  };

  const activeTour = tourStep !== null ? BUILDER_TOUR_STEPS[tourStep] : null;
  const TourIcon = activeTour?.icon ?? HelpCircle;

  return (
    <div
      className="modal"
      role="dialog"
      aria-modal="true"
      aria-labelledby="custom-layout-title"
      onClick={(event) => { if (event.target === event.currentTarget && tourStep === null) onCancel(); }}
    >
      <form className="modal-box custom-layout-modal" onSubmit={handleSubmit}>
        <div className="tutorial-header">
          <div>
            <span className="eyebrow">TRÌNH TẠO MẶT BẰNG MỚI</span>
            <h2 id="custom-layout-title">Tự tạo layout &amp; khung tường cửa hàng</h2>
          </div>
          <div className="custom-modal-head-actions">
            {modalTab === 'shapes' && (
              <button
                type="button"
                className="custom-tour-trigger"
                aria-label="Hướng dẫn tạo layout"
                onClick={() => setTourStep(0)}
              >
                <Sparkles size={13} /> Hướng dẫn 3 bước
              </button>
            )}
            <button ref={closeBtnRef} type="button" className="tutorial-close" aria-label="Đóng trình tạo layout" onClick={onCancel}>
              <X size={16} />
            </button>
          </div>
        </div>

        <div className="import-mode-tabs" role="tablist" aria-label="Phương thức tạo mặt bằng">
          <button
            type="button"
            role="tab"
            aria-selected={modalTab === 'shapes'}
            className={`import-mode-tab${modalTab === 'shapes' ? ' active' : ''}`}
            onClick={() => setModalTab('shapes')}
          >
            <PenTool size={14} /> Tự chọn dáng &amp; vẽ tay
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={modalTab === 'blueprint'}
            className={`import-mode-tab${modalTab === 'blueprint' ? ' active' : ''}`}
            onClick={() => { setModalTab('blueprint'); setImportError(''); }}
          >
            <FileUp size={14} /> Từ Bản vẽ (PNG/PDF/DXF)
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={modalTab === 'photos'}
            className={`import-mode-tab${modalTab === 'photos' ? ' active' : ''}`}
            onClick={() => { setModalTab('photos'); setImportError(''); }}
          >
            <Camera size={14} /> Từ Ảnh chụp cửa hàng
          </button>
        </div>

        {modalTab === 'shapes' && (
          <div className="custom-layout-grid">
            <div className="custom-layout-form">
              <label className="field">
                <span>Tên cửa hàng</span>
                <input
                  type="text"
                  value={name}
                  maxLength={60}
                  placeholder="Ví dụ: Cửa hàng 24h"
                  onChange={(e) => setName(e.target.value)}
                />
              </label>

              <div className="field" data-layout-tour="shapes">
                <span>Dáng mặt bằng tường bao</span>
                <div className="shape-option-grid" role="radiogroup" aria-label="Dáng mặt bằng tường bao">
                  {SHAPE_OPTIONS.map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      className={`shape-option-btn${shape === opt.id ? ' active' : ''}`}
                      aria-pressed={shape === opt.id}
                      onClick={() => setShape(opt.id)}
                    >
                      <strong>{opt.label}</strong>
                      <small>{opt.hint}</small>
                    </button>
                  ))}
                </div>
              </div>

              <div className="custom-dims-block" data-layout-tour="dims">
                <div className="row room-dim-pair">
                  <NumberField
                    label={shape === 'draw' ? 'Khung lưới rộng (m)' : 'Rộng gốc (m)'}
                    stepName="Rộng mẫu mới"
                    value={widthM}
                    min={3}
                    max={40}
                    step={0.5}
                    unit="m"
                    stepButtons
                    onChange={setWidthM}
                  />
                  <NumberField
                    label={shape === 'draw' ? 'Khung lưới dài (m)' : 'Dài gốc (m)'}
                    stepName="Dài mẫu mới"
                    value={heightM}
                    min={3}
                    max={40}
                    step={0.5}
                    unit="m"
                    stepButtons
                    onChange={setHeightM}
                  />
                </div>

                <div className="row room-dim-pair">
                  <NumberField
                    label="Chiều cao trần (m)"
                    stepName="Trần mẫu mới"
                    value={ceilingHeight}
                    min={2.4}
                    max={6}
                    step={0.1}
                    unit="m"
                    stepButtons
                    onChange={setCeilingHeight}
                  />
                  <NumberField
                    label="Độ mịn lưới (m)"
                    stepName="Lưới mẫu mới"
                    value={gridM}
                    min={0.1}
                    max={2}
                    step={0.05}
                    buttonStep={0.1}
                    unit="m"
                    stepButtons
                    onChange={setGridM}
                  />
                </div>
              </div>

              {shape !== 'draw' && (
                <div className="field">
                  <span>Khởi tạo nội thất ban đầu</span>
                  <div className="segmented-pills segmented-2" role="group" aria-label="Khởi tạo nội thất ban đầu">
                    <button type="button" className={starterKit === 'basic' ? 'active' : ''} onClick={() => setStarterKit('basic')}>
                      Cửa + Quầy POS + 4 Cam
                    </button>
                    <button type="button" className={starterKit === 'empty' ? 'active' : ''} onClick={() => setStarterKit('empty')}>
                      Tường bao trống
                    </button>
                  </div>
                </div>
              )}
            </div>

            <div className="custom-layout-preview" data-layout-tour="preview">
              <div className="custom-preview-head">
                <strong>
                  {shape === 'draw'
                    ? 'Vẽ đường bao trên sơ đồ'
                    : `${previewBuilt!.layout.widthM} × ${previewBuilt!.layout.heightM} m · ${floorArea(previewBuilt!.layout)} m²`}
                </strong>
                {shape !== 'draw' && (
                  <button type="button" className="preview-rotate-btn" onClick={rotatePreview90} title="Xoay toàn bộ khung & nội thất 90°">
                    <RotateCw size={12} /> Xoay 90° ({turns90 * 90}°)
                  </button>
                )}
              </div>

              <div className="custom-preview-stage">
                {shape === 'draw' ? (
                  <div className="custom-draw-placeholder">
                    <PenTool size={26} />
                    <strong>Chế độ vẽ đường bao tự do</strong>
                    <p>Nhấp các góc tường trực tiếp trên mặt bằng {widthM}×{heightM} m rồi nhấn <b>Hoàn tất khung</b> để dựng tường bao đa giác bất kỳ.</p>
                  </div>
                ) : <LayoutPreviewSvg layout={previewBuilt!.layout} />}
              </div>
              <p className="custom-preview-note">
                Sau khi tạo, bạn có thể dùng công cụ <b>Dựng vách (W)</b> ở thanh bên trái để ngăn kho hoặc dựng vách bất kỳ.
              </p>
            </div>
          </div>
        )}

        {modalTab === 'blueprint' && (
          <div className="custom-layout-grid">
            <div className="custom-layout-form">
              <label
                className={`import-dropzone${bpDragOver ? ' dragging' : ''}`}
                onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); setBpDragOver(true); }}
                onDragLeave={(e) => { e.preventDefault(); e.stopPropagation(); setBpDragOver(false); }}
                onDrop={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  setBpDragOver(false);
                  const file = e.dataTransfer.files?.[0] ?? null;
                  if (file) onSelectBlueprint(file);
                }}
              >
                <FileUp size={20} />
                <span>{bpFile ? bpFile.name : 'Kéo thả hoặc bấm để chọn bản vẽ (.png, .jpg, .pdf, .dxf)'}</span>
                <input
                  type="file"
                  accept=".png,.jpg,.jpeg,.webp,.pdf,.dxf"
                  hidden
                  onChange={(e) => onSelectBlueprint(e.target.files?.[0] ?? null)}
                />
              </label>

              <div className="row room-dim-pair">
                <label className="field">
                  <span>Rộng (m, tùy chọn)</span>
                  <input type="number" step="0.1" min="3" max="40" placeholder="Tự nhận diện" value={bpWidthOpt} onChange={(e) => setBpWidthOpt(e.target.value)} />
                </label>
                <label className="field">
                  <span>Dài (m, tùy chọn)</span>
                  <input type="number" step="0.1" min="3" max="40" placeholder="Tự nhận diện" value={bpHeightOpt} onChange={(e) => setBpHeightOpt(e.target.value)} />
                </label>
              </div>

              {bpPreviewUrl && (
                <div className="import-cal-wrap">
                  <div className="import-cal-head">
                    <span>Hiệu chuẩn 2 điểm trên ảnh (tùy chọn): {bpCalPts.length}/2 điểm</span>
                    <input type="number" step="0.1" min="0.5" max="1500" value={bpCalMeters} onChange={(e) => setBpCalMeters(e.target.value)} aria-label="Chiều dài chuẩn" />
                    <div className="import-unit-pills" role="group" aria-label="Đơn vị hiệu chuẩn bản vẽ">
                      {(['m', 'ft', 'in'] as CalUnit[]).map((u) => (
                        <button key={u} type="button" className={bpCalUnit === u ? 'active' : ''} onClick={() => setBpCalUnit(u)}>{u}</button>
                      ))}
                    </div>
                  </div>
                  <div className="import-cal-canvas" onClick={(e) => handleClickCalPoint(e, setBpCalPts)}>
                    <img src={bpPreviewUrl} alt="Bản vẽ tải lên" />
                    <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="import-cal-overlay">
                      {bpCalPts.map(([px, py], i) => <circle key={i} cx={px * 100} cy={py * 100} r="1.8" fill="#c94b2d" />)}
                      {bpCalPts.length === 2 && (
                        <line x1={bpCalPts[0][0] * 100} y1={bpCalPts[0][1] * 100} x2={bpCalPts[1][0] * 100} y2={bpCalPts[1][1] * 100} stroke="#c94b2d" strokeWidth="1.2" />
                      )}
                    </svg>
                  </div>
                </div>
              )}

              <button type="button" className="primary" disabled={!bpFile || importing} onClick={runBlueprintImport}>
                {importing ? 'Đang phân tích bản vẽ…' : 'Phân tích bản vẽ'}
              </button>
              {importError && <p className="import-error" role="alert">{importError}</p>}
            </div>

            <div className="custom-layout-preview">
              <div className="custom-preview-head">
                <strong>
                  {importedResult
                    ? `${importedResult.layout.widthM} × ${importedResult.layout.heightM} m · ${importedResult.layout.obstacles.length} vật thể`
                    : 'Xem trước kết quả tách bản vẽ'}
                </strong>
                {importedResult && <span className="import-mode-badge">{importedResult.meta.mode}</span>}
              </div>
              <div className="custom-preview-stage">
                {importedResult ? <LayoutPreviewSvg layout={importedResult.layout} /> : (
                  <div className="custom-draw-placeholder">
                    <FileUp size={24} />
                    <strong>Chưa có dữ liệu phân tích</strong>
                    <p>Tải bản vẽ DXF, PDF hoặc PNG/JPG rồi bấm <b>Phân tích bản vẽ</b>.</p>
                  </div>
                )}
              </div>
              {importedResult?.meta.warnings.map((w, i) => <p key={i} className="import-warn">{w}</p>)}
              {importedResult?.layout.rooms && importedResult.layout.rooms.length > 0 && (
                <div className="import-rooms-list">
                  <span className="import-rooms-title">Phòng / Khu vực phát hiện ({importedResult.layout.rooms.length}):</span>
                  <div className="import-rooms-pills">
                    {importedResult.layout.rooms.map((rm) => (
                      <button
                        key={rm.id}
                        type="button"
                        className={`import-room-pill${rm.monitor ? ' active' : ''}`}
                        title="Bấm để bật/tắt giám sát camera cho phòng này"
                        onClick={() => setImportedResult((cur) => {
                          if (!cur) return cur;
                          return {
                            ...cur,
                            layout: {
                              ...cur.layout,
                              rooms: cur.layout.rooms?.map((item) => item.id === rm.id ? { ...item, monitor: !item.monitor } : item),
                            },
                          };
                        })}
                      >
                        {rm.name} · {rm.monitor ? 'Giám sát' : 'Không cam'}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {importedResult?.meta.underlayDataUrl && (
                <label className="import-underlay-check">
                  <input type="checkbox" checked={keepUnderlay} onChange={(e) => setKeepUnderlay(e.target.checked)} />
                  <span>Giữ bản vẽ làm ảnh nền đối chiếu trên 2.5D</span>
                </label>
              )}
            </div>
          </div>
        )}

        {modalTab === 'photos' && (
          <div className="custom-layout-grid">
            <div className="custom-layout-form">
              <label
                className={`import-dropzone${phDragOver ? ' dragging' : ''}`}
                onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); setPhDragOver(true); }}
                onDragLeave={(e) => { e.preventDefault(); e.stopPropagation(); setPhDragOver(false); }}
                onDrop={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  setPhDragOver(false);
                  if (e.dataTransfer.files?.length) onSelectPhotos(e.dataTransfer.files);
                }}
              >
                <Camera size={20} />
                <span>{photoFiles.length ? `Đã chọn ${photoFiles.length} ảnh chụp` : 'Kéo thả hoặc bấm để chọn 2–20 ảnh chụp cửa hàng'}</span>
                <input
                  type="file"
                  accept="image/*"
                  multiple
                  hidden
                  onChange={(e) => onSelectPhotos(e.target.files)}
                />
              </label>

              <div className="row room-dim-pair">
                <label className="field">
                  <span>Rộng ước lượng (m)</span>
                  <input type="number" step="0.1" min="3" max="40" placeholder="Theo trần / đường chuẩn" value={phWidthOpt} onChange={(e) => setPhWidthOpt(e.target.value)} />
                </label>
                <label className="field">
                  <span>Dài ước lượng (m)</span>
                  <input type="number" step="0.1" min="3" max="40" placeholder="Theo trần / đường chuẩn" value={phHeightOpt} onChange={(e) => setPhHeightOpt(e.target.value)} />
                </label>
              </div>

              {photoPreviews.length > 0 && (
                <div className="import-cal-wrap">
                  <div className="import-thumbs">
                    {photoPreviews.map((url, idx) => (
                      <button key={idx} type="button" className={idx === activePhotoIdx ? 'active' : ''} onClick={() => { setActivePhotoIdx(idx); setPhCalPts([]); }}>
                        <img src={url} alt={`Ảnh ${idx + 1}`} />
                      </button>
                    ))}
                  </div>
                  <div className="import-cal-head">
                    <span>Đánh dấu 1 đoạn chuẩn (tùy chọn): {phCalPts.length}/2 điểm</span>
                    <input type="number" step="0.1" min="0.5" max="1500" value={phCalMeters} onChange={(e) => setPhCalMeters(e.target.value)} aria-label="Chiều dài chuẩn trên ảnh" />
                    <div className="import-unit-pills" role="group" aria-label="Đơn vị hiệu chuẩn ảnh">
                      {(['m', 'ft', 'in'] as CalUnit[]).map((u) => (
                        <button key={u} type="button" className={phCalUnit === u ? 'active' : ''} onClick={() => setPhCalUnit(u)}>{u}</button>
                      ))}
                    </div>
                  </div>
                  <div className="import-cal-canvas" onClick={(e) => handleClickCalPoint(e, setPhCalPts)}>
                    <img src={photoPreviews[activePhotoIdx]} alt={`Ảnh chọn ${activePhotoIdx + 1}`} />
                    <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="import-cal-overlay">
                      {phCalPts.map(([px, py], i) => <circle key={i} cx={px * 100} cy={py * 100} r="1.8" fill="#c94b2d" />)}
                      {phCalPts.length === 2 && (
                        <line x1={phCalPts[0][0] * 100} y1={phCalPts[0][1] * 100} x2={phCalPts[1][0] * 100} y2={phCalPts[1][1] * 100} stroke="#c94b2d" strokeWidth="1.2" />
                      )}
                    </svg>
                  </div>
                </div>
              )}

              <button type="button" className="primary" disabled={!photoFiles.length || importing} onClick={runPhotosImport}>
                {importing ? 'Đang tái tạo mô hình…' : 'Tái tạo mô hình từ ảnh'}
              </button>
              {importError && <p className="import-error" role="alert">{importError}</p>}
            </div>

            <div className="custom-layout-preview">
              <div className="custom-preview-head">
                <strong>
                  {importedResult
                    ? `${importedResult.layout.widthM} × ${importedResult.layout.heightM} m · ${importedResult.layout.obstacles.length} vật thể`
                    : 'Xem trước mô hình tái tạo'}
                </strong>
                {importedResult && <span className="import-mode-badge">{importedResult.meta.mode}</span>}
              </div>
              <div className="custom-preview-stage">
                {importedResult ? <LayoutPreviewSvg layout={importedResult.layout} /> : (
                  <div className="custom-draw-placeholder">
                    <Camera size={24} />
                    <strong>Chưa có dữ liệu tái tạo</strong>
                    <p>Chọn ảnh chụp góc cửa hàng (ưu tiên kèm Rộng/Dài hoặc 1 đoạn chuẩn) rồi bấm <b>Tái tạo mô hình</b>.</p>
                  </div>
                )}
              </div>
              {importedResult?.meta.warnings.map((w, i) => <p key={i} className="import-warn">{w}</p>)}
              {importedResult?.layout.rooms && importedResult.layout.rooms.length > 0 && (
                <div className="import-rooms-list">
                  <span className="import-rooms-title">Phòng / Khu vực phát hiện ({importedResult.layout.rooms.length}):</span>
                  <div className="import-rooms-pills">
                    {importedResult.layout.rooms.map((rm) => (
                      <button
                        key={rm.id}
                        type="button"
                        className={`import-room-pill${rm.monitor ? ' active' : ''}`}
                        title="Bấm để bật/tắt giám sát camera cho phòng này"
                        onClick={() => setImportedResult((cur) => {
                          if (!cur) return cur;
                          return {
                            ...cur,
                            layout: {
                              ...cur.layout,
                              rooms: cur.layout.rooms?.map((item) => item.id === rm.id ? { ...item, monitor: !item.monitor } : item),
                            },
                          };
                        })}
                      >
                        {rm.name} · {rm.monitor ? 'Giám sát' : 'Không cam'}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        <div className="confirm-actions">
          <button type="button" onClick={onCancel}>Hủy</button>
          <button
            type="button"
            className="primary"
            disabled={modalTab !== 'shapes' && !importedResult}
            onClick={submitBuilder}
          >
            {modalTab === 'shapes'
              ? (shape === 'draw' ? 'Bắt đầu vẽ tường bao' : 'Tạo mặt bằng')
              : 'Áp dụng vào mặt bằng'}
          </button>
        </div>
      </form>

      {activeTour && (
        <SpotlightOverlay
          targetSelector={activeTour.selector}
          preferredSide={activeTour.side}
          zIndex={60}
          ariaLabel={`Hướng dẫn tạo layout · ${activeTour.tag}`}
          onBackdropClick={() => setTourStep(null)}
        >
          <div className="tour-card-inner">
            <div className="tour-card-header">
              <span className="tour-step-pill">{activeTour.tag}</span>
              <div className="tour-dots">
                {BUILDER_TOUR_STEPS.map((s, idx) => (
                  <button
                    key={s.id}
                    type="button"
                    className={`tour-dot${idx === tourStep ? ' active' : idx < (tourStep ?? 0) ? ' done' : ''}`}
                    onClick={() => setTourStep(idx)}
                  >
                    0{idx + 1}
                  </button>
                ))}
              </div>
              <button type="button" className="tour-close-btn" aria-label="Đóng hướng dẫn tạo layout" onClick={() => setTourStep(null)}>
                <X size={14} />
              </button>
            </div>
            <div className="tour-title-row">
              <span className="tour-title-icon"><TourIcon size={18} /></span>
              <div>
                <h3>{activeTour.title}</h3>
                <p className="tour-desc">{activeTour.body}</p>
              </div>
            </div>
            <p className="tour-live-tip">Vùng sáng đang mở tương tác — bạn có thể bấm chọn trực tiếp ngay lúc xem.</p>
            <div className="tour-footer">
              <span className="tour-sub-label">Hướng dẫn tạo layout</span>
              <div className="tour-nav-actions">
                {tourStep! > 0 && (
                  <button type="button" onClick={() => setTourStep((s) => Math.max(0, (s ?? 0) - 1))}>Quay lại</button>
                )}
                {tourStep! < BUILDER_TOUR_STEPS.length - 1 ? (
                  <button type="button" className="primary" onClick={() => setTourStep((s) => Math.min(BUILDER_TOUR_STEPS.length - 1, (s ?? 0) + 1))}>
                    Tiếp theo
                  </button>
                ) : (
                  <button type="button" className="primary" onClick={() => setTourStep(null)}>Đã hiểu</button>
                )}
              </div>
            </div>
          </div>
        </SpotlightOverlay>
      )}
    </div>
  );
}
