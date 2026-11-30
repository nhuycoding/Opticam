import { useEffect, useRef, useState } from 'react';
import { Canvas, useThree } from '@react-three/fiber';
import { ACESFilmicToneMapping } from 'three';
import { Camera as CameraIcon, Eye, Move, Plus, RotateCcw, Scan, ScanEye, PanelsTopLeft, Sun, UserRound, Grid2X2 } from 'lucide-react';
import { cameraProjection } from '../../core/camera';
import { FURNITURE_CATALOG } from '../../core/fixtures';
import { StudioSelect } from '../StudioSelect';
import { StoreScene, type StoreSceneProps } from './StoreScene';
import { SceneFailure } from './SceneBoundary';
import './three-editor.css';

type Props = Omit<StoreSceneProps, 'reset' | 'cutaway' | 'fullBright' | 'editMode' | 'observationView' | 'imageEffectSupported' | 'showCeilingGrid'> & { onOverview: () => void; onEditPlan: () => void };

const FURNITURE = FURNITURE_CATALOG;

function ContextMonitor({ onLost }: { onLost: () => void }) {
  const canvas = useThree(state => state.gl.domElement);
  useEffect(() => {
    const lost = (event: Event) => { event.preventDefault(); onLost(); };
    canvas.addEventListener('webglcontextlost', lost);
    return () => canvas.removeEventListener('webglcontextlost', lost);
  }, [canvas, onLost]);
  return null;
}

export default function Store3D(props: Props) {
  const [reset, setReset] = useState(0), [cutaway, setCutaway] = useState(true), [fullBright, setFullBright] = useState(false);
  const [contextLost, setContextLost] = useState(false);
  const [editMode, setEditMode] = useState<'orbit' | 'move' | 'ceiling'>('orbit');
  const cameraPlacementAvailable = Boolean(props.onAddCamera);
  useEffect(() => {
    if (!cameraPlacementAvailable) setEditMode(mode => mode === 'ceiling' ? 'orbit' : mode);
  }, [cameraPlacementAvailable]);
  const [showCeilingGrid, setShowCeilingGrid] = useState(false);
  const [observationView, setObservationView] = useState(false);
  const [imageEffectSupported, setImageEffectSupported] = useState(true);
  const [furniture, setFurniture] = useState(0);
  useEffect(() => { if (props.readOnly || props.cameraView || observationView) setEditMode('orbit'); }, [props.readOnly, props.cameraView, observationView]);
  useEffect(() => {
    const cancel = (event: KeyboardEvent) => { if (event.key === 'Escape') setEditMode('orbit'); };
    window.addEventListener('keydown', cancel); return () => window.removeEventListener('keydown', cancel);
  }, []);
  const viewportRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 640, height: 480 });
  useEffect(() => {
    const element = viewportRef.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width > 0 && entry.contentRect.height > 0) setSize({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    observer.observe(element); return () => observer.disconnect();
  }, []);
  const projection = props.cameraView ? cameraProjection(props.cameraView) : null;
  const combinedView = observationView && !props.cameraView && imageEffectSupported;
  const hasAddTools = props.onAddCamera || props.onAddObstacle || props.onAddPerson;
  const canEdit = !props.readOnly && !props.cameraView && !combinedView;
  const activeEditMode = canEdit && (editMode !== 'ceiling' || props.onAddCamera) ? editMode : 'orbit';
  const frameWidth = projection ? Math.min(size.width, size.height * projection.aspect) : size.width;
  const frameHeight = projection ? frameWidth / projection.aspect : size.height;
  return <div className={`three-workspace${props.cameraView ? ' camera-pov' : ''}${combinedView ? ' observation-view' : ''}`}>
    <div className="three-toolbar">
      <div className="three-view-switch" role="group" aria-label="Góc nhìn 3D">
        <button className={!props.cameraView ? 'on' : ''} aria-pressed={!props.cameraView} onClick={props.onOverview}><PanelsTopLeft size={14} /> Tổng thể</button>
        <div className="three-camera-picker">
          <CameraIcon size={14} />
          <StudioSelect
            variant="compact"
            ariaLabel="Xem từ camera"
            value={props.cameraView?.id ?? ''}
            placeholder="Chọn camera để quan sát"
            options={[
              { value: '', label: 'Góc nhìn tổng thể' },
              ...props.layout.cameras.map(camera => ({
                value: camera.id,
                label: camera.id,
                meta: camera.target || `${camera.fov}°`,
              })),
            ]}
            onChange={(value) => value ? props.onCameraView(value) : props.onOverview()}
          />
        </div>
      </div>
      <div className="three-tools">
        <button disabled={Boolean(props.cameraView) || !imageEffectSupported} className={combinedView ? 'on' : ''} aria-pressed={combinedView}
          title="Chỉ hiện các bề mặt 3D được ít nhất một camera quan sát, tính cả vật cản che khuất"
          onClick={() => setObservationView(value => !value)}><ScanEye size={14} /> Vùng quan sát</button>
        <button disabled={Boolean(props.cameraView) || combinedView} className={showCeilingGrid ? 'on' : ''} aria-pressed={showCeilingGrid}
          onClick={() => { setShowCeilingGrid(value => !value); if (showCeilingGrid && editMode === 'ceiling') setEditMode('orbit'); }} title="Hiện lưới vị trí lắp camera trên trần"><Grid2X2 size={14} /> Lưới trần</button>
        <button disabled={Boolean(props.cameraView)} aria-pressed={cutaway} title="Tự ẩn tường phía trước theo góc nhìn" onClick={() => setCutaway(value => !value)}><Eye size={14} /> Tường tự ẩn</button>
        <button disabled={combinedView} className={fullBright ? 'on' : ''} aria-pressed={fullBright} title="Bật ánh sáng đều không đổ bóng để kiểm tra mặt bằng" onClick={() => setFullBright(value => !value)}><Sun size={14} /> Sáng đều</button>
        <button disabled={Boolean(props.cameraView)} title="Đặt lại góc nhìn tổng thể" aria-label="Đặt lại góc nhìn 3D" onClick={() => setReset(value => value + 1)}><RotateCcw size={14} /></button>
      </div>
    </div>
    {props.cameraView || combinedView ? <div className="camera-image-status" role="status">
      {combinedView ? <><span><i aria-hidden="true" /> Phần màu đen nằm ngoài vùng quan sát</span><span>{props.layout.cameras.length ? `${props.layout.cameras.length} camera · Ưu tiên hình ảnh rõ nhất khi trùng vùng nhìn` : 'Chưa có camera trên mặt bằng'}</span></>
        : <span>{imageEffectSupported ? 'Mô phỏng PPM · DORI (IEC 62676-4:2014)' : 'Thiết bị hiện tại dùng hình ảnh sắc nét'}</span>}
    </div> : <div className="three-edit-toolbar">
      <div className="three-interaction-mode" role="group" aria-label="Thao tác trong 3D">
        <button aria-pressed={editMode === 'orbit'} className={editMode === 'orbit' ? 'on' : ''} onClick={() => setEditMode('orbit')}><PanelsTopLeft size={14} /> Xoay góc nhìn</button>
        <button aria-pressed={editMode === 'move'} className={editMode === 'move' ? 'on' : ''} disabled={!canEdit} onClick={() => setEditMode('move')}><Move size={14} /> Di chuyển vật thể</button>
      </div>
      {hasAddTools && <div className="three-add-furniture">
        {props.onAddCamera && <button aria-pressed={activeEditMode === 'ceiling'} className={activeEditMode === 'ceiling' ? 'on' : ''}
          disabled={!canEdit || props.layout.cameras.length >= 20}
          onClick={() => { setEditMode(mode => mode === 'ceiling' ? 'orbit' : 'ceiling'); setShowCeilingGrid(true); }}><CameraIcon size={14} /> Camera trần</button>}
        {props.onAddObstacle && <>
        <StudioSelect
          variant="compact"
          ariaLabel="Nội thất cần thêm trong 3D"
          disabled={!canEdit}
          value={String(furniture)}
          options={FURNITURE.map((item, index) => ({
            value: String(index),
            label: item.label,
          }))}
          onChange={(val) => setFurniture(Number(val))}
        />
        <button disabled={!canEdit} onClick={() => { const item = FURNITURE[furniture]; props.onAddObstacle?.(item.type, item.fixture); setEditMode('move'); }}><Plus size={14} /> Thêm nội thất</button>
        </>}
        {props.onAddPerson && <button disabled={!canEdit} onClick={() => { props.onAddPerson?.(); setEditMode('move'); }}><UserRound size={14} /> Thêm người</button>}
      </div>}
    </div>}
    <div className="three-stage" ref={viewportRef} role="region" style={{ cursor: activeEditMode === 'ceiling' ? 'crosshair' : activeEditMode === 'move' ? 'move' : props.cameraView ? 'default' : 'grab' }} aria-label={props.cameraView ? `Góc nhìn 3D từ ${props.cameraView.id}` : 'Mô hình 3D cửa hàng'}>
      <div className="three-render-frame" style={{ width: frameWidth, height: frameHeight }}>
        {contextLost ? <SceneFailure onEditPlan={props.onEditPlan} /> :
          <Canvas frameloop="demand" dpr={[1, 2]} shadows={props.layout.obstacles.length <= 100 && !fullBright ? 'soft' : false}
            onCreated={({ gl }) => setImageEffectSupported(gl.extensions.has('EXT_color_buffer_float'))}
            camera={{ position: [15, 15, 18], fov: 43, near: 0.03, far: 500 }}
            gl={{ antialias: true, powerPreference: 'high-performance', toneMapping: ACESFilmicToneMapping, toneMappingExposure: 0.92 }}
            fallback={<span>Mô hình không gian cửa hàng 3D</span>}>
            <ContextMonitor onLost={() => setContextLost(true)} />
            <StoreScene {...props} showCeilingGrid={showCeilingGrid} reset={reset} cutaway={cutaway} fullBright={fullBright} editMode={activeEditMode} observationView={combinedView} imageEffectSupported={imageEffectSupported} />
          </Canvas>
        }
      </div>
      {!props.cameraView && <div className="three-orientation" aria-hidden="true"><Scan size={13} /><span>{combinedView ? 'Mô phỏng PPM · DORI (IEC 62676-4:2014)' : '1 m = 1 đơn vị'}</span></div>}
    </div>
    {props.cameraView ? <div className="three-view-status" aria-live="polite"><span><strong>{props.cameraView.id}</strong> · Mô phỏng góc nhìn</span><span>Cao {props.cameraView.height} m · Chúc {projection!.tilt}° · FOV {props.cameraView.fov}° × {projection!.vfov.toFixed(1)}°</span></div>
      : <div className="three-view-status"><span>{activeEditMode === 'ceiling' ? 'Nhấp vào lưới trần để lắp camera · Esc để kết thúc' : activeEditMode === 'move' ? 'Kéo nội thất, người hoặc camera trần để di chuyển · Esc để hủy kéo' : 'Xoay bằng chuột trái · Di chuyển bằng chuột phải · Cuộn để thu phóng'}</span><span>{combinedView ? 'Chỉ hiện bề mặt camera nhìn thấy' : !imageEffectSupported ? 'Thiết bị chưa hỗ trợ hiệu ứng vùng quan sát' : 'Nhấp đúp camera để quan sát'}</span></div>}
  </div>;
}
