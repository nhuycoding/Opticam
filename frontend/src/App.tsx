import { floorArea, validateFloorPolygon } from './core/footprint';
import { lazy, startTransition, Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import type Konva from 'konva';
import { ArrowLeft, Box, BrickWall, ChevronDown, ChevronRight, Camera as CameraIcon, MousePointer2, Columns3, Monitor, DoorOpen, UserRound, Ruler, Undo2, Redo2, RotateCw, Trash2, Download, ScanLine, Grid2X2, Crosshair, Layers, ShieldCheck, Eraser, Map, HelpCircle, Plus, FileJson, ImageDown, FolderOpen, Wand2, Gauge, SlidersHorizontal, FilePlus2, Target } from 'lucide-react';
import { TutorialModal, type TutorialStep } from './components/TutorialModal';
import { CustomLayoutModal, type CustomBuilderDraft } from './components/CustomLayoutModal';
import { StudioSelect } from './components/StudioSelect';
import { applyTiersToObstacle, defaultTiersForObstacle, rescaleTiersToElevation } from './core/craved';
import { FIXTURE_GROUP_LABELS, FIXTURE_SPECS, FURNITURE_CATALOG, isMerchandisable, type FixtureGroup } from './core/fixtures';

const TUTORIAL_STORAGE_KEY = 'opticam.tutorial.dismissed';
const DRAFT_STORAGE_KEY = 'opticam.draft.v1';

function canUseDraftStorage(): boolean {
  return typeof window !== 'undefined'
    && !(typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent ?? ''))
    && typeof window.localStorage?.getItem === 'function';
}

function shouldAutoOpenTutorial(): boolean {
  return typeof window !== 'undefined'
    && typeof window.localStorage?.getItem === 'function'
    && window.localStorage.getItem(TUTORIAL_STORAGE_KEY) !== '1';
}
import '@fontsource/be-vietnam-pro/vietnamese-400.css';
import '@fontsource/be-vietnam-pro/vietnamese-500.css';
import '@fontsource/be-vietnam-pro/vietnamese-600.css';
import '@fontsource/be-vietnam-pro/latin-400.css';
import '@fontsource/be-vietnam-pro/latin-500.css';
import '@fontsource/be-vietnam-pro/latin-600.css';
import '@fontsource/lora/latin-400.css';
import '@fontsource/lora/vietnamese-400.css';
import { OptiCamCanvas, type ActiveFloorMeta, type ExtraFloorView, type OptAnimOverlay } from './components/canvas/OptiCamCanvas';
import { FooterSignalWave, OpticalApertureMark, OpticalPipelineCard, PrioritySpectrumGraphic } from './components/motion/OpticalGraphics';
import { useSlidingIndicator } from './components/motion/useSlidingIndicator';
import { DORI_COLOR, PAD, priorityBand, type PriorityBand, type Segment, type Selection, type Tool, type ViewMode } from './components/canvas/shared';
import { Inspector } from './components/Inspector';
import { BomModal } from './components/BomModal';
import { PresetPickerModal } from './components/PresetPickerModal';
import { SmoothLoadingOverlay, SmoothProgressView, publishLoadingSlot } from './components/SmoothLoadingOverlay';
import { OptVisualizerHud, type OptHudState } from './components/OptVisualizerHud';
import { Scorecard, type RiskMetrics } from './components/Scorecard';
import { PRESETS, withManualCams } from './data/presets';
import { buildZones, evaluate, RISK_DEFAULTS, SHELF_RISK_PROFILES } from './core/optics';
import { aggregateFloorRiskMetrics, aggregateFloorScores, allocateCameraBudget, computeFloorOffsets, createNextFloorLayout, type FloorState } from './core/floors';
import { makeCamera, manualFourCorners, placeBatchSize, type OptTraceStep } from './core/optimizer';
import { solveLocally } from './core/localSolver';
import { evaluateInWorker } from './core/asyncEval';
import { requestOptimize } from './core/api';
import { addObstacle, buildCustomLayout, makePlacementDraft, moveObstacle, removeObstacle, resizeObstacle, resizeRoom, rotateLayout90, rotateObstacle, type PlacementDraft } from './core/editor';
import { exportBundle, download, parseBundle } from './core/io';
import { exportBlackWhiteFloorplanPng, sanitizeExportFilename } from './core/floorplanExport';
import { snapAngle, wallAnchors, type Pt } from './core/geometry';
import { canPlacePerson, findCashierSpot, MAX_PEOPLE } from './core/person';
import { SceneInspector } from './components/three/SceneInspector';
import { SceneBoundary } from './components/three/SceneBoundary';
import { CameraSchedule } from './components/CameraSchedule';
import { cameraNumber, cameraMount, ceilingHeightFor, normalizeCameraPlacement } from './core/camera';
import { canPlaceCeilingCamera, ceilingInsertionPoint, placeEditedCamera } from './core/cameraEditing';
import { PlanningSettings } from './components/PlanningSettings';
import { CAMERA_OPTIMIZATION_FORM, CameraCountOptimizer } from './components/CameraCountOptimizer';
import { BatchCameraSettings, type DefaultCameraSpec } from './components/BatchCameraSettings';
import type { Camera, Cell, Fixture, Layout, Obstacle, ObsType, Person, RiskStroke, RoomZone, Score, ShelfRiskCategory, Weight } from './types';

const Store3D = lazy(() => import('./components/three/Store3D'));

let cachedWebGLSupport: boolean | null = null;
function canPrewarmWebGL(): boolean {
  if (cachedWebGLSupport !== null) return cachedWebGLSupport;
  if (typeof window === 'undefined' || typeof document === 'undefined') return (cachedWebGLSupport = false);
  if (typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent ?? '')) return (cachedWebGLSupport = false);
  try {
    const canvas = document.createElement('canvas');
    cachedWebGLSupport = Boolean(canvas.getContext('webgl2') || canvas.getContext('webgl'));
  } catch {
    cachedWebGLSupport = false;
  }
  return cachedWebGLSupport;
}
const STEPS = [
  { id: 'plan', title: 'Mặt bằng', icon: Map },
  { id: 'results', title: 'Kết quả', icon: ScanLine },
] as const;
const DORI_STEPS = ['Phân tích lưới', 'Tính PPM & tầm tay', 'Phủ bản đồ DORI'] as const;
const SWITCH_STEPS = ['Nạp mặt bằng', 'Dựng 2.5D', 'Tính vùng phủ'] as const;
const PNG_STEPS = ['Chuẩn bị bản vẽ', 'Kết xuất PNG', 'Hoàn tất'] as const;
const JSON_STEPS = ['Đọc tệp JSON', 'Khởi tạo mặt bằng'] as const;
const WARMUP_3D_STEPS = ['Nạp mô hình 3D', 'Vật liệu bề mặt', 'Dựng nội thất', 'Sản phẩm & ánh sáng'] as const;
const FLOOR_SWITCH_3D_STEPS = ['Chuyển mặt bằng tầng', 'Dựng nội thất 3D', 'Hoàn thiện góc nhìn'] as const;
type Step = typeof STEPS[number]['id'];
type PlanGroup = 'room' | 'furniture' | 'priority' | 'camera';

function PlanSection({ id, title, icon: Icon, expanded, disableAnimation = false, onToggle, children }: {
  id: PlanGroup; title: string; icon: typeof Map; expanded: boolean; disableAnimation?: boolean; onToggle: () => void; children: ReactNode;
}) {
  const prevExpanded = useRef(expanded);
  const collapseRef = useRef<HTMLDivElement>(null);
  const [collapsing, setCollapsing] = useState(false);

  useEffect(() => {
    if (import.meta.env.MODE === 'test' || disableAnimation) {
      prevExpanded.current = expanded;
      setCollapsing(false);
      const el = collapseRef.current;
      if (el) {
        el.style.height = '';
        el.style.opacity = '';
        el.style.transform = '';
        el.style.overflow = '';
        el.style.transition = '';
      }
      return;
    }
    const wasExpanded = prevExpanded.current;
    prevExpanded.current = expanded;
    const el = collapseRef.current;
    if (!el || wasExpanded === expanded) return;

    let timer = 0;
    if (expanded) {
      setCollapsing(false);
      el.style.overflow = 'hidden';
      el.style.height = '0px';
      el.style.opacity = '0';
      el.style.transform = 'translateY(-4px)';
      void el.offsetHeight;
      el.style.transition = 'height 200ms var(--m-ease-enter), opacity 170ms var(--m-ease), transform 200ms var(--m-ease-enter)';
      el.style.height = `${el.scrollHeight}px`;
      el.style.opacity = '1';
      el.style.transform = 'translateY(0)';
      timer = window.setTimeout(() => {
        el.style.height = '';
        el.style.opacity = '';
        el.style.transform = '';
        el.style.overflow = '';
        el.style.transition = '';
      }, 205);
    } else {
      setCollapsing(true);
      el.style.overflow = 'hidden';
      el.style.height = `${el.scrollHeight}px`;
      el.style.opacity = '1';
      el.style.transform = 'translateY(0)';
      void el.offsetHeight;
      el.style.transition = 'height 180ms var(--m-ease), opacity 150ms var(--m-ease), transform 180ms var(--m-ease)';
      el.style.height = '0px';
      el.style.opacity = '0';
      el.style.transform = 'translateY(-4px)';
      timer = window.setTimeout(() => {
        el.style.height = '';
        el.style.opacity = '';
        el.style.transform = '';
        el.style.overflow = '';
        el.style.transition = '';
        setCollapsing(false);
      }, 185);
    }
    return () => {
      window.clearTimeout(timer);
    };
  }, [expanded, disableAnimation]);

  const showBody = expanded || collapsing;
  return <section className="sidebar-group">
    <h3 className="sidebar-group-heading">
      <button type="button" id={`group-${id}`} className="sidebar-group-toggle" aria-expanded={expanded} aria-controls={`section-${id}`} onClick={onToggle}>
        <span className="sidebar-group-icon"><Icon size={17} aria-hidden="true" /></span>
        <span>{title}</span>
        <ChevronRight className="sidebar-chevron" size={16} aria-hidden="true" />
      </button>
    </h3>
    <div ref={collapseRef} className="sidebar-group-collapse" hidden={!showBody}>
      <div id={`section-${id}`} className="sidebar-group-content" aria-labelledby={`group-${id}`}>{children}</div>
    </div>
  </section>;
}

type EditorSnapshot = { layout: Layout; people: Person[] };

export default function App() {
  const withDualHeight = (l: Layout): Layout => ({
    ...l,
    optimization: { algorithm: l.optimization?.algorithm ?? 'kpi_hybrid', mounts: l.optimization?.mounts ?? 'mixed', ...l.optimization, dualHeight: true },
  });
  const [layout, setLayout] = useState<Layout>(() => withDualHeight(withManualCams(PRESETS[0])));
  const [view, setView] = useState<ViewMode>('off');
  const [dimension, setDimension] = useState<'plan' | '3d'>('plan');
  const [cameraViewId, setCameraViewId] = useState<string | null>(null);
  const [step, setStep] = useState<Step>('plan');
  const [group, setGroup] = useState<PlanGroup | null>(null);
  const isPlanning = step === 'plan';
  const [comparison, setComparison] = useState<{ before: Layout; after: Layout; score: Score; beforeCombined?: Score; beforeFloors?: FloorState[]; afterFloors?: FloorState[] } | null>(null);
  const [showBefore, setShowBefore] = useState(false);
  const [brush, setBrush] = useState<Weight | null>(null);
  const [riskFilter, setRiskFilter] = useState<PriorityBand | null>(null);
  const [focusCell, setFocusCell] = useState<{ r: number; c: number } | null>(null);
  const [sel, setSel] = useState<Selection>(null);
  const [people, setPeople] = useState<Person[]>(() => structuredClone(PRESETS[0].people ?? []));
  const [floors, setFloors] = useState<FloorState[]>(() => [{ id: 'floor-1', name: 'Tầng 1', layout, people }]);
  const [activeFloorIndex, setActiveFloorIndex] = useState(0);
  const [focusAllFloors, setFocusAllFloors] = useState(false);
  const [resultsTab, setResultsTab] = useState<'all' | number>('all');
  const [doriRevealCount, setDoriRevealCount] = useState<number | null>(null);
  const [doriRunSeq, setDoriRunSeq] = useState(0);
  const [floorBudgetOverrides, setFloorBudgetOverrides] = useState<Record<number, number>>({});
  const floorsRef = useRef(floors);
  floorsRef.current = floors;
  const activeFloorIndexRef = useRef(activeFloorIndex);
  activeFloorIndexRef.current = activeFloorIndex;
  const floorSeqRef = useRef(1);
  const floorEvalCacheRef = useRef(new WeakMap<Layout, { zones: ReturnType<typeof buildZones>; cells: ReturnType<typeof evaluate>['cells']; score: Score; manual: Score; riskWeight: number }>());
  useEffect(() => {
    setFloors((prev) => {
      const cur = prev[activeFloorIndex];
      if (!cur || (cur.layout === layout && cur.people === people)) return prev;
      return prev.map((f, idx) => (idx === activeFloorIndex ? { ...f, layout, people } : f));
    });
  }, [activeFloorIndex, layout, people]);
  const [grid, setGrid] = useState(true), [anchors, setAnchors] = useState(false), [bom, setBom] = useState(false);
  const [defaultCamSpec, setDefaultCamSpec] = useState<DefaultCameraSpec>({ res: 2560, fov: 85, range: 12, model: 'OptiCam IP 4MP 1440p' });
  const [catalogGroup, setCatalogGroup] = useState<'all' | FixtureGroup>('all');
  const [showCustomBuilder, setShowCustomBuilder] = useState(false);
  const [showPresetPicker, setShowPresetPicker] = useState(false);
  const [builderDraft, setBuilderDraft] = useState<CustomBuilderDraft | null>(null);
  const [builderTourOnOpen, setBuilderTourOnOpen] = useState(false);
  const [exportState, setExportState] = useState<'idle' | 'png' | 'done-png' | 'bw' | 'done-bw' | 'done-json'>('idle');
  const [recoverableDraft, setRecoverableDraft] = useState<Layout | null>(() => {
    if (!canUseDraftStorage()) return null;
    try {
      const raw = window.localStorage.getItem(DRAFT_STORAGE_KEY);
      if (!raw) return null;
      const parsed = parseBundle(raw);
      const base = withManualCams(PRESETS[0]);
      if (parsed.name === base.name && parsed.cameras.length === base.cameras.length && parsed.obstacles.length === base.obstacles.length && JSON.stringify(parsed.obstacles) === JSON.stringify(base.obstacles) && JSON.stringify(parsed.cameras) === JSON.stringify(base.cameras)) {
        return null;
      }
      return parsed;
    } catch {
      return null;
    }
  });
  const [underlayUrl, setUnderlayUrl] = useState<string | null>(null);
  const [showUnderlay, setShowUnderlay] = useState(true);
  const [showTutorial, setShowTutorial] = useState<boolean>(shouldAutoOpenTutorial);
  const handleTutorialFocus = useCallback((tourStep: TutorialStep) => {
    setStep('plan');
    setDimension('plan');
    if (tourStep.groupNeeded) setGroup(tourStep.groupNeeded);
  }, []);
  const closeTutorial = useCallback((dontShowAgain: boolean) => {
    if (dontShowAgain) {
      try {
        window.localStorage?.setItem(TUTORIAL_STORAGE_KEY, '1');
      } catch {
        // Ignore storage errors in private or sandboxed environments.
      }
    }
    setShowTutorial(false);
  }, []);
  const [pendingLayout, setPendingLayout] = useState<{ layout: Layout; goPlan: boolean; underlayDataUrl?: string | null } | null>(null);
  const [placing, setPlacing] = useState<PlacementDraft | null>(null);
  const [pendingConfirm, setPendingConfirm] = useState<{
    title: string;
    body: string;
    confirmLabel: string;
    danger?: boolean;
    onConfirm: () => void;
  } | null>(null);
  const [solveMs, setSolveMs] = useState(0), [renderMs, setRenderMs] = useState(0), [unweighted, setUnweighted] = useState<Score | null>(null);
  const [msg, setMsg] = useState('');
  const [cameraBudget, setCameraBudget] = useState(3);
  const [messageTone, setMessageTone] = useState<'success' | 'error'>('success');
  const optimizationController = useRef<AbortController | null>(null);
  const pendingOptRevealRef = useRef<Layout | null>(null);
  const optSkipRef = useRef(false);
  const layoutRef = useRef(layout);
  layoutRef.current = layout;
  const [optimizing, setOptimizing] = useState(false);
  const [optHud, setOptHud] = useState<OptHudState | null>(null);
  const [optAnim, setOptAnim] = useState<OptAnimOverlay | null>(null);
  const [undoReady, setUndoReady] = useState(false), [redoReady, setRedoReady] = useState(false);
  const [tool, setTool] = useState<Tool>('select'), [measure, setMeasure] = useState<Segment>(null);
  const [activeRoomId, setActiveRoomId] = useState<string | null>(null);
  const [hoveredRoomId, setHoveredRoomId] = useState<string | null>(null);
  const stageRef = useRef<Konva.Stage>(null), drawMsRef = useRef(0);
  const messageTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const snapshot = useMemo(() => ({ layout, people }), [layout, people]);
  const history = useRef({
    past: [] as EditorSnapshot[],
    future: [] as EditorSnapshot[],
    last: null as EditorSnapshot | null,
    pendingBefore: null as EditorSnapshot | null,
    timer: null as ReturnType<typeof setTimeout> | null,
    ignoreNext: false
  });

  useEffect(() => {
    const h = history.current;
    if (!h.last) {
      h.last = snapshot;
      return;
    }
    if (h.ignoreNext) {
      h.ignoreNext = false;
      h.last = snapshot;
      return;
    }
    if (h.last === snapshot) return;
    if (h.timer === null) h.pendingBefore = h.last;
    setUndoReady(true);
    setRedoReady(false);
    h.future = [];
    h.last = snapshot;
    if (h.timer !== null) clearTimeout(h.timer);
    h.timer = setTimeout(() => {
      if (h.pendingBefore) h.past.push(h.pendingBefore);
      if (h.past.length > 50) h.past.shift();
      h.future = [];
      h.pendingBefore = null;
      h.timer = null;
      setUndoReady(h.past.length > 0);
      setRedoReady(false);
    }, 500);
  }, [snapshot]);
  useEffect(() => () => {
    optimizationController.current?.abort();
    if (history.current.timer !== null) clearTimeout(history.current.timer);
    if (messageTimer.current !== null) clearTimeout(messageTimer.current);
  }, []);

  const isHeavyEval = import.meta.env.MODE !== 'test' && typeof Worker !== 'undefined' && (
    (layout.widthM / layout.gridM) * (layout.heightM / layout.gridM) > 2000 ||
    layout.obstacles.length > 40 ||
    layout.cameras.length > 25
  );
  const [workerEval, setWorkerEval] = useState<{ key: Layout; zones: ReturnType<typeof buildZones>; cells: ReturnType<typeof evaluate>['cells']; score: Score; manual: Score } | null>(null);
  const syncEval = useMemo(() => {
    const cached = floorEvalCacheRef.current.get(layout);
    if (cached) {
      return { zones: cached.zones, cells: cached.cells, score: cached.score, manual: cached.manual };
    }
    if (isHeavyEval) return null;
    const z = buildZones(layout);
    const ev = evaluate(layout, z);
    const m = evaluate({ ...layout, cameras: manualFourCorners(layout) }, z).score;
    const riskWeight = z.reduce((sum, cell) => sum + (cell.solid ? 0 : cell.w), 0);
    floorEvalCacheRef.current.set(layout, { zones: z, cells: ev.cells, score: ev.score, manual: m, riskWeight });
    return { zones: z, cells: ev.cells, score: ev.score, manual: m };
  }, [isHeavyEval, layout]);

  useEffect(() => {
    if (!isHeavyEval || floorEvalCacheRef.current.has(layout)) {
      publishLoadingSlot('eval', null);
      return;
    }
    let cancelled = false;
    const slowTimer = window.setTimeout(() => {
      if (!cancelled) publishLoadingSlot('eval', { steps: DORI_STEPS, activeStep: 0, label: 'Đang phân tích lưới & vùng phủ…', pct: 24 });
    }, 60);
    evaluateInWorker(layout, (p) => {
      if (!cancelled) publishLoadingSlot('eval', { steps: DORI_STEPS, activeStep: p.stage, label: p.label, pct: p.pct });
    })
      .then((res) => {
        if (cancelled) return;
        window.clearTimeout(slowTimer);
        publishLoadingSlot('eval', null);
        const riskWeight = res.zones.reduce((sum, cell) => sum + (cell.solid ? 0 : cell.w), 0);
        floorEvalCacheRef.current.set(layout, { zones: res.zones, cells: res.cells, score: res.score, manual: res.manual, riskWeight });
        setWorkerEval({ key: layout, zones: res.zones, cells: res.cells, score: res.score, manual: res.manual });
        if (pendingOptRevealRef.current === layout) {
          publishLoadingSlot('opt', { steps: DORI_STEPS, activeStep: 2, label: 'Đang phủ bản đồ DORI lên mặt bằng…', pct: 85 });
          const raf = typeof window.requestAnimationFrame === 'function' ? window.requestAnimationFrame : (fn: FrameRequestCallback) => window.setTimeout(fn, 16);
          raf(() => raf(() => {
            if (pendingOptRevealRef.current === layout) {
              pendingOptRevealRef.current = null;
              publishLoadingSlot('opt', null);
            }
          }));
        }
      })
      .catch(() => {
        if (cancelled) return;
        window.clearTimeout(slowTimer);
        publishLoadingSlot('eval', null);
        if (pendingOptRevealRef.current === layout) {
          pendingOptRevealRef.current = null;
          publishLoadingSlot('opt', null);
        }
      });
    return () => {
      cancelled = true;
      window.clearTimeout(slowTimer);
      publishLoadingSlot('eval', null);
    };
  }, [isHeavyEval, layout]);

  const emptyScore: Score = { red: 0, yellow: 0, redMinPpm: 0, weighted: 0, cams: 0, ms: 0 };
  const activeEval = syncEval ?? (workerEval ? { zones: workerEval.zones, cells: workerEval.cells, score: workerEval.score, manual: workerEval.manual } : { zones: [], cells: [], score: emptyScore, manual: emptyScore });
  const zones = activeEval.zones;
  const cells = activeEval.cells;
  const score = activeEval.score;
  const manual = activeEval.manual;
  const riskMetrics = useMemo<RiskMetrics>(() => {
    const openCells = cells.filter((cell) => !cell.solid);
    const totals = { low: 0, medium: 0, high: 0 };
    const high = openCells.filter((cell) => priorityBand(cell.w) === 'high');
    const uncovered = high.filter((cell) => cell.ppm <= 0);
    for (const cell of openCells) totals[priorityBand(cell.w)]++;
    const percent = (count: number) => openCells.length ? Math.round((count / openCells.length) * 100) : 0;
    return {
      lowPercent: percent(totals.low), mediumPercent: percent(totals.medium), highPercent: percent(totals.high),
      highCoverage: high.length ? Math.round(((high.length - uncovered.length) / high.length) * 100) : null,
      highTotal: high.length, uncoveredHigh: uncovered.length,
      firstUncovered: uncovered.length ? { r: uncovered[0].r, c: uncovered[0].c } : null
    };
  }, [cells]);

  const getCachedFloorEval = useCallback((floorLayout: Layout) => {
    const cached = floorEvalCacheRef.current.get(floorLayout);
    if (cached) return cached;
    const z = buildZones(floorLayout);
    const ev = evaluate(floorLayout, z);
    const m = evaluate({ ...floorLayout, cameras: manualFourCorners(floorLayout) }, z).score;
    const riskWeight = z.reduce((sum, cell) => sum + (cell.solid ? 0 : cell.w), 0);
    const entry = { zones: z, cells: ev.cells, score: ev.score, manual: m, riskWeight };
    floorEvalCacheRef.current.set(floorLayout, entry);
    return entry;
  }, []);

  const prevViewForDoriRef = useRef<ViewMode>(view);
  const prevDoriRunSeqRef = useRef(0);
  useEffect(() => {
    const enteredDori = view === 'dori' && prevViewForDoriRef.current !== 'dori';
    const optRequestedDori = view === 'dori' && doriRunSeq !== prevDoriRunSeqRef.current;
    prevViewForDoriRef.current = view;
    prevDoriRunSeqRef.current = doriRunSeq;

    if (view !== 'dori' || floors.length <= 1 || import.meta.env.MODE === 'test') {
      setDoriRevealCount(null);
      publishLoadingSlot('dori-floors', null);
      return;
    }
    if (!enteredDori && !optRequestedDori) return;

    let cancelled = false;
    const timers: number[] = [];
    const snapshot = floorsRef.current;
    const steps = snapshot.map((f) => `Phủ DORI · ${f.name}`);
    setDoriRevealCount(0);

    const delay = (ms: number) =>
      new Promise<void>((resolve) => {
        const id = window.setTimeout(resolve, ms);
        timers.push(id);
      });

    const run = async () => {
      for (let i = 0; i < snapshot.length; i++) {
        if (cancelled) return;
        const f = snapshot[i];
        publishLoadingSlot('dori-floors', {
          steps,
          activeStep: i,
          label: `Đang chạy DORI ${f.name} (${i + 1}/${snapshot.length})…`,
          pct: Math.max(12, Math.round(((i + 0.45) / snapshot.length) * 85)),
        });
        if (i !== activeFloorIndexRef.current) {
          getCachedFloorEval(f.layout);
        }
        await new Promise<void>((resolve) => window.requestAnimationFrame(() => resolve()));
        await delay(280);
        if (cancelled) return;
        setDoriRevealCount(i + 1);
      }
      await delay(140);
      if (cancelled) return;
      setDoriRevealCount(null);
      publishLoadingSlot('dori-floors', null);
    };

    void run();
    return () => {
      cancelled = true;
      timers.forEach((id) => window.clearTimeout(id));
      publishLoadingSlot('dori-floors', null);
    };
  }, [view, doriRunSeq, floors.length, getCachedFloorEval]);

  const floorOffsets = useMemo(() => computeFloorOffsets(floors), [floors]);
  const activeOffset = floorOffsets[activeFloorIndex] ?? { floorIndex: 0, xM: 0, yM: 0, widthM: layout.widthM, heightM: layout.heightM };
  const activeRiskWeight = useMemo(() => zones.reduce((sum, z) => sum + (z.solid ? 0 : z.w), 0), [zones]);

  const allFloorSummaries = useMemo(() => (
    floors.map((f, idx) => {
      if (idx === activeFloorIndex) {
        return { floorIndex: idx, id: f.id, name: f.name, cells, score, manual, risk: riskMetrics };
      }
      const ev = getCachedFloorEval(f.layout);
      return {
        floorIndex: idx,
        id: f.id,
        name: f.name,
        cells: ev.cells,
        score: ev.score,
        manual: ev.manual,
        risk: aggregateFloorRiskMetrics([ev.cells]),
      };
    })
  ), [floors, activeFloorIndex, cells, score, manual, riskMetrics, getCachedFloorEval]);

  const combinedFloorScore = useMemo(
    () => (floors.length > 1 ? aggregateFloorScores(allFloorSummaries.map((f) => f.score)) : score),
    [floors.length, allFloorSummaries, score]
  );
  const combinedManualScore = useMemo(
    () => (floors.length > 1 ? aggregateFloorScores(allFloorSummaries.map((f) => f.manual)) : manual),
    [floors.length, allFloorSummaries, manual]
  );
  const combinedFloorRisk = useMemo(
    () => (floors.length > 1
      ? aggregateFloorRiskMetrics(allFloorSummaries.map((f) => f.cells))
      : { ...riskMetrics, firstUncoveredFloorIndex: riskMetrics.firstUncovered ? activeFloorIndex : null }),
    [floors.length, allFloorSummaries, riskMetrics, activeFloorIndex]
  );

  const extraFloorViews = useMemo<ExtraFloorView[] | undefined>(() => {
    if (floors.length <= 1) return undefined;
    if (dimension !== 'plan' && import.meta.env.MODE !== 'test') return undefined;
    return floors
      .map((f, idx): ExtraFloorView | null => {
        if (idx === activeFloorIndex) return null;
        const off = floorOffsets[idx];
        if (!off) return null;
        const ev = getCachedFloorEval(f.layout);
        return {
          id: f.id,
          name: f.name,
          floorIndex: idx,
          layout: f.layout,
          cells: ev.cells,
          people: f.people,
          offsetXM: off.xM,
          offsetYM: off.yM,
          doriHidden: doriRevealCount !== null && idx >= doriRevealCount,
        };
      })
      .filter((item): item is ExtraFloorView => item !== null);
  }, [floors, activeFloorIndex, floorOffsets, getCachedFloorEval, doriRevealCount, dimension]);

  const activeFloorMeta = useMemo<ActiveFloorMeta | undefined>(() => (
    floors.length > 1
      ? {
          id: floors[activeFloorIndex]?.id ?? 'floor-1',
          name: floors[activeFloorIndex]?.name ?? 'Tầng 1',
          floorIndex: activeFloorIndex,
          offsetXM: activeOffset.xM,
          offsetYM: activeOffset.yM,
          totalFloors: floors.length,
        }
      : undefined
  ), [floors, activeFloorIndex, activeOffset.xM, activeOffset.yM]);

  const floorRiskWeights = useMemo(() => {
    if (floors.length <= 1) return [activeRiskWeight || 1];
    return floors.map((f, idx) => (idx === activeFloorIndex ? activeRiskWeight : getCachedFloorEval(f.layout).riskWeight) || 1);
  }, [floors, activeFloorIndex, activeRiskWeight, getCachedFloorEval]);

  const floorAllocations = useMemo(() => {
    if (floors.length <= 1) return undefined;
    const alloc = allocateCameraBudget(floorRiskWeights, cameraBudget, floorBudgetOverrides);
    const totalW = floorRiskWeights.reduce((a, b) => a + b, 0) || floors.length;
    return floors.map((f, idx) => ({
      id: f.id,
      name: f.name,
      cameras: alloc[idx] ?? 0,
      riskPct: Math.round(((floorRiskWeights[idx] ?? 1) / totalW) * 100),
      overridden: Object.prototype.hasOwnProperty.call(floorBudgetOverrides, idx),
    }));
  }, [floors, floorRiskWeights, cameraBudget, floorBudgetOverrides]);

  const flash = (t: string, tone: 'success' | 'error' = 'success') => {
    setMessageTone(tone);
    if (messageTimer.current !== null) clearTimeout(messageTimer.current);
    setMsg(t);
    messageTimer.current = setTimeout(() => { setMsg(''); messageTimer.current = null; }, 4000);
  };
  const closeBom = useCallback(() => setBom(false), []);
  const patch = (p: Partial<Layout>) => setLayout((l) => ({ ...l, ...p }));
  const resetHistory = (nextLayout: Layout, nextPeople: Person[] = []) => {
    const h = history.current;
    if (h.timer !== null) clearTimeout(h.timer);
    h.past = []; h.future = []; h.pendingBefore = null; h.timer = null;
    h.last = { layout: nextLayout, people: nextPeople }; h.ignoreNext = true;
    setUndoReady(false); setRedoReady(false);
  };
  const applyLayout = (l: Layout, goPlan = false, nextUnderlay?: string | null) => {
    const commit = () => {
      if (nextUnderlay !== undefined) {
        setUnderlayUrl(nextUnderlay);
        setShowUnderlay(Boolean(nextUnderlay));
      }
      const next = withDualHeight(l);
      optimizationController.current?.abort();
      setBrush(null); setTool('select'); setMeasure(null); setRiskFilter(null); setFocusCell(null);
      setCameraViewId(null); setActiveRoomId(null); setHoveredRoomId(null);
      const nextPeople = structuredClone(next.people ?? []);
      let nextFloors: FloorState[];
      if (next.floors && next.floors.length > 1) {
        nextFloors = next.floors.map((fl, i) => {
          const flDual = withDualHeight(fl);
          return {
            id: `floor-${i + 1}`,
            name: `Tầng ${i + 1}`,
            layout: flDual,
            people: structuredClone(flDual.people ?? []),
          };
        });
      } else if ((next.floorCount ?? 1) > 1) {
        const targetCount = Math.min(10, Math.round(next.floorCount!));
        let curBase = next;
        const generated: FloorState[] = [{ id: 'floor-1', name: 'Tầng 1', layout: curBase, people: nextPeople }];
        for (let fNum = 2; fNum <= targetCount; fNum++) {
          const { updatedBase, newFloor } = createNextFloorLayout(curBase, fNum);
          curBase = updatedBase;
          generated[0] = { ...generated[0], layout: curBase };
          generated.push({ id: `floor-${fNum}`, name: `Tầng ${fNum}`, layout: newFloor, people: [] });
        }
        nextFloors = generated;
      } else {
        nextFloors = [{ id: 'floor-1', name: 'Tầng 1', layout: next, people: nextPeople }];
      }
      const firstFloor = nextFloors[0];
      floorSeqRef.current = nextFloors.length;
      resetHistory(firstFloor.layout, firstFloor.people);
      setLayout(firstFloor.layout);
      setPeople(firstFloor.people);
      setSel(null); setUnweighted(null); setSolveMs(0);
      const totalInitialCams = nextFloors.reduce((s, f) => s + f.layout.cameras.length, 0);
      setCameraBudget(totalInitialCams || 3);
      setFloors(nextFloors);
      setActiveFloorIndex(0);
      setFocusAllFloors(false);
      setResultsTab(nextFloors.length > 1 ? 'all' : 0);
      setDoriRevealCount(null);
      setFloorBudgetOverrides({});
      if (goPlan) goStep('plan');
    };
    const isHeavy = (l.widthM / l.gridM) * (l.heightM / l.gridM) > 2000 || l.obstacles.length > 40 || l.cameras.length > 25;
    if (!isHeavy || import.meta.env.MODE === 'test') {
      commit();
      return;
    }
    publishLoadingSlot('switch', { steps: SWITCH_STEPS, activeStep: 0, label: 'Đang nạp mặt bằng lớn…', pct: 25 });
    window.setTimeout(() => {
      try {
        commit();
      } finally {
        publishLoadingSlot('switch', null, true);
      }
    }, 24);
  };
  const loadLayout = (l: Layout, goPlan = false, underlayDataUrl: string | null = null) => {
    setPendingLayout({ layout: l, goPlan, underlayDataUrl });
    return false;
  };

  const floorSwitchTimersRef = useRef<number[]>([]);
  const floorSwitchRafsRef = useRef<number[]>([]);
  const [floorSwitch3D, setFloorSwitch3D] = useState<{ label: string; pct: number; activeStep: number } | null>(null);
  useEffect(() => () => {
    floorSwitchTimersRef.current.forEach((id) => window.clearTimeout(id));
    floorSwitchRafsRef.current.forEach((id) => window.cancelAnimationFrame?.(id));
  }, []);

  const focusFloor = (idx: number) => {
    const list = floorsRef.current;
    if (idx < 0 || idx >= list.length) return;
    setFocusAllFloors(false);
    setResultsTab(idx);
    if (idx === activeFloorIndexRef.current) return;
    const saved = list.map((f, i) => (i === activeFloorIndexRef.current ? { ...f, layout: layoutRef.current, people } : f));
    const target = saved[idx];
    const commitFloorSwitch = () => {
      setFloors(saved);
      setActiveFloorIndex(idx);
      setSel(null);
      setCameraViewId(null);
      setFocusCell(null);
      setBrush(null);
      setPlacing(null);
      setMeasure(null);
      setComparison((cur) =>
        cur?.beforeFloors?.[idx] && cur?.afterFloors?.[idx]
          ? {
              ...cur,
              before: cur.beforeFloors[idx].layout,
              after: cur.afterFloors[idx].layout,
              score: getCachedFloorEval(cur.beforeFloors[idx].layout).score,
            }
          : null
      );
      setShowBefore(false);
      setUnweighted(null);
      resetHistory(target.layout, target.people);
      setLayout(target.layout);
      setPeople(target.people);
    };
    if (dimension === '3d' && threeNavMode === 'orbit' && import.meta.env.MODE !== 'test') {
      floorSwitchTimersRef.current.forEach((id) => window.clearTimeout(id));
      floorSwitchTimersRef.current = [];
      floorSwitchRafsRef.current.forEach((id) => window.cancelAnimationFrame?.(id));
      floorSwitchRafsRef.current = [];
      setFloorSwitch3D({ label: `Đang chuyển sang ${target.name}…`, pct: 25, activeStep: 0 });
      const scheduleCommit = () => {
        const t1 = window.setTimeout(() => {
          commitFloorSwitch();
          setFloorSwitch3D({ label: `Đang dựng không gian 3D · ${target.name}…`, pct: 78, activeStep: 1 });
          const t2 = window.setTimeout(() => {
            setFloorSwitch3D(null);
          }, 180);
          floorSwitchTimersRef.current.push(t2);
        }, 60);
        floorSwitchTimersRef.current.push(t1);
      };
      if (typeof window.requestAnimationFrame === 'function') {
        const r1 = window.requestAnimationFrame(() => {
          const r2 = window.requestAnimationFrame(scheduleCommit);
          floorSwitchRafsRef.current.push(r2);
        });
        floorSwitchRafsRef.current.push(r1);
      } else {
        scheduleCommit();
      }
      return;
    }
    if (dimension === '3d' && threeNavMode !== 'orbit' && import.meta.env.MODE !== 'test') {
      startTransition(() => {
        commitFloorSwitch();
      });
      return;
    }
    commitFloorSwitch();
  };

  const addFloor = () => {
    if (optimizing) return;
    const baseList = floorsRef.current.map((f, i) =>
      i === activeFloorIndexRef.current ? { ...f, layout: layoutRef.current, people } : f
    );
    const nextFloorNum = baseList.length + 1;
    const { updatedBase, newFloor } = createNextFloorLayout(baseList[0].layout, nextFloorNum);
    floorSeqRef.current += 1;
    const newEntry: FloorState = {
      id: `floor-${floorSeqRef.current}`,
      name: `Tầng ${nextFloorNum}`,
      layout: newFloor,
      people: [],
    };
    const nextFloors = baseList.map((f, i) => (i === 0 ? { ...f, layout: updatedBase } : f));
    nextFloors.push(newEntry);
    const newIdx = nextFloors.length - 1;
    setFloors(nextFloors);
    setActiveFloorIndex(newIdx);
    setFocusAllFloors(false);
    setFloorBudgetOverrides({});
    setSel(null);
    setCameraViewId(null);
    setFocusCell(null);
    setBrush(null);
    setPlacing(null);
    setMeasure(null);
    setComparison(null);
    setShowBefore(false);
    setUnweighted(null);
    resetHistory(newFloor, []);
    setLayout(newFloor);
    setPeople([]);
    const totalCams = nextFloors.reduce((s, f) => s + f.layout.cameras.length, 0);
    setCameraBudget((prev) => Math.max(prev, totalCams));
    flash(`Đã thêm Tầng ${nextFloorNum} (có cầu thang liên thông & bố trí tầng trên)`);
  };

  const removeFloor = (idx: number) => {
    if (optimizing) return;
    const curList = floorsRef.current.map((f, i) =>
      i === activeFloorIndexRef.current ? { ...f, layout: layoutRef.current, people } : f
    );
    if (curList.length <= 1 || idx <= 0 || idx >= curList.length) return;
    const filtered = curList
      .filter((_, i) => i !== idx)
      .map((f, i) => ({
        ...f,
        name: `Tầng ${i + 1}`,
        layout: i === 0 ? f.layout : { ...f.layout, name: `${f.layout.name.replace(/\s*·\s*Tầng\s*\d+$/i, '')} · Tầng ${i + 1}` },
      }));
    const nextIdx = activeFloorIndexRef.current === idx
      ? Math.max(0, idx - 1)
      : activeFloorIndexRef.current > idx
        ? activeFloorIndexRef.current - 1
        : activeFloorIndexRef.current;
    const target = filtered[nextIdx];
    setFloors(filtered);
    setActiveFloorIndex(nextIdx);
    setFocusAllFloors(false);
    setFloorBudgetOverrides({});
    setSel(null);
    setCameraViewId(null);
    setComparison(null);
    setShowBefore(false);
    if (activeFloorIndexRef.current === idx) {
      resetHistory(target.layout, target.people);
      setLayout(target.layout);
      setPeople(target.people);
    }
    flash(`Đã xóa tầng · còn ${filtered.length} tầng`);
  };

  const handleFloorBudgetChange = (floorIndex: number, count: number) => {
    const clean = Math.max(1, Math.round(count));
    const nextOverrides = { ...floorBudgetOverrides, [floorIndex]: clean };
    setFloorBudgetOverrides(nextOverrides);
    const overrideSum = Object.values(nextOverrides).reduce((a, b) => a + b, 0);
    if (overrideSum > cameraBudget) setCameraBudget(overrideSum);
  };

  useEffect(() => {
    if (!canUseDraftStorage()) return;
    const timer = setTimeout(() => {
      try {
        window.localStorage.setItem(DRAFT_STORAGE_KEY, exportBundle({ ...layout, people }, score));
      } catch {
        // Ignore quota / private storage errors
      }
    }, 1800);
    return () => clearTimeout(timer);
  }, [layout, people, score]);

  const undo = () => {
    const h = history.current;
    if (h.timer !== null) {
      clearTimeout(h.timer); h.timer = null;
      if (h.pendingBefore) h.past.push(h.pendingBefore);
      if (h.past.length > 50) h.past.shift();
      h.pendingBefore = null;
    }
    const previous = h.past.pop();
    if (!previous) return;
    h.future.push(snapshot); h.last = previous; h.ignoreNext = true;
    setLayout(previous.layout); setPeople(previous.people);
    setUndoReady(h.past.length > 0); setRedoReady(true);
    flash('Đã hoàn tác thao tác trước');
  };
  const redo = () => {
    const h = history.current, next = h.future.pop();
    if (!next) return;
    h.past.push(snapshot); h.last = next; h.ignoreNext = true;
    setLayout(next.layout); setPeople(next.people);
    setUndoReady(true); setRedoReady(h.future.length > 0);
    flash('Đã làm lại thao tác');
  };

  // useCallback([]) để React.memo của CameraNode/ObstacleNode không render lại thừa
  const updateCamera = useCallback((c: Camera) => setLayout(l => {
    const previous = l.cameras.find(camera => camera.id === c.id);
    const moved = !previous || previous.x !== c.x || previous.y !== c.y || cameraMount(previous) !== cameraMount(c);
    const placed = moved ? placeEditedCamera(c, l) : normalizeCameraPlacement(c, l);
    return placed && (cameraMount(placed) !== 'ceiling' || canPlaceCeilingCamera(placed, l)) ? { ...l, cameras: l.cameras.map(x => x.id === c.id ? placed : x) } : l;
  }), []);
  const moveCamera3D = useCallback((id: string, x: number, y: number) => setLayout(l => {
    const camera = l.cameras.find(c => c.id === id);
    const placed = camera && placeEditedCamera({ ...camera, x, y }, l);
    return placed ? { ...l, cameras: l.cameras.map(c => c.id === id ? placed : c) } : l;
  }), []);
  const updateObstacle = useCallback((o: Obstacle) => setLayout((l) => ({ ...l, walkways: undefined, obstacles: l.obstacles.map((x) => (x.id === o.id ? o : x)) })), []);
  const updateRooms = useCallback((rooms: RoomZone[]) => setLayout((l) => ({ ...l, walkways: undefined, rooms: rooms.length ? rooms : undefined })), []);
  const moveObstacle3D = useCallback((id: string, centerX: number, centerY: number) => setLayout(current => moveObstacle(current, id, centerX, centerY)), []);
  const updatePerson = useCallback((person: Person) => {
    const currentLayout = layoutRef.current;
    if (!canPlacePerson(person.x, person.y, currentLayout.widthM, currentLayout.heightM, currentLayout.obstacles, currentLayout.floorPolygon)) return;
    setPeople(current => current.map(item => item.id === person.id ? person : item));
  }, []);
  const paint = useCallback((strokes: RiskStroke[]) => setLayout((l) => ({ ...l, riskStrokes: [...l.riskStrokes, ...strokes.slice(0, Math.max(0, 50000 - l.riskStrokes.length))] })), []);
  const select = useCallback((selection: Selection) => {
    setSel(selection);
    if (selection?.kind === 'cam' || selection?.kind === 'person') {
      setGroup('camera');
      setBrush(null);
    }
    if (selection?.kind === 'obs') setGroup(current => current === 'priority' ? 'priority' : 'furniture');
  }, []);

  const addObs = (t: ObsType, fixture?: Fixture) => {
    if (layout.obstacles.length >= 500) return flash('Mặt bằng đã đạt giới hạn 500 vật cản.', 'error');
    const r = addObstacle(layout, t, fixture);
    if (!r) return flash('Không còn chỗ trống cho khối này');
    setLayout(r); setPlacing(null); setGroup('furniture'); setBrush(null); setSel({ kind: 'obs', id: r.obstacles[r.obstacles.length - 1].id }); setTool('select');
  };
  const startPlacing = (type: ObsType, fixture?: Fixture) => {
    if (layout.obstacles.length >= 500) return flash('Mặt bằng đã đạt giới hạn 500 vật cản.', 'error');
    setDimension('plan'); setBrush(null); setTool('select'); setMeasure(null); setGroup('furniture');
    setPlacing(makePlacementDraft(type, fixture, ceilingHeightFor(layout)));
  };
  const placeObstacleAt = (obstacle: Obstacle) => {
    if (layoutRef.current.obstacles.length >= 500) return flash('Mặt bằng đã đạt giới hạn 500 vật cản.', 'error');
    setLayout((l) => ({ ...l, walkways: undefined, obstacles: [...l.obstacles, obstacle] }));
    setPlacing(null); setGroup('furniture'); setBrush(null); setSel({ kind: 'obs', id: obstacle.id }); setTool('select');
  };
  const buildWallSegment = (obstacle: Obstacle) => {
    if (layoutRef.current.obstacles.length >= 500) return flash('Mặt bằng đã đạt giới hạn 500 vật cản.', 'error');
    setLayout((l) => ({ ...l, walkways: undefined, obstacles: [...l.obstacles, obstacle] }));
    setGroup('furniture');
    setSel({ kind: 'obs', id: obstacle.id });
  };
  const swapRoom90 = () => {
    const rotated = rotateLayout90(layoutRef.current, people);
    setLayout(rotated.layout);
    setPeople(rotated.people);
    setFocusCell(null);
    flash(`Đã xoay mặt bằng & toàn bộ nội thất 90° (${rotated.layout.widthM} × ${rotated.layout.heightM} m).`);
  };
  const startPolygonDraw = (seed: { name: string; widthM: number; heightM: number; ceilingHeight: number; gridM: number }) => {
    const blank = buildCustomLayout({ ...seed, shape: 'rect', starterKit: 'empty' });
    setShowCustomBuilder(false);
    setDimension('plan');
    setPlacing(null);
    setBrush(null);
    setSel(null);
    applyLayout(blank.layout, true, null);
    setTool('polygon');
    flash('Chấm các góc tường bao trên sơ đồ rồi bấm Hoàn tất khung.');
  };
  const completePolygon = (points: Pt[]) => {
    try {
      const l = layoutRef.current;
      const validPoly = validateFloorPolygon(points, l.widthM, l.heightM);
      if (!validPoly) return;
      const xs = validPoly.map(([px]) => px);
      const ys = validPoly.map(([, py]) => py);
      const minX = Math.min(...xs), minY = Math.min(...ys);
      const maxX = Math.max(...xs), maxY = Math.max(...ys);
      const newW = Math.max(3, Math.ceil((maxX - minX) / l.gridM) * l.gridM);
      const newH = Math.max(3, Math.ceil((maxY - minY) / l.gridM) * l.gridM);
      const shiftedPoly = validPoly.map(([px, py]) => [
        Math.round((px - minX) * 100) / 100,
        Math.round((py - minY) * 100) / 100,
      ] as Pt);
      setLayout({
        ...l,
        widthM: Math.round(newW * 100) / 100,
        heightM: Math.round(newH * 100) / 100,
        floorPolygon: shiftedPoly,
        obstacles: [],
        cameras: [],
        risk: {},
        riskStrokes: [],
        walkways: undefined,
      });
      setPeople([]);
      setTool('select');
      flash(`Đã dựng tường bao đa giác (${shiftedPoly.length} cạnh). Hãy dựng vách hoặc thêm nội thất.`);
    } catch (error) {
      flash((error as Error).message, 'error');
    }
  };
  const editObstacle = (id: string, pt: Partial<Pick<Obstacle, 'label' | 'elev' | 'w' | 'h' | 'angle' | 'riskCategory' | 'riskWmax' | 'riskR0' | 'riskR' | 'fixture' | 'tiers'>>) => {
    const l = layoutRef.current;
    const o = l.obstacles.find((x) => x.id === id);
    if (!o) return;
    const { w, h, ...rest } = pt;
    if (pt.fixture !== undefined && pt.fixture !== o.fixture && !pt.tiers) {
      const candidate = { ...o, fixture: pt.fixture };
      if (!isMerchandisable(candidate)) {
        rest.tiers = undefined;
      } else if (!o.tiers?.length) {
        const tiers = defaultTiersForObstacle(candidate);
        Object.assign(rest, applyTiersToObstacle(candidate, tiers));
      }
    }
    if (pt.elev !== undefined) {
      const nextFixture = pt.fixture ?? o.fixture;
      const baseTiers = pt.tiers ?? o.tiers;
      if (baseTiers?.length) {
        rest.tiers = rescaleTiersToElevation(baseTiers, pt.elev);
      } else if (isMerchandisable({ type: o.type, fixture: nextFixture })) {
        rest.tiers = defaultTiersForObstacle({ type: o.type, fixture: nextFixture, elev: pt.elev, riskCategory: pt.riskCategory ?? o.riskCategory });
      }
    }
    if (pt.riskCategory !== undefined) {
      rest.riskCategory = pt.riskCategory;
      if (pt.riskCategory !== 'custom' && pt.riskWmax === undefined) {
        rest.riskWmax = SHELF_RISK_PROFILES[pt.riskCategory].wmax;
      }
    }
    if (pt.riskWmax !== undefined) {
      rest.riskWmax = Math.max(1, Math.min(5, pt.riskWmax));
      if (o.type === 'shelf' && pt.riskCategory === undefined && pt.tiers === undefined) rest.riskCategory = 'custom';
    }
    if (pt.riskR0 !== undefined) {
      rest.riskR0 = Math.max(0, pt.riskR0);
      if ((pt.riskR ?? o.riskR ?? RISK_DEFAULTS[o.type].radius) <= rest.riskR0) rest.riskR = rest.riskR0 + 0.1;
    }
    if (pt.riskR !== undefined) rest.riskR = Math.max((pt.riskR0 ?? o.riskR0 ?? RISK_DEFAULTS[o.type].r0) + 0.1, pt.riskR);
    const l2 = { ...l, obstacles: l.obstacles.map((x) => (x.id === id ? { ...x, ...rest } : x)) };
    if (w !== undefined || h !== undefined) {
      const resized = resizeObstacle(l2, id, w ?? o.w, h ?? o.h);
      if (resized === l2) {
        if (rest.elev !== undefined || rest.label !== undefined || rest.fixture !== undefined) {
          setLayout(l2);
        }
        return;
      }
      setLayout(resized);
      return;
    }
    setLayout(l2);
  };
  const editCamera = (id: string, pt: Partial<Camera>) => {
    const l = layoutRef.current, camera = l.cameras.find(c => c.id === id);
    if (!camera) return;
    let updated = {
      ...camera, ...pt, id: camera.id,
      ...(pt.pan !== undefined ? { pan: snapAngle(pt.pan) } : {}),
      ...(pt.fov !== undefined ? { fov: Math.max(30, Math.min(140, pt.fov)) } : {}),
      ...(pt.res !== undefined ? { res: Math.max(640, Math.min(7680, pt.res)) } : {}),
      ...(pt.range !== undefined ? { range: Math.max(1, Math.min(30, pt.range)) } : {}),
      ...(pt.tilt !== undefined ? { tilt: Math.max(0, Math.min(90, pt.tilt)) } : {}),
      ...(pt.vfov !== undefined ? { vfov: Math.max(10, Math.min(120, pt.vfov)) } : {})
    };
    if (pt.mount && pt.mount !== cameraMount(camera)) {
      updated.tilt = pt.mount === 'ceiling' ? 45 : 20;
      if (pt.mount === 'ceiling' && !canPlaceCeilingCamera(normalizeCameraPlacement(updated, l), l)) {
        const point = ceilingInsertionPoint(l);
        if (!point) return flash('Không có vị trí trần hợp lệ cho camera.', 'error');
        [updated.x, updated.y] = point;
      }
    }
    const moved = cameraMount(updated) !== cameraMount(camera) || updated.x !== camera.x || updated.y !== camera.y;
    const placed = moved ? placeEditedCamera(updated, l) : normalizeCameraPlacement(updated, l);
    if (!placed || (cameraMount(placed) === 'ceiling' && !canPlaceCeilingCamera(placed, l))) return flash('Vị trí camera vướng tường hoặc vật thể cao. Hãy đổi vị trí hoặc bộ gá.', 'error');
    updateCamera(placed);
  };
  const setCeilingHeight = (ceilingHeight: number) => {
    const current = layoutRef.current;
    if (current.obstacles.some(o => o.elev > ceilingHeight)) return flash('Trần thấp hơn một vật thể hiện có. Hãy giảm chiều cao vật thể trước.', 'error');
    const next = { ...current, ceilingHeight };
    next.cameras = next.cameras.map(camera => normalizeCameraPlacement(camera, next));
    if (next.cameras.some(camera => cameraMount(camera) === 'ceiling' && !canPlaceCeilingCamera(camera, next))) return flash('Chiều cao mới làm camera vướng vật thể. Hãy đổi vị trí camera trước.', 'error');
    setLayout(next);
  };
  const setRoom = (w: number, h: number) => {
    const next = resizeRoom(layout, w, h);
    if (next === layout) return flash('Không thể đổi kích thước. Vật cản sẽ chồng lấn, vượt tường hoặc lưới quá dày.', 'error');
    setLayout(next);
    setPeople((current) => current.filter((person) => canPlacePerson(person.x, person.y, next.widthM, next.heightM, next.obstacles, next.floorPolygon)));
  };
  const setGridSize = (gridM: number) => {
    if (Math.ceil(layout.widthM / gridM) * Math.ceil(layout.heightM / gridM) > 12000) return flash('Lưới vượt giới hạn 12.000 ô. Hãy chọn ô lớn hơn.', 'error');
    patch({ gridM, risk: {} });
  };
  useEffect(() => {
    if (import.meta.env.MODE === 'test' || typeof document === 'undefined') return;
    const onSummaryClick = (event: MouseEvent) => {
      const target = event.target as HTMLElement | null;
      const summary = target?.closest('summary.accordion-summary');
      const details = summary?.parentElement as HTMLDetailsElement | null;
      const body = details?.querySelector('.accordion-body') as HTMLElement | null;
      if (!summary || !details || !body || !details.classList.contains('accordion-card')) return;
      if (document.querySelector('.app.is-tutorial-active')) return;
      if (details.dataset.animating === '1') {
        event.preventDefault();
        return;
      }
      event.preventDefault();
      details.dataset.animating = '1';

      if (details.open) {
        details.classList.add('is-collapsing');
        const h = body.scrollHeight;
        body.style.overflow = 'hidden';
        body.style.boxSizing = 'border-box';
        body.style.height = `${h}px`;
        body.style.opacity = '1';
        body.style.transform = 'translateY(0)';
        void body.offsetHeight;
        body.style.transition = 'height 180ms var(--m-ease), opacity 150ms var(--m-ease), transform 180ms var(--m-ease), padding-top 180ms var(--m-ease), padding-bottom 180ms var(--m-ease)';
        body.style.height = '0px';
        body.style.paddingTop = '0px';
        body.style.paddingBottom = '0px';
        body.style.opacity = '0';
        body.style.transform = 'translateY(-4px)';
        window.setTimeout(() => {
          details.classList.remove('is-collapsing');
          details.open = false;
          body.style.cssText = '';
          delete details.dataset.animating;
        }, 185);
      } else {
        details.open = true;
        const targetH = body.scrollHeight;
        body.style.overflow = 'hidden';
        body.style.boxSizing = 'border-box';
        body.style.height = '0px';
        body.style.paddingTop = '0px';
        body.style.paddingBottom = '0px';
        body.style.opacity = '0';
        body.style.transform = 'translateY(-4px)';
        void body.offsetHeight;
        body.style.transition = 'height 200ms var(--m-ease-enter), opacity 170ms var(--m-ease), transform 200ms var(--m-ease-enter), padding-top 200ms var(--m-ease-enter), padding-bottom 200ms var(--m-ease-enter)';
        body.style.height = `${targetH}px`;
        body.style.paddingTop = '';
        body.style.paddingBottom = '';
        body.style.opacity = '1';
        body.style.transform = 'translateY(0)';
        window.setTimeout(() => {
          body.style.cssText = '';
          delete details.dataset.animating;
        }, 205);
      }
    };
    document.addEventListener('click', onSummaryClick);
    return () => document.removeEventListener('click', onSummaryClick);
  }, []);
  const rotate = (dir: 1 | -1) => {
    if (sel?.kind === 'cam') setLayout((l) => ({ ...l, cameras: l.cameras.map((c) => (c.id === sel.id ? { ...c, pan: snapAngle(c.pan + dir * 15) } : c)) }));
    if (sel?.kind === 'obs') setLayout(current => rotateObstacle(current, sel.id, dir));
  };
  const addCamera = () => setLayout((l) => {
    const used = new Set(l.cameras.map((c) => `${c.x}_${c.y}`));
    const [x, y] = wallAnchors(l.widthM, l.heightM, l.gridM, l.floorPolygon).find(([ax, ay]) => !used.has(`${ax}_${ay}`)) ?? [0, 0];
    const pan = (Math.atan2(l.heightM / 2 - y, l.widthM / 2 - x) * 180) / Math.PI;
    let index = 1;
    while (l.cameras.some((camera) => camera.id === `CAM-${String(index).padStart(2, '0')}`)) index++;
    return { ...l, cameras: [...l.cameras, normalizeCameraPlacement({ ...makeCamera(`CAM-${String(index).padStart(2, '0')}`, x, y, pan), ...defaultCamSpec, target: 'Giám sát bổ sung' }, l)] };
  });
  const addCameraAt = (x: number, y: number, mount: 'wall' | 'ceiling') => {
    const l = layoutRef.current;
    let index = 1;
    while (l.cameras.some(c => c.id === `CAM-${String(index).padStart(2, '0')}`)) index++;
    const camera = placeEditedCamera({ ...makeCamera(`CAM-${String(index).padStart(2, '0')}`, x, y, 90), ...defaultCamSpec, mount, tilt: mount === 'ceiling' ? 45 : 20, target: mount === 'ceiling' ? 'Giám sát từ trần' : 'Giám sát bổ sung' }, l);
    if (!camera || l.cameras.some(c => cameraMount(c) === mount && Math.hypot(c.x - camera.x, c.y - camera.y) < .2)) return flash('Vị trí lắp camera vướng vật thể hoặc trùng camera hiện có.', 'error');
    setLayout({ ...l, cameras: [...l.cameras, camera] }); select({ kind: 'cam', id: camera.id });
  };
  const addCeilingCamera = () => {
    const point = ceilingInsertionPoint(layoutRef.current);
    if (point) addCameraAt(...point, 'ceiling');
    else flash('Không còn vị trí trần hợp lệ.', 'error');
  };
  const addPerson = (x: number, y: number, role?: 'shopper' | 'cashier') => {
    if (people.length >= MAX_PEOPLE) return flash(`Mặt bằng đã có ${MAX_PEOPLE} người.`, 'error');
    if (!canPlacePerson(x, y, layout.widthM, layout.heightM, layout.obstacles, layout.floorPolygon)) return flash('Không thể đặt người sát tường hoặc chồng lên vật cản');
    const used = new Set(people.map((person) => person.id));
    let index = 1;
    while (used.has(`PERSON-${String(index).padStart(2, '0')}`)) index++;
    const person: Person = { id: `PERSON-${String(index).padStart(2, '0')}`, x, y, ...(role ? { role } : {}) };
    setPeople((current) => [...current, person]);
    select({ kind: 'person', id: person.id });
    setTool('select');
  };
  const addPersonInFreeSpace = (role: 'shopper' | 'cashier' = 'shopper') => {
    if (role === 'cashier') {
      const cashierSpot = findCashierSpot(layout.widthM, layout.heightM, layout.obstacles, people, layout.floorPolygon);
      if (cashierSpot) {
        addPerson(cashierSpot[0], cashierSpot[1], 'cashier');
        return;
      }
    }
    const points: [number, number][] = [];
    const spacing = Math.max(0.5, layout.gridM);
    for (let y = spacing; y < layout.heightM; y += spacing) for (let x = spacing; x < layout.widthM; x += spacing) points.push([x, y]);
    points.sort((a, b) => Math.hypot(a[0] - layout.widthM / 2, a[1] - layout.heightM / 2) - Math.hypot(b[0] - layout.widthM / 2, b[1] - layout.heightM / 2));
    const spot = points.find(([x, y]) => canPlacePerson(x, y, layout.widthM, layout.heightM, layout.obstacles, layout.floorPolygon) && people.every(person => Math.hypot(x - person.x, y - person.y) >= 0.6));
    if (spot) addPerson(spot[0], spot[1], role);
    else flash(role === 'cashier' ? 'Không còn vị trí trống để thêm thu ngân.' : 'Không còn vị trí trống để thêm người.', 'error');
  };
  const deleteSelected = () => {
    if (!sel) return;
    if (sel.kind === 'cam' && layout.cameras.length === 1) {
      flash('Phải giữ ít nhất một camera');
      return;
    }
    const targetKind = sel.kind === 'cam' ? 'camera' : sel.kind === 'obs' ? 'vật thể' : 'người kiểm tra';
    const targetObj = sel.kind === 'obs' ? layout.obstacles.find((o) => o.id === sel.id)?.label ?? sel.id : sel.id;
    const targetSel = sel;
    setPendingConfirm({
      title: `Xóa ${targetKind} đang chọn?`,
      body: `Bạn có chắc muốn xóa ${targetObj} khỏi mặt bằng? Bạn vẫn có thể hoàn tác bằng Ctrl+Z.`,
      confirmLabel: 'Xác nhận xóa',
      danger: true,
      onConfirm: () => {
        if (targetSel.kind === 'cam') setLayout((l) => ({ ...l, cameras: l.cameras.filter((c) => c.id !== targetSel.id) }));
        if (targetSel.kind === 'obs') setLayout((l) => removeObstacle(l, targetSel.id));
        if (targetSel.kind === 'person') setPeople((current) => current.filter((person) => person.id !== targetSel.id));
        setSel((cur) => (cur?.id === targetSel.id && cur?.kind === targetSel.kind ? null : cur));
      },
    });
  };

  const applySpecToAllCameras = (spec: DefaultCameraSpec) => {
    setDefaultCamSpec(spec);
    if (!layout.cameras.length) return flash('Đã lưu cấu hình mặc định cho camera mới.');
    setLayout((l) => ({
      ...l,
      cameras: l.cameras.map((c) => ({ ...c, res: spec.res, fov: spec.fov, range: spec.range, model: spec.model })),
    }));
    flash(`Đã áp dụng cho ${layout.cameras.length} camera (${spec.range} m · ${spec.fov}° · ${spec.res}px)`);
  };
  const cameraProfilesForLayout = (targetLayout: Layout, count: number) => {
    const fallbackSpec = targetLayout.cameras[0]
      ? { fov: targetLayout.cameras[0].fov, res: targetLayout.cameras[0].res, range: targetLayout.cameras[0].range, height: targetLayout.cameras[0].height, model: targetLayout.cameras[0].model }
      : defaultCamSpec;
    return Array.from({ length: count }, (_, index) =>
      targetLayout.cameras[index] ?? { ...makeCamera(`CAM-${String(index + 1).padStart(2, '0')}`, 0, 0, 0), ...fallbackSpec }
    );
  };
  const cameraProfilesFor = (count: number) => cameraProfilesForLayout(layout, count);
  const finishOptWithDoriReveal = (after: Layout) => {
    const heavyAfter =
      Math.ceil(after.widthM / after.gridM) * Math.ceil(after.heightM / after.gridM) > 1500 ||
      after.obstacles.length > 40 ||
      after.cameras.length > 25;
    if (heavyAfter && import.meta.env.MODE !== 'test') {
      pendingOptRevealRef.current = after;
      publishLoadingSlot('opt', { steps: DORI_STEPS, activeStep: 1, label: 'Đang tính toán vùng phủ DORI…', pct: 68 });
    } else {
      pendingOptRevealRef.current = null;
      publishLoadingSlot('opt', null);
    }
  };
  const handleLiveOptStep = (step: OptTraceStep, dualEnabled: boolean, handTarget: number) => {
    if (step.kind === 'scan') {
      setOptHud({
        phase: 'scan',
        stepIndex: 0,
        totalSteps: 1,
        callout: step.label,
        dualHeight: dualEnabled,
        handTarget,
        canSkip: false,
      });
    } else if (step.kind === 'probe_k') {
      setOptHud({
        phase: 'scan',
        stepIndex: step.k,
        totalSteps: step.maxK,
        callout: `Đang thử phương án ${step.k} camera…`,
        detail: step.met ? 'Đạt KPI mục tiêu!' : 'Đang tìm số cam tối ưu…',
        red: step.red,
        yellow: step.yellow,
        hand: step.hand,
        dualHeight: dualEnabled,
        handTarget,
        canSkip: false,
      });
    }
  };

  const playOptimizationTrace = async (
    trace: OptTraceStep[] | undefined,
    signal: AbortSignal,
    opts: { dualHeight: boolean; handTarget: number; initialCameras: Camera[]; floorPrefix?: string }
  ): Promise<'done' | 'skipped' | 'aborted'> => {
    const prefix = opts.floorPrefix ? `[${opts.floorPrefix}] ` : '';
    if (
      import.meta.env.MODE === 'test' ||
      !trace?.length ||
      typeof window === 'undefined' ||
      typeof window.requestAnimationFrame !== 'function'
    ) {
      return 'done';
    }
    const probeSteps = trace.filter((s): s is Extract<OptTraceStep, { kind: 'probe_k' }> => s.kind === 'probe_k');
    const actionSteps = trace.filter((s): s is Extract<OptTraceStep, { kind: 'place' | 'move' }> => s.kind === 'place' || s.kind === 'move');
    if (!actionSteps.length && !probeSteps.length) return 'done';

    const sampledProbes: Extract<OptTraceStep, { kind: 'probe_k' }>[] =
      probeSteps.length <= 4
        ? probeSteps
        : [probeSteps[0], probeSteps[Math.floor(probeSteps.length * 0.45)], probeSteps[Math.floor(probeSteps.length * 0.78)], probeSteps[probeSteps.length - 1]];
    const placeTotal = actionSteps.filter((s) => s.kind === 'place').length || (actionSteps[actionSteps.length - 1]?.cameras.length ?? 0);
    const batchSize = placeBatchSize(placeTotal);

    type PlayItem =
      | Extract<OptTraceStep, { kind: 'probe_k' | 'move' }>
      | { kind: 'place_batch'; steps: Extract<OptTraceStep, { kind: 'place' }>[] }
      | { kind: 'polish_done'; cameras: Camera[]; red: number; yellow: number; hand?: number };

    const groupedActions: PlayItem[] = [];
    for (let i = 0; i < actionSteps.length; ) {
      const cur = actionSteps[i];
      if (cur.kind === 'place') {
        const batch: Extract<OptTraceStep, { kind: 'place' }>[] = [];
        while (i < actionSteps.length && actionSteps[i].kind === 'place' && batch.length < batchSize) {
          batch.push(actionSteps[i] as Extract<OptTraceStep, { kind: 'place' }>);
          i++;
        }
        groupedActions.push({ kind: 'place_batch', steps: batch });
      } else {
        groupedActions.push(cur);
        i++;
      }
    }
    const lastAction = actionSteps[actionSteps.length - 1];
    if (lastAction && groupedActions[groupedActions.length - 1]?.kind !== 'move') {
      groupedActions.push({
        kind: 'polish_done',
        cameras: lastAction.cameras,
        red: lastAction.red,
        yellow: lastAction.yellow,
        hand: lastAction.hand,
      });
    }

    const playable: PlayItem[] = [...sampledProbes, ...groupedActions];
    const stepMs = Math.max(120, Math.min(300, Math.floor(4200 / Math.max(1, groupedActions.length))));
    const probeMs = 175;

    const shortestAngle = (from: number, to: number) => ((to - from + 540) % 360) - 180;
    const easeOutCubic = (t: number) => 1 - Math.pow(1 - t, 3);
    const runFrames = (durationMs: number, onTick: (t: number) => void) =>
      new Promise<'ok' | 'aborted' | 'skipped'>((resolve) => {
        const start = performance.now();
        const frame = (now: number) => {
          if (signal.aborted) { resolve('aborted'); return; }
          if (optSkipRef.current) { resolve('skipped'); return; }
          const t = Math.min(1, (now - start) / Math.max(1, durationMs));
          onTick(t);
          if (t >= 1) { resolve('ok'); return; }
          window.requestAnimationFrame(frame);
        };
        window.requestAnimationFrame(frame);
      });

    let placeCount = 0;
    for (let i = 0; i < playable.length; i++) {
      if (signal.aborted) return 'aborted';
      if (optSkipRef.current) return 'skipped';
      const step = playable[i];
      if (step.kind === 'probe_k') {
        setOptHud({
          phase: 'scan',
          stepIndex: i + 1,
          totalSteps: playable.length,
          placeTotal,
          callout: `${prefix}${step.met ? `Tìm thấy phương án ${step.k} camera đạt KPI!` : `Thử phương án ${step.k} camera…`}`,
          detail: step.met ? 'Đang dựng từng bước bố trí…' : 'Chưa đạt đủ KPI, thử tăng cam',
          red: step.red,
          yellow: step.yellow,
          hand: step.hand,
          dualHeight: opts.dualHeight,
          handTarget: opts.handTarget,
          canSkip: true,
        });
        setOptAnim({ cameras: opts.initialCameras, activeCamId: null });
        const status = await runFrames(probeMs, () => {});
        if (status !== 'ok') return status;
      } else if (step.kind === 'place_batch') {
        const batch = step.steps;
        const first = batch[0];
        const last = batch[batch.length - 1];
        placeCount += batch.length;
        const isMulti = batch.length > 1;
        setOptHud({
          phase: 'place',
          stepIndex: i + 1,
          totalSteps: playable.length,
          placeCount,
          placeTotal,
          activeCamId: isMulti ? `${first.camera.id}–${last.camera.id.replace('CAM-', '')}` : last.camera.id,
          callout: `${prefix}${isMulti ? `Đặt ${batch.length} camera` : `Đặt ${last.camera.id}`}`,
          detail: last.reason,
          red: last.red,
          yellow: last.yellow,
          hand: last.hand,
          dualHeight: opts.dualHeight,
          handTarget: opts.handTarget,
          canSkip: true,
        });
        const batchIds = batch.map((s) => s.camera.id);
        const status = await runFrames(stepMs, (t) => {
          setOptAnim({
            cameras: last.cameras,
            activeCamId: last.camera.id,
            activeCamIds: isMulti ? batchIds : undefined,
            actionTag: isMulti ? `+${batch.length} camera` : `${last.camera.id} · Mới đặt`,
            pulsePhase: t,
          });
        });
        if (status !== 'ok') return status;
      } else if (step.kind === 'move') {
        const actionText = step.moved && step.rotated
          ? 'dời vị trí & xoay góc'
          : step.moved
            ? 'dời sang vị trí tối ưu hơn'
            : 'xoay góc nhìn tối ưu';
        const detail = step.moved
          ? `(${step.from.x.toFixed(1)}, ${step.from.y.toFixed(1)}) → (${step.to.x.toFixed(1)}, ${step.to.y.toFixed(1)})`
          : `${Math.round(step.from.pan)}° → ${Math.round(step.to.pan)}°`;
        setOptHud({
          phase: 'move',
          stepIndex: i + 1,
          totalSteps: playable.length,
          placeCount,
          placeTotal,
          swapPass: step.pass,
          activeCamId: step.to.id,
          callout: `${prefix}${step.to.id} ${actionText}`,
          detail,
          red: step.red,
          yellow: step.yellow,
          hand: step.hand,
          dualHeight: opts.dualHeight,
          handTarget: opts.handTarget,
          canSkip: true,
        });
        const status = await runFrames(stepMs, (t) => {
          const moveT = easeOutCubic(Math.min(1, t / 0.78));
          const interpCam: Camera = {
            ...step.to,
            x: step.from.x + (step.to.x - step.from.x) * moveT,
            y: step.from.y + (step.to.y - step.from.y) * moveT,
            pan: (step.from.pan + shortestAngle(step.from.pan, step.to.pan) * moveT + 360) % 360,
          };
          const frameCams = step.cameras.map((cam, idx) => (idx === step.index ? interpCam : cam));
          setOptAnim({
            cameras: frameCams,
            activeCamId: step.to.id,
            ghostFrom: step.from,
            moveTo: step.to,
            actionTag: `${step.to.id} · ${step.moved ? 'Dời vị trí' : 'Xoay góc'}`,
            pulsePhase: t,
          });
        });
        if (status !== 'ok') return status;
      } else if (step.kind === 'polish_done') {
        setOptHud({
          phase: 'move',
          stepIndex: i + 1,
          totalSteps: playable.length,
          placeCount,
          placeTotal,
          activeCamId: null,
          callout: `${prefix}Kiểm tra tinh chỉnh · vị trí đã tối ưu`,
          detail: 'Không cần dời thêm camera',
          red: step.red,
          yellow: step.yellow,
          hand: step.hand,
          dualHeight: opts.dualHeight,
          handTarget: opts.handTarget,
          canSkip: true,
        });
        setOptAnim({
          cameras: step.cameras,
          activeCamId: null,
        });
        const status = await runFrames(320, () => {});
        if (status !== 'ok') return status;
      }
    }
    return 'done';
  };

  const playAllFloorsTraces = async (
    snapshotFloors: FloorState[],
    floorTraces: Array<OptTraceStep[] | undefined>,
    solvedCams: Camera[][],
    startActiveIdx: number,
    inputLayout: Layout,
    dualEnabled: boolean,
    handTarget: number,
    signal: AbortSignal
  ): Promise<'done' | 'aborted'> => {
    const working = snapshotFloors.map((f) => ({ ...f }));
    let curViewIdx = startActiveIdx;
    for (let i = 0; i < working.length; i++) {
      if (signal.aborted) {
        history.current.ignoreNext = true;
        setActiveFloorIndex(startActiveIdx);
        setFloors(snapshotFloors);
        setLayout(inputLayout);
        setPeople(snapshotFloors[startActiveIdx]?.people ?? []);
        return 'aborted';
      }
      setOptAnim({ cameras: working[i].layout.cameras, activeCamId: null });
      if (i !== curViewIdx) {
        curViewIdx = i;
        history.current.ignoreNext = true;
        setFocusAllFloors(false);
        setActiveFloorIndex(i);
        setLayout(working[i].layout);
        setPeople(working[i].people);
      }
      const playStatus = await playOptimizationTrace(floorTraces[i], signal, {
        dualHeight: Boolean(working[i].layout.optimization?.dualHeight ?? dualEnabled),
        handTarget: working[i].layout.optimization?.handTarget ?? handTarget,
        initialCameras: working[i].layout.cameras,
        floorPrefix: `${working[i].name} (${i + 1}/${working.length})`,
      });
      if (playStatus === 'aborted' || signal.aborted) {
        history.current.ignoreNext = true;
        setActiveFloorIndex(startActiveIdx);
        setFloors(snapshotFloors);
        setLayout(inputLayout);
        setPeople(snapshotFloors[startActiveIdx]?.people ?? []);
        return 'aborted';
      }
      working[i] = { ...working[i], layout: { ...working[i].layout, cameras: solvedCams[i] } };
      history.current.ignoreNext = true;
      setFloors([...working]);
      setLayout(working[i].layout);
      if (playStatus === 'skipped') break;
    }
    return 'done';
  };

  const autoOptimize = async (count = cameraBudget) => {
    if (!Number.isInteger(count) || count < 1) return flash('Nhập số camera nguyên từ 1 trở lên.', 'error');
    if (optimizationController.current) return;
    if (!zones.some((zone) => !zone.solid)) return flash('Mặt bằng không có ô sàn trống để đánh giá.', 'error');
    const controller = new AbortController();
    optimizationController.current = controller;
    optSkipRef.current = false;
    const inputLayout = layout;
    if (dimension === '3d') {
      setDimension('plan');
      setCameraViewId(null);
    }
    if (messageTimer.current !== null) { clearTimeout(messageTimer.current); messageTimer.current = null; }
    setOptimizing(true);
    const dualEnabled = Boolean(layout.optimization?.dualHeight);
    const handTarget = layout.optimization?.handTarget ?? 80;
    setOptHud({
      phase: 'scan',
      stepIndex: 0,
      totalSteps: 1,
      placeTotal: count,
      callout: `Đang phân tích vị trí cho ${count} camera…`,
      dualHeight: dualEnabled,
      handTarget,
      canSkip: false,
    });
    setOptAnim(null);
    setMsg(`Đang tối ưu vị trí cho tối đa ${count} camera…`);
    const t0 = performance.now();
    const activeIdx = activeFloorIndexRef.current;
    const snapshotFloors = floorsRef.current.map((f, i) => (i === activeIdx ? { ...f, layout: inputLayout, people } : f));
    let handedOffToDori = false;
    try {
      if (snapshotFloors.length <= 1) {
        const cameraProfiles = cameraProfilesFor(count);
        const { cameras, trace } = await requestOptimize(
          layout,
          zones,
          count,
          cameraProfiles,
          controller.signal,
          {
            recordTrace: true,
            onStep: (step) => handleLiveOptStep(step, dualEnabled, handTarget),
          }
        );
        if (controller.signal.aborted) return flash('Đã hủy tối ưu.');
        if (layoutRef.current !== inputLayout) return flash('Mặt bằng đã thay đổi. Hãy tối ưu lại với cấu hình mới.', 'error');
        const t1 = performance.now();
        const playStatus = await playOptimizationTrace(trace, controller.signal, {
          dualHeight: dualEnabled,
          handTarget,
          initialCameras: inputLayout.cameras,
        });
        if (playStatus === 'aborted' || controller.signal.aborted) return flash('Đã hủy tối ưu.');
        if (layoutRef.current !== inputLayout) return flash('Mặt bằng đã thay đổi. Hãy tối ưu lại với cấu hình mới.', 'error');
        setOptHud(null);
        setOptAnim(null);
        setSel(null);
        const after = { ...inputLayout, cameras };
        const afterScore = evaluate(after, zones).score;
        const fmtDelta1 = (delta: number) => {
          const rounded = Math.round(delta * 10) / 10;
          const safe = Object.is(rounded, -0) ? 0 : rounded;
          return `${safe >= 0 ? '+' : ''}${safe.toFixed(1)}`;
        };
        const dRed = fmtDelta1(afterScore.red - score.red);
        const dWeighted = fmtDelta1(afterScore.weighted - score.weighted);
        finishOptWithDoriReveal(after);
        handedOffToDori = pendingOptRevealRef.current === after;
        setLayout(after);
        setComparison({ before: inputLayout, after, score }); goStep('results'); setSolveMs(t1 - t0);
        flash(`Đã tối ưu ${cameras.length}/${count} camera · Đỏ ${dRed}% · Điểm ${dWeighted}`);
        requestAnimationFrame(() => requestAnimationFrame(() => setRenderMs(performance.now() - t1)));
      } else {
        const alloc = allocateCameraBudget(floorRiskWeights, count, floorBudgetOverrides);
        const solvedCams: Camera[][] = snapshotFloors.map((f) => f.layout.cameras);
        const floorTraces: Array<OptTraceStep[] | undefined> = snapshotFloors.map(() => undefined);
        for (let i = 0; i < snapshotFloors.length; i++) {
          if (controller.signal.aborted) return flash('Đã hủy tối ưu.');
          const floorEntry = snapshotFloors[i];
          const targetCount = alloc[i] ?? 0;
          const fZones = i === activeIdx ? zones : buildZones(floorEntry.layout);
          if (!fZones.some((z) => !z.solid) || targetCount <= 0) {
            solvedCams[i] = [];
            continue;
          }
          const fProfiles = cameraProfilesForLayout(floorEntry.layout, targetCount);
          const fDual = Boolean(floorEntry.layout.optimization?.dualHeight ?? dualEnabled);
          const fHand = floorEntry.layout.optimization?.handTarget ?? handTarget;
          setOptHud({
            phase: 'scan',
            stepIndex: i,
            totalSteps: snapshotFloors.length,
            placeTotal: count,
            callout: `Đang tối ưu ${floorEntry.name} (${targetCount}/${count} camera)…`,
            dualHeight: fDual,
            handTarget: fHand,
            canSkip: false,
          });
          const res = await solveLocally(
            {
              layout: floorEntry.layout,
              zones: fZones,
              count: targetCount,
              profiles: fProfiles,
              mode: 'positions',
              recordTrace: true,
            },
            controller.signal,
            undefined,
            (step) => handleLiveOptStep(step, fDual, fHand)
          );
          if (controller.signal.aborted) return flash('Đã hủy tối ưu.');
          solvedCams[i] = res.cameras;
          floorTraces[i] = res.trace;
        }
        if (layoutRef.current !== inputLayout) return flash('Mặt bằng đã thay đổi. Hãy tối ưu lại với cấu hình mới.', 'error');
        const t1 = performance.now();
        const multiStatus = await playAllFloorsTraces(
          snapshotFloors,
          floorTraces,
          solvedCams,
          activeIdx,
          inputLayout,
          dualEnabled,
          handTarget,
          controller.signal
        );
        if (multiStatus === 'aborted' || controller.signal.aborted) return flash('Đã hủy tối ưu.');
        setOptHud(null);
        setOptAnim(null);
        setSel(null);
        const updatedFloors = snapshotFloors.map((f, i) => ({
          ...f,
          layout: { ...f.layout, cameras: solvedCams[i] },
        }));
        const beforeCombined = aggregateFloorScores(snapshotFloors.map((f, i) => (i === activeIdx ? score : getCachedFloorEval(f.layout).score)));
        const after = updatedFloors[activeIdx].layout;
        finishOptWithDoriReveal(after);
        handedOffToDori = pendingOptRevealRef.current === after;
        history.current.ignoreNext = true;
        setActiveFloorIndex(activeIdx);
        setFloors(updatedFloors);
        setLayout(after);
        setPeople(updatedFloors[activeIdx].people);
        setComparison({ before: inputLayout, after, score, beforeCombined, beforeFloors: snapshotFloors, afterFloors: updatedFloors }); goStep('results'); setDoriRunSeq((s) => s + 1); setSolveMs(t1 - t0);
        const breakdown = updatedFloors.map((f) => `${f.name}: ${f.layout.cameras.length}`).join(' + ');
        const totalPlaced = updatedFloors.reduce((s, f) => s + f.layout.cameras.length, 0);
        flash(`Đã tối ưu ${totalPlaced}/${count} camera (${breakdown})`);
        requestAnimationFrame(() => requestAnimationFrame(() => setRenderMs(performance.now() - t1)));
      }
    } catch (error) {
      flash((error as Error).name === 'AbortError' ? 'Đã hủy tối ưu.' : `Tối ưu thất bại — ${(error as Error).message}`, (error as Error).name === 'AbortError' ? 'success' : 'error');
    } finally {
      optimizationController.current = null;
      setOptimizing(false);
      setOptHud(null);
      setOptAnim(null);
      if (!handedOffToDori) {
        pendingOptRevealRef.current = null;
        publishLoadingSlot('opt', null);
      }
    }
  };
  const minimizeCameras = async () => {
    if (optimizationController.current) return;
    if (!zones.some((zone) => !zone.solid)) return flash('Mặt bằng không có ô sàn trống để đánh giá.', 'error');
    const controller = new AbortController();
    optimizationController.current = controller;
    optSkipRef.current = false;
    const inputLayout = layout;
    if (dimension === '3d') {
      setDimension('plan');
      setCameraViewId(null);
    }
    if (messageTimer.current !== null) { clearTimeout(messageTimer.current); messageTimer.current = null; }
    setOptimizing(true);
    const dualEnabled = Boolean(layout.optimization?.dualHeight);
    const handTarget = layout.optimization?.handTarget ?? 80;
    setOptHud({
      phase: 'scan',
      stepIndex: 0,
      totalSteps: 1,
      callout: 'Đang quét mặt bằng tìm số camera tối thiểu…',
      dualHeight: dualEnabled,
      handTarget,
      canSkip: false,
    });
    setOptAnim(null);
    setMsg(dualEnabled ? `Đang tìm số camera theo KPI Đỏ ≥95%, Vàng ≥80% và Tầm tay ≥${handTarget}%…` : 'Đang tìm số camera theo KPI Đỏ ≥95% và Vàng ≥80%…');
    const t0 = performance.now();
    const activeIdx = activeFloorIndexRef.current;
    const snapshotFloors = floorsRef.current.map((f, i) => (i === activeIdx ? { ...f, layout: inputLayout, people } : f));
    let handedOffToDori = false;
    try {
      if (snapshotFloors.length <= 1) {
        const maxSearch = Math.min(200, Math.max(layout.cameras.length, Math.ceil((layout.widthM * layout.heightM) / 35)));
        const cameraProfiles = cameraProfilesFor(maxSearch);
        const result = await solveLocally(
          { layout, zones, count: cameraProfiles.length, profiles: cameraProfiles, mode: 'minimum', recordTrace: true },
          controller.signal,
          undefined,
          (step) => handleLiveOptStep(step, dualEnabled, handTarget)
        );
        if (controller.signal.aborted) return flash('Đã hủy tối ưu.');
        if (layoutRef.current !== inputLayout) return flash('Mặt bằng đã thay đổi. Hãy tối ưu lại với cấu hình mới.', 'error');
        const t1 = performance.now();
        const playStatus = await playOptimizationTrace(result.trace, controller.signal, {
          dualHeight: dualEnabled,
          handTarget,
          initialCameras: inputLayout.cameras,
        });
        if (playStatus === 'aborted' || controller.signal.aborted) return flash('Đã hủy tối ưu.');
        if (layoutRef.current !== inputLayout) return flash('Mặt bằng đã thay đổi. Hãy tối ưu lại với cấu hình mới.', 'error');
        setOptHud(null);
        setOptAnim(null);
        setSel(null);
        const after = { ...inputLayout, cameras: result.cameras };
        finishOptWithDoriReveal(after);
        handedOffToDori = pendingOptRevealRef.current === after;
        setLayout(after);
        setCameraBudget(result.cameras.length);
        setComparison({ before: inputLayout, after, score }); goStep('results');
        setSolveMs(t1 - t0);
        const status = result.metTargets ? 'Đạt KPI' : 'Chưa đạt đủ KPI';
        const handSuffix = dualEnabled && result.hand !== undefined ? ` · Tầm tay ${(Math.round(result.hand * 10) / 10).toFixed(1)}%` : '';
        flash(`${status} · dùng ${result.cameras.length} camera (tối đa ${cameraProfiles.length}) · Đỏ ${(Math.round(result.red * 10) / 10).toFixed(1)}% · Vàng ${(Math.round(result.yellow * 10) / 10).toFixed(1)}%${handSuffix}`);
        requestAnimationFrame(() => requestAnimationFrame(() => setRenderMs(performance.now() - t1)));
      } else {
        const solvedCams: Camera[][] = snapshotFloors.map((f) => f.layout.cameras);
        const floorTraces: Array<OptTraceStep[] | undefined> = snapshotFloors.map(() => undefined);
        let allMet = true;
        for (let i = 0; i < snapshotFloors.length; i++) {
          if (controller.signal.aborted) return flash('Đã hủy tối ưu.');
          const floorEntry = snapshotFloors[i];
          const fZones = i === activeIdx ? zones : buildZones(floorEntry.layout);
          if (!fZones.some((z) => !z.solid)) {
            solvedCams[i] = [];
            continue;
          }
          const maxFloorSearch = Math.min(200, Math.max(floorEntry.layout.cameras.length, Math.ceil((floorEntry.layout.widthM * floorEntry.layout.heightM) / 35)));
          const fProfiles = cameraProfilesForLayout(floorEntry.layout, maxFloorSearch);
          const fDual = Boolean(floorEntry.layout.optimization?.dualHeight ?? dualEnabled);
          const fHand = floorEntry.layout.optimization?.handTarget ?? handTarget;
          setOptHud({
            phase: 'scan',
            stepIndex: i,
            totalSteps: snapshotFloors.length,
            callout: `Đang tìm số cam tối thiểu cho ${floorEntry.name}…`,
            dualHeight: fDual,
            handTarget: fHand,
            canSkip: false,
          });
          const res = await solveLocally(
            {
              layout: floorEntry.layout,
              zones: fZones,
              count: fProfiles.length,
              profiles: fProfiles,
              mode: 'minimum',
              recordTrace: true,
            },
            controller.signal,
            undefined,
            (step) => handleLiveOptStep(step, fDual, fHand)
          );
          if (controller.signal.aborted) return flash('Đã hủy tối ưu.');
          if (!res.metTargets) allMet = false;
          solvedCams[i] = res.cameras;
          floorTraces[i] = res.trace;
        }
        if (layoutRef.current !== inputLayout) return flash('Mặt bằng đã thay đổi. Hãy tối ưu lại với cấu hình mới.', 'error');
        const t1 = performance.now();
        const multiStatus = await playAllFloorsTraces(
          snapshotFloors,
          floorTraces,
          solvedCams,
          activeIdx,
          inputLayout,
          dualEnabled,
          handTarget,
          controller.signal
        );
        if (multiStatus === 'aborted' || controller.signal.aborted) return flash('Đã hủy tối ưu.');
        setOptHud(null);
        setOptAnim(null);
        setSel(null);
        const updatedFloors = snapshotFloors.map((f, i) => ({
          ...f,
          layout: { ...f.layout, cameras: solvedCams[i] },
        }));
        const after = updatedFloors[activeIdx].layout;
        finishOptWithDoriReveal(after);
        handedOffToDori = pendingOptRevealRef.current === after;
        history.current.ignoreNext = true;
        setActiveFloorIndex(activeIdx);
        setFloors(updatedFloors);
        setLayout(after);
        setPeople(updatedFloors[activeIdx].people);
        const totalPlaced = updatedFloors.reduce((s, f) => s + f.layout.cameras.length, 0);
        setCameraBudget(totalPlaced);
        setFloorBudgetOverrides({});
        const beforeCombined = aggregateFloorScores(snapshotFloors.map((f, i) => (i === activeIdx ? score : getCachedFloorEval(f.layout).score)));
        setComparison({ before: inputLayout, after, score, beforeCombined, beforeFloors: snapshotFloors, afterFloors: updatedFloors }); goStep('results'); setDoriRunSeq((s) => s + 1);
        setSolveMs(t1 - t0);
        const breakdown = updatedFloors.map((f) => `${f.name}: ${f.layout.cameras.length}`).join(' + ');
        const status = allMet ? 'Đạt KPI' : 'Chưa đạt đủ KPI';
        flash(`${status} · tổng ${totalPlaced} camera (${breakdown})`);
        requestAnimationFrame(() => requestAnimationFrame(() => setRenderMs(performance.now() - t1)));
      }
    } catch (error) {
      flash((error as Error).name === 'AbortError' ? 'Đã hủy tối ưu.' : `Tìm số camera thất bại — ${(error as Error).message}`, (error as Error).name === 'AbortError' ? 'success' : 'error');
    } finally {
      optimizationController.current = null;
      setOptimizing(false);
      setOptHud(null);
      setOptAnim(null);
      if (!handedOffToDori) {
        pendingOptRevealRef.current = null;
        publishLoadingSlot('opt', null);
      }
    }
  };
  const runUnweighted = async () => {
    if (optimizationController.current) return;
    if (!zones.some((zone) => !zone.solid)) return flash('Mặt bằng không có ô sàn trống để đánh giá.', 'error');
    const controller = new AbortController();
    optimizationController.current = controller;
    setOptimizing(true);
    setMsg('Đang tính phương án không trọng số…');
    const inputLayout = layout;
    try {
      const result = await solveLocally({ layout, zones, count: layout.cameras.length, profiles: layout.cameras, mode: 'unweighted' }, controller.signal);
      if (layoutRef.current !== inputLayout) return flash('Mặt bằng đã thay đổi. Hãy chạy lại phép so sánh.', 'error');
      setUnweighted(evaluate({ ...layout, cameras: result.cameras }, zones).score);
      flash('Đã cập nhật bảng so sánh phương án.');
    } catch (error) {
      flash((error as Error).name === 'AbortError' ? 'Đã hủy phép so sánh.' : (error as Error).message, 'error');
    } finally {
      optimizationController.current = null;
      setOptimizing(false);
    }
  };
  const stress = () => setLayout((l) => ({ ...l, cameras: Array.from({ length: 20 }, (_, i) => { const a = wallAnchors(l.widthM, l.heightM, l.gridM, l.floorPolygon); const [x, y] = a[Math.floor((i * a.length) / 20)]; return normalizeCameraPlacement(makeCamera(`CAM-${String(i + 1).padStart(2, '0')}`, x, y, (Math.atan2(l.heightM / 2 - y, l.widthM / 2 - x) * 180) / Math.PI), l); }) }));

  const savePng = async () => {
    if (!stageRef.current || exportState === 'png') return;
    setExportState('png');
    publishLoadingSlot('export', { steps: PNG_STEPS, activeStep: 0, label: 'Đang chuẩn bị bản vẽ PNG…', pct: 24 });
    const { default: Konva } = await import('konva');
    const worldWidth = displayedLayout.widthM * displayedLayout.pixelsPerMeter + PAD * 2;
    const worldHeight = displayedLayout.heightM * displayedLayout.pixelsPerMeter + PAD * 2;
    const imageWidth = worldWidth + 220, imageHeight = Math.max(worldHeight, 74 + displayedLayout.cameras.length * 56);
    const exportScale = Math.min(1, 1024 / Math.max(imageWidth, imageHeight));
    const imageStage = stageRef.current.clone({
      container: document.createElement('div'),
      width: Math.ceil(imageWidth * exportScale),
      height: Math.ceil(imageHeight * exportScale),
      x: 0, y: 0, scaleX: exportScale, scaleY: exportScale
    });
    try {
      const background = new Konva.Layer({ listening: false });
      background.add(new Konva.Rect({ width: imageWidth, height: imageHeight, fill: '#fafbf6' }));
      imageStage.add(background); background.moveToBottom();
      const schedule = new Konva.Layer({ listening: false });
      schedule.add(new Konva.Rect({ x: worldWidth, width: 220, height: imageHeight, fill: '#f7f7ef', stroke: '#dedfd3', strokeWidth: 1 }));
      schedule.add(new Konva.Text({ x: worldWidth + 18, y: 24, text: 'CAMERA', fontSize: 13, fontStyle: 'bold', fill: '#3f4d34' }));
      displayedLayout.cameras.forEach((camera, index) => {
        const y = 58 + index * 56;
        schedule.add(new Konva.Text({ x: worldWidth + 18, y, width: 188, text: `${cameraNumber(index)} · ${camera.id} · ${camera.pan}°`, fontSize: 11, fontStyle: 'bold', fill: '#3f4d34', wrap: 'none', ellipsis: true }));
        schedule.add(new Konva.Text({ x: worldWidth + 18, y: y + 18, text: `${cameraMount(camera) === 'ceiling' ? 'Trần' : 'Tường'} · FOV ${camera.fov}° · H ${camera.height} m`, fontSize: 10, fill: '#737c65' }));
        if (camera.target) schedule.add(new Konva.Text({ x: worldWidth + 18, y: y + 33, width: 188, text: camera.target, fontSize: 9, fill: '#848778', wrap: 'none', ellipsis: true }));
      });
      imageStage.add(schedule);
      publishLoadingSlot('export', { steps: PNG_STEPS, activeStep: 1, label: 'Đang kết xuất hình ảnh PNG…', pct: 75 });
      const response = await fetch(imageStage.toDataURL({ pixelRatio: 2 }));
      download('opticam_canvas.png', await response.blob());
      publishLoadingSlot('export', null);
      setExportState('done-png');
      flash('Đã tải bản vẽ PNG ✓');
      setTimeout(() => setExportState(s => s === 'done-png' ? 'idle' : s), 1800);
    } finally {
      publishLoadingSlot('export', null);
      setExportState(s => s === 'png' ? 'idle' : s);
      imageStage.destroy();
    }
  };
  const saveFloorplanBw = async () => {
    if (exportState === 'bw') return;
    setExportState('bw');
    publishLoadingSlot('export', { steps: PNG_STEPS, activeStep: 0, label: 'Đang dựng mặt bằng kiến trúc trắng đen…', pct: 32 });
    try {
      publishLoadingSlot('export', { steps: PNG_STEPS, activeStep: 1, label: 'Đang kết xuất mặt bằng & ký hiệu camera…', pct: 76 });
      const blob = await exportBlackWhiteFloorplanPng(displayedLayout, { pixelRatio: 2 });
      download(sanitizeExportFilename(displayedLayout.name), blob);
      publishLoadingSlot('export', null);
      setExportState('done-bw');
      flash('Đã tải mặt bằng trắng đen (CAD) ✓');
      setTimeout(() => setExportState(s => s === 'done-bw' ? 'idle' : s), 1800);
    } finally {
      publishLoadingSlot('export', null);
      setExportState(s => s === 'bw' ? 'idle' : s);
    }
  };
  const benchmark = async () => {
    stress(); setBrush(null); setTool('select');
    publishLoadingSlot('export', { label: 'Đang đo hiệu năng 20 camera…', pct: 4 });
    const frame = () => new Promise<number>((r) => requestAnimationFrame(r));
    await frame(); await frame();
    const dts: number[] = []; let last = await frame();
    for (let f = 0; f < 120; f++) {
      const now = await frame(); dts.push(now - last); last = now;
      if (f % 6 === 0) publishLoadingSlot('export', { label: 'Đang đo hiệu năng 20 camera…', pct: Math.round((f / 120) * 100) });
      setLayout((l) => ({ ...l, cameras: l.cameras.map((c, i) => ({ ...c, pan: snapAngle(c.pan + (f % 3 === i % 3 ? 15 : 0)) })) }));
    }
    publishLoadingSlot('export', null);
    const mean = dts.reduce((a, b) => a + b, 0) / dts.length, p95 = [...dts].sort((a, b) => a - b)[Math.floor(dts.length * 0.95)];
    flash(`20 camera × 120 khung: ${(1000 / mean).toFixed(0)} FPS TB · p95 ${p95.toFixed(1)} ms · vẽ heatmap ${drawMsRef.current.toFixed(1)} ms`);
  };
  const openProject = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) return flash('Tệp vượt giới hạn 5 MB.', 'error');
    publishLoadingSlot('export', { steps: JSON_STEPS, activeStep: 0, label: 'Đang đọc tệp dự án JSON…', pct: 35 });
    const reader = new FileReader();
    reader.onerror = () => { publishLoadingSlot('export', null); flash('Không đọc được tệp đã chọn.', 'error'); };
    reader.onload = () => {
      try {
        if (loadLayout(parseBundle(String(reader.result)))) { goStep('plan'); flash('Đã nạp dự án'); }
        else setMsg('');
      } catch (error) {
        flash(`Lỗi — ${(error as Error).message}`, 'error');
      } finally {
        publishLoadingSlot('export', null);
      }
    };
    reader.readAsText(file);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return;
      const k = e.key.toLowerCase();
      if (showBefore && ['c', 'r', 'delete', 'backspace'].includes(k)) return;
      if (bom) { if (k === 'escape') setBom(false); return; }
      if ((e.ctrlKey || e.metaKey) && k === 'z') { e.preventDefault(); e.shiftKey ? redo() : undo(); return; }
      if ((e.ctrlKey || e.metaKey) && k === 'y') { e.preventDefault(); redo(); return; }
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (dimension === '3d' && cameraViewId && ['c', 'r', 'delete', 'backspace'].includes(k)) return;
      if (dimension === '3d' && !cameraViewId && threeNavMode !== 'orbit' && ['escape', 'a', 'b', 'c', 'f', 'g', 'o', 'r', 'w', '1', '2', '3', '4', '5', '6', '7', '8', '9'].includes(k)) return;
      if (k === 'escape') {
        if (showCustomBuilder) { setShowCustomBuilder(false); return; }
        if (pendingConfirm) { setPendingConfirm(null); return; }
        if (pendingLayout) { setPendingLayout(null); return; }
        if (placing) { setPlacing(null); return; }
        setBrush(null); setTool('select'); setSel(null); setMeasure(null); setCameraViewId(null);
      } else if (k === 'b') setBom((v) => !v); else if (k === 'o' && isPlanning) (document.getElementById(CAMERA_OPTIMIZATION_FORM) as HTMLFormElement | null)?.requestSubmit();
      else if (k === 'g') setGrid((v) => !v); else if (k === 'a') setAnchors((v) => !v); else if (k === 'c' && isPlanning) addCamera();
      else if (k === 'w' && isPlanning && dimension === 'plan') { setPlacing(null); setBrush(null); setMeasure(null); setTool((cur) => cur === 'wall' ? 'select' : 'wall'); }
      else if (k === 'r') {
        if (placing) setPlacing((cur) => cur && cur.type !== 'entrance' ? { ...cur, angle: snapAngle(cur.angle + 15) } : cur);
        else rotate(1);
      } else if (k === 'delete' || k === 'backspace') deleteSelected();
      else if (/^[1-9]$/.test(k) && Number(k) <= PRESETS.length) loadLayout(withManualCams(PRESETS[+k - 1]), true);
    };
    window.addEventListener('keydown', onKey); return () => window.removeEventListener('keydown', onKey);
  });
  useEffect(() => {
    setUnweighted(null);
  }, [layout]);
  useEffect(() => {
    if (layout.riskStrokes.length >= 50000) {
      setBrush(null);
      flash('Đã đạt giới hạn 50.000 nét cọ. Bạn có thể xóa cọ để tô lại.', 'error');
    }
  }, [layout.riskStrokes.length]);
  useEffect(() => {
    if (comparison && layout !== comparison.after && !comparison.afterFloors?.some((f) => f.layout === layout)) {
      setComparison(null); setShowBefore(false);
    }
  }, [layout, comparison]);
  const beforeEvaluation = useMemo(() => comparison ? evaluate(comparison.before, buildZones(comparison.before)) : null, [comparison]);
  const displayedLayout = showBefore && comparison ? comparison.before : layout;
  const displayedCells = showBefore && beforeEvaluation ? beforeEvaluation.cells : cells;
  const cameraView = displayedLayout.cameras.find(camera => camera.id === cameraViewId) ?? null;
  const floor3DCacheRef = useRef<globalThis.Map<string, { id: string; name: string; layout: Layout; people: Person[]; cells: Cell[] }> | null>(null);
  const allFloorsFor3D = useMemo(() => {
    const sourceFloors = showBefore && comparison?.beforeFloors ? comparison.beforeFloors : floors;
    const cache = floor3DCacheRef.current ?? (floor3DCacheRef.current = new globalThis.Map());
    const nextIds = new Set(sourceFloors.map((f) => f.id));
    cache.forEach((_, key) => {
      if (!nextIds.has(key)) cache.delete(key);
    });
    return sourceFloors.map((f, idx) => {
      const nextLayout = idx === activeFloorIndex ? displayedLayout : f.layout;
      const nextPeople = idx === activeFloorIndex ? people : f.people;
      const nextCells = idx === activeFloorIndex ? displayedCells : getCachedFloorEval(f.layout).cells;
      const prev = cache.get(f.id);
      if (prev && prev.name === f.name && prev.layout === nextLayout && prev.people === nextPeople && prev.cells === nextCells) {
        return prev;
      }
      const entry = { id: f.id, name: f.name, layout: nextLayout, people: nextPeople, cells: nextCells };
      cache.set(f.id, entry);
      return entry;
    });
  }, [showBefore, comparison, floors, activeFloorIndex, displayedLayout, people, displayedCells, getCachedFloorEval]);
  const prewarmEnabled = canPrewarmWebGL();
  const TOTAL_WARMUP_STEPS = 15;
  const [hasEntered3D, setHasEntered3D] = useState(false);
  const [threeBusy, setThreeBusy] = useState(false);
  const [threeNavMode, setThreeNavMode] = useState<'orbit' | 'walk' | 'freecam'>('orbit');
  const [warmupStep, setWarmupStep] = useState(() => (prewarmEnabled ? 0 : TOTAL_WARMUP_STEPS));
  const [settled3D, setSettled3D] = useState(() => ({ layout: displayedLayout, cells: displayedCells, people }));
  useEffect(() => {
    if (dimension === '3d') {
      setHasEntered3D(true);
      setSettled3D({ layout: displayedLayout, cells: displayedCells, people });
    }
  }, [dimension, displayedLayout, displayedCells, people]);
  useEffect(() => {
    if (!prewarmEnabled) return;
    if (dimension === '3d') {
      setSettled3D({ layout: displayedLayout, cells: displayedCells, people });
      return;
    }
    const timer = window.setTimeout(() => {
      setSettled3D({ layout: displayedLayout, cells: displayedCells, people });
    }, 1100);
    return () => window.clearTimeout(timer);
  }, [prewarmEnabled, dimension, displayedLayout, displayedCells, people]);
  useEffect(() => {
    if (!prewarmEnabled || warmupStep >= TOTAL_WARMUP_STEPS) return;
    const step = warmupStep + 1;
    // Gentle ~9.5s idle drip in 2.5D; accelerates smoothly to ~95ms/step if user enters 3D early
    const delayMs = dimension === '3d' ? 95 : (warmupStep === 0 ? 1100 : 600);
    let cancelled = false;
    const ric = (window as unknown as { requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number }).requestIdleCallback;
    const cic = (window as unknown as { cancelIdleCallback?: (id: number) => void }).cancelIdleCallback;
    let idleId: number | null = null;
    const runStep = () => {
      if (cancelled) return;
      if (step === 1) {
        void import('./components/three/Store3D');
      } else if (step >= 2 && step <= 7) {
        void import('./components/three/proceduralTextures').then((mod) => {
          if (!cancelled) mod.warmNextProceduralTexture(step - 2);
        });
      }
      setWarmupStep(cur => Math.max(cur, step));
    };
    const timerId = window.setTimeout(() => {
      if (cancelled) return;
      if (dimension !== '3d' && typeof ric === 'function') {
        idleId = ric(runStep, { timeout: 1200 });
      } else {
        runStep();
      }
    }, delayMs);
    return () => {
      cancelled = true;
      window.clearTimeout(timerId);
      if (idleId !== null && typeof cic === 'function') cic(idleId);
    };
  }, [prewarmEnabled, dimension, warmupStep]);
  const sceneWarmupStage = Math.max(0, Math.min(7, warmupStep - 8));
  const warmupProgress = Math.round((warmupStep / TOTAL_WARMUP_STEPS) * 100);
  const warmupActiveStep = warmupStep < 2 ? 0 : warmupStep < 8 ? 1 : warmupStep < 12 ? 2 : 3;
  const warmupLabel = warmupStep < 2
    ? 'Đang nạp mô hình 3D…'
    : warmupStep < 8
      ? 'Đang chuẩn bị vật liệu bề mặt…'
      : warmupStep < 12
        ? 'Đang dựng nội thất cửa hàng…'
        : warmupStep < 15
          ? 'Đang bày sản phẩm lên kệ…'
          : 'Đang hoàn thiện ánh sáng…';
  const mountWarm3D = warmupStep >= 8;
  const shouldRender3D = dimension === '3d' || hasEntered3D || (prewarmEnabled && mountWarm3D);
  useEffect(() => {
    if (sel?.kind === 'cam' && !displayedLayout.cameras.some(camera => camera.id === sel.id)) setSel(null);
    if (sel?.kind === 'obs' && !displayedLayout.obstacles.some(obstacle => obstacle.id === sel.id)) setSel(null);
    if (sel?.kind === 'person' && !people.some(person => person.id === sel.id)) setSel(null);
    if (cameraViewId && !displayedLayout.cameras.some(camera => camera.id === cameraViewId)) setCameraViewId(null);
  }, [people, displayedLayout.cameras, displayedLayout.obstacles, sel, cameraViewId]);
  const goStep = (next: Step) => {
    setStep(next); setShowBefore(false); setPlacing(null); setBrush(null); setTool('select'); setSel(null); setMeasure(null);
    setView(next === 'results' ? 'dori' : 'off');
    if (next === 'results') {
      if (floorsRef.current.length > 1) {
        setResultsTab('all');
        setFocusAllFloors(true);
      } else {
        setResultsTab(0);
      }
    }
  };
  const openCameraView = (id: string) => { setCameraViewId(id); select({ kind: 'cam', id }); };
  const openPlanEditor = () => {
    setDimension('plan');
    if (!isPlanning) {
      goStep('plan');
      if (!showBefore) select(sel);
    }
  };
  const toggleGroup = (next: PlanGroup) => {
    setGroup(group === next ? null : next);
    if (brush !== null) setBrush(null);
  };
  const selectedPreset = PRESETS.findIndex((preset) => preset.name === layout.name);
  const exportMenuRef = useRef<HTMLDetailsElement>(null);
  const closeExportMenu = () => exportMenuRef.current?.removeAttribute('open');
  const workflowSlide = useSlidingIndicator<HTMLElement>(step);
  const layerSlide = useSlidingIndicator<HTMLDivElement>(view);
  const dimSlide = useSlidingIndicator<HTMLDivElement>(dimension);
  const resultsFloorSlide = useSlidingIndicator<HTMLDivElement>(isPlanning || floors.length <= 1 ? null : resultsTab);
  return (
    <div className={`app${showTutorial ? ' is-tutorial-active' : ''}`}>
      <header className="app-header">
        <a className="skip-link" href="#studio-main">Bỏ qua đến không gian làm việc</a>
        <a className="brand-lockup" href="#" onClick={(event) => { event.preventDefault(); goStep('plan'); }} aria-label="OptiCam Studio, về mặt bằng">
          <span className="brand-mark"><OpticalApertureMark /></span>
          <span className="wordmark">OptiCam<span>STUDIO</span></span>
        </a>
        <span className="header-divider" />
        <div className="project-bar-group" data-tour="project-bar">
          <div className="project-picker"><span className="eyebrow">DỰ ÁN HIỆN TẠI</span>
            <button
              type="button"
              className="studio-select-trigger studio-select-trigger-header"
              aria-label="Chọn mặt bằng cửa hàng"
              onClick={() => setShowPresetPicker(true)}
              style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, width: '100%' }}
            >
              <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {selectedPreset < 0 ? layout.name || 'Mặt bằng tùy chỉnh' : PRESETS[selectedPreset].name}
              </span>
              <ChevronDown size={14} aria-hidden="true" />
            </button>
          </div>
          <button type="button" className="new-layout-btn" onClick={() => { setBuilderTourOnOpen(false); setShowCustomBuilder(true); }} title="Tự tạo mặt bằng mới & dựng tường bao" aria-label="Tự tạo layout mới">
            <FilePlus2 size={15} /><span>Tạo layout</span>
          </button>
        </div>
        <nav
          ref={workflowSlide.containerRef}
          className="workflow m-slide-host"
          data-slide-ready={workflowSlide.hasIndicator ? 'true' : undefined}
          aria-label="Quy trình thiết kế"
        >
          {workflowSlide.hasIndicator && (
            <span ref={workflowSlide.pillRef} className="m-slide-pill" style={workflowSlide.indicatorStyle} aria-hidden="true" />
          )}
          {STEPS.map(({ id, title, icon: Icon }) => <button key={id} data-slide-active={step === id ? 'true' : undefined} className={`workflow-step${step === id ? ' current' : ''}`} aria-current={step === id ? 'step' : undefined} onClick={() => { if (step !== id) goStep(id); }}>
            <Icon size={16} aria-hidden="true" /><strong>{title}</strong>
          </button>)}
        </nav>
        <div className="history-actions">
          <button onClick={undo} disabled={!undoReady} title="Hoàn tác (Ctrl+Z)" aria-label="Hoàn tác"><Undo2 size={17} /></button>
          <button onClick={redo} disabled={!redoReady} title="Làm lại (Ctrl+Y)" aria-label="Làm lại"><Redo2 size={17} /></button>
        </div>
        <div className="header-actions">
          <button type="button" onClick={() => setShowTutorial(true)} title="Hướng dẫn nhanh" aria-label="Hướng dẫn nhanh"><HelpCircle size={17} /></button>
          <details ref={exportMenuRef} className="export-menu"><summary aria-label="Xuất dự án"><Download size={15} /><span>Xuất dự án</span><ChevronDown size={13} /></summary>
            <div className="menu-popover">
              <button onClick={() => {
                closeExportMenu();
                download('opticam_layout.json', exportBundle({ ...layout, people }, score));
                setExportState('done-json');
                flash('Đã lưu dự án JSON ✓');
                setTimeout(() => setExportState(s => s === 'done-json' ? 'idle' : s), 1800);
              }}><FileJson size={14} /> {exportState === 'done-json' ? 'Đã lưu JSON ✓' : 'Lưu dự án JSON'}</button>
              <button disabled={exportState === 'png'} onClick={() => { closeExportMenu(); savePng().catch(() => { setExportState('idle'); flash('Không thể xuất ảnh PNG.', 'error'); }); }}><ImageDown size={14} /> {exportState === 'png' ? 'Đang xuất PNG…' : exportState === 'done-png' ? 'Đã tải PNG ✓' : 'Xuất bản vẽ PNG'}</button>
              <button disabled={exportState === 'bw'} onClick={() => { closeExportMenu(); saveFloorplanBw().catch(() => { setExportState('idle'); flash('Không thể xuất mặt bằng trắng đen.', 'error'); }); }}><Map size={14} /> {exportState === 'bw' ? 'Đang xuất mặt bằng…' : exportState === 'done-bw' ? 'Đã tải mặt bằng ✓' : 'Xuất mặt bằng trắng đen (CAD)'}</button>
              <button onClick={() => { closeExportMenu(); setBom(true); }}><Download size={14} /> Bảng thông số lắp đặt (CSV)</button>
              <label className="btn" onClick={() => closeExportMenu()}><FolderOpen size={14} /> Mở dự án JSON<input type="file" accept=".json" hidden onChange={openProject} /></label>
            </div>
          </details>
          {optimizing && <button onClick={() => optimizationController.current?.abort()}>Hủy</button>}
        </div>
      </header>
      <main id="studio-main" className={`planner${dimension === '3d' ? ' planner-3d' : ''}`}>
        <section className="workspace" aria-label="Không gian thiết kế">
          <div className="workspace-heading">
            <h1>{dimension === '3d' ? 'Không gian cửa hàng' : 'Mặt bằng cửa hàng'}</h1>
            <span className="drawing-id">
              {displayedLayout.widthM} × {displayedLayout.heightM} m · {floorArea(displayedLayout)} m²
              {floors.length > 1 ? ` · ${floors.length} tầng (${floors[activeFloorIndex]?.name ?? ''})` : ''}
            </span>
          </div>
          <div className="workspace-controls" data-tour="workspace-layers">
            <div
              ref={layerSlide.containerRef}
              className="layer-switch m-slide-host"
              data-slide-ready={layerSlide.hasIndicator ? 'true' : undefined}
              role="group"
              aria-label="Lớp phân tích"
            >
              {layerSlide.hasIndicator && (
                <span ref={layerSlide.pillRef} className="m-slide-pill" style={layerSlide.indicatorStyle} aria-hidden="true" />
              )}
              {(['off', 'dori', 'risk'] as ViewMode[]).map((mode) => <button key={mode} data-slide-active={view === mode ? 'true' : undefined} disabled={optimizing || threeBusy} className={view === mode ? 'on' : ''} aria-pressed={view === mode} onClick={() => setView(mode)}>
                {mode === 'off' ? <Map size={14} /> : mode === 'dori' ? <Layers size={14} /> : <ShieldCheck size={14} />}
                {{ off: 'Mặt bằng', dori: 'Chất lượng DORI', risk: 'Vùng ưu tiên' }[mode]}
              </button>)}
            </div>
            <div className="canvas-options">
              <div
                ref={dimSlide.containerRef}
                className="dimension-switch m-slide-host"
                data-slide-ready={dimSlide.hasIndicator ? 'true' : undefined}
                role="group"
                aria-label="Chế độ hiển thị"
              >
                {dimSlide.hasIndicator && (
                  <span ref={dimSlide.pillRef} className="m-slide-pill" style={dimSlide.indicatorStyle} aria-hidden="true" />
                )}
                <button data-slide-active={dimension === 'plan' ? 'true' : undefined} disabled={optimizing || threeBusy} className={dimension === 'plan' ? 'on' : ''} aria-pressed={dimension === 'plan'} onClick={() => setDimension('plan')}>2.5D</button>
                <button data-slide-active={dimension === '3d' ? 'true' : undefined} disabled={optimizing || threeBusy} className={dimension === '3d' ? 'on' : ''} aria-pressed={dimension === '3d'} onClick={() => { setDimension('3d'); setPlacing(null); setBrush(null); setTool('select'); setMeasure(null); }}>
                  3D{prewarmEnabled && warmupStep < TOTAL_WARMUP_STEPS && <span className="ready-dot" title="Đang nạp sẵn 3D trong nền…" aria-hidden="true" />}
                </button>
              </div>
              <button className={grid ? 'on' : ''} onClick={() => setGrid(!grid)} aria-pressed={grid} title={view === 'risk' ? 'Ranh giới mức ưu tiên' : 'Bật / tắt lưới'} aria-label="Bật tắt lưới"><Grid2X2 size={16} /></button>
              <button className={anchors ? 'on' : ''} onClick={() => setAnchors(!anchors)} aria-pressed={anchors} title="Điểm gắn camera trên tường" aria-label="Bật tắt điểm neo"><Crosshair size={16} /></button>
              {underlayUrl && <button className={showUnderlay ? 'on' : ''} onClick={() => setShowUnderlay(!showUnderlay)} aria-pressed={showUnderlay} title="Hiện / ẩn bản vẽ nền đối chiếu" aria-label="Hiện ẩn bản vẽ nền"><ImageDown size={16} /></button>}
            </div>
          </div>
          <div className="floor-switcher-bar" role="region" aria-label="Quản lý các tầng">
            <div className="floor-pills" role="tablist" aria-label="Chọn tầng">
              {floors.map((f, idx) => (
                <div key={f.id} className={`floor-pill-wrap${!focusAllFloors && idx === activeFloorIndex ? ' on' : ''}`}>
                  <button
                    type="button"
                    role="tab"
                    disabled={optimizing || threeBusy}
                    aria-selected={!focusAllFloors && idx === activeFloorIndex}
                    className={`floor-pill${!focusAllFloors && idx === activeFloorIndex ? ' on' : ''}`}
                    onClick={() => focusFloor(idx)}
                  >
                    <span>{f.name}</span>
                    <small>{f.layout.cameras.length} cam</small>
                  </button>
                  {floors.length > 1 && idx > 0 && (
                    <button
                      type="button"
                      className="floor-remove-btn"
                      disabled={optimizing || threeBusy}
                      aria-label={`Xóa ${f.name}`}
                      title={`Xóa ${f.name}`}
                      onClick={() => removeFloor(idx)}
                    >
                      ×
                    </button>
                  )}
                </div>
              ))}
              {floors.length > 1 && dimension === 'plan' && (
                <button
                  type="button"
                  disabled={optimizing}
                  className={`floor-pill floor-all-btn${focusAllFloors ? ' on' : ''}`}
                  aria-pressed={focusAllFloors}
                  title="Vừa khung toàn bộ các tầng trong 2.5D"
                  onClick={() => setFocusAllFloors((v) => !v)}
                >
                  Tất cả ({floors.length})
                </button>
              )}
            </div>
            <button
              type="button"
              className="floor-add-btn"
              disabled={optimizing || threeBusy || showBefore}
              title="Thêm tầng phía trên với cầu thang liên thông và nội thất tầng trên"
              onClick={addFloor}
            >
              <Plus size={13} /> Thêm tầng
            </button>
          </div>
          <div className="drawing-area">
            <div className="plan-viewport" hidden={dimension !== 'plan'}>
              <div className="plan-canvas-host">
                {dimension === 'plan' && isPlanning && !optHud && <nav className="tool-rail" data-tour="tool-rail" aria-label="Công cụ mặt bằng">
                  <button className={`rail-button${tool === 'select' && brush === null && !placing ? ' active' : ''}`} aria-pressed={tool === 'select' && brush === null && !placing} title="Chọn và kéo đối tượng" onClick={() => { setPlacing(null); setBrush(null); setTool('select'); }}><MousePointer2 size={18} /><small>Chọn</small></button>
                  <button className={`rail-button${placing?.type === 'shelf' && !placing.fixture ? ' active' : ''}`} disabled={showBefore} title="Đặt kệ hàng lên mặt bằng" onClick={() => startPlacing('shelf')}><Columns3 size={18} /><small>Kệ</small></button>
                  <button className={`rail-button${placing?.type === 'pos' ? ' active' : ''}`} disabled={showBefore} title="Đặt quầy POS lên mặt bằng" onClick={() => startPlacing('pos')}><Monitor size={18} /><small>POS</small></button>
                  <button className={`rail-button${placing?.type === 'entrance' ? ' active' : ''}`} disabled={showBefore} title="Đặt cửa ra vào lên tường" onClick={() => startPlacing('entrance')}><DoorOpen size={18} /><small>Cửa</small></button>
                  <button className={`rail-button${tool === 'wall' ? ' active' : ''}`} disabled={showBefore} aria-pressed={tool === 'wall'} aria-label="Tự dựng tường vách" title="Tự dựng tường / vách ngăn (W)" onClick={() => { setPlacing(null); setBrush(null); setMeasure(null); setTool(tool === 'wall' ? 'select' : 'wall'); }}><BrickWall size={18} /><small>Dựng vách</small></button>
                  <button className={`rail-button${tool === 'measure' ? ' active' : ''}`} aria-pressed={tool === 'measure'} title="Đo khoảng cách" onClick={() => { setPlacing(null); setTool(tool === 'measure' ? 'select' : 'measure'); setBrush(null); setMeasure(null); }}><Ruler size={18} /><small>Đo</small></button>
                  <button className="rail-button" title="Thêm camera (C)" aria-label="Thêm camera trên tường" onClick={addCamera}><CameraIcon size={18} /><small>Tường</small></button>
                  <button className="rail-button" title="Thêm camera trên trần" onClick={addCeilingCamera}><CameraIcon size={18} /><small>Trần</small></button>
                  <button className={`rail-button${tool === 'person' ? ' active' : ''}`} disabled={showBefore} aria-pressed={tool === 'person'} title="Đặt người kiểm tra DORI" onClick={() => { setPlacing(null); setTool(tool === 'person' ? 'select' : 'person'); setBrush(null); }}><UserRound size={18} /><small>Kiểm tra</small></button>
                  <button type="button" className="rail-button" disabled={showBefore} title="Đặt nhân viên thu ngân cạnh quầy POS" onClick={() => addPersonInFreeSpace('cashier')}><ShieldCheck size={18} /><small>Thu ngân</small></button>
                </nav>}
                <OptiCamCanvas hidden={dimension !== 'plan'} layout={displayedLayout} cells={displayedCells} view={view} tool={tool} brush={brush} selected={sel} people={people} riskFilter={riskFilter} focusCell={focusCell} readOnly={showBefore} optAnim={optAnim}
                  extraFloors={extraFloorViews} activeFloorMeta={activeFloorMeta} activeDoriHidden={doriRevealCount !== null && activeFloorIndex >= doriRevealCount} focusAllFloors={focusAllFloors} onFocusFloor={focusFloor}
                  placing={placing} onPlaceObstacle={placeObstacleAt} onCancelPlacing={() => setPlacing(null)}
                  onAutoPlace={() => { if (placing) addObs(placing.type, placing.fixture); }}
                  onRotatePlacing={(dir) => setPlacing((cur) => cur && cur.type !== 'entrance' ? { ...cur, angle: snapAngle(cur.angle + dir * 15) } : cur)}
                  onBuildWall={buildWallSegment} onCompletePolygon={completePolygon} onExitTool={() => setTool('select')}
                  underlayUrl={showUnderlay ? underlayUrl : null}
                  highlightedRoomId={hoveredRoomId ?? activeRoomId}
                  onRiskFilter={setRiskFilter} onAddPerson={addPerson} onPerson={updatePerson} onInvalidPerson={() => flash('Không thể đặt người sát tường hoặc chồng lên vật cản')} showGrid={grid} showAnchors={anchors} measure={measure} stageRef={stageRef} drawMsRef={drawMsRef}
                  onCamera={updateCamera} onObstacle={updateObstacle} onPaint={paint} onSelect={select} onRotate={rotate} onMeasure={setMeasure} />
                {optHud && (
                  <OptVisualizerHud
                    hud={optHud}
                    onSkip={() => { optSkipRef.current = true; }}
                    onCancel={() => optimizationController.current?.abort()}
                  />
                )}
                <SmoothLoadingOverlay hidden={Boolean(optHud)} onCancel={optimizing ? () => optimizationController.current?.abort() : undefined} />
              </div>
              {isPlanning && <CameraSchedule cameras={optAnim ? optAnim.cameras : displayedLayout.cameras} selected={sel} onSelect={select} />}
            </div>
            {shouldRender3D && <SceneBoundary onEditPlan={openPlanEditor} silent={dimension !== '3d'}><Suspense fallback={dimension === '3d' ? <SmoothProgressView className="three-loading" label={warmupLabel} pct={warmupProgress} steps={WARMUP_3D_STEPS} activeStep={warmupActiveStep} /> : null}>
              <Store3D hidden={dimension !== '3d'}
                warmupStage={prewarmEnabled ? sceneWarmupStage : 7}
                loadingProgress={prewarmEnabled && warmupStep < TOTAL_WARMUP_STEPS ? warmupProgress : floorSwitch3D?.pct}
                loadingLabel={prewarmEnabled && warmupStep < TOTAL_WARMUP_STEPS ? warmupLabel : floorSwitch3D?.label}
                loadingSteps={prewarmEnabled && warmupStep < TOTAL_WARMUP_STEPS ? WARMUP_3D_STEPS : floorSwitch3D ? FLOOR_SWITCH_3D_STEPS : undefined}
                loadingActiveStep={prewarmEnabled && warmupStep < TOTAL_WARMUP_STEPS ? warmupActiveStep : floorSwitch3D?.activeStep}
                optimizing={optimizing}
                onBusyChange={setThreeBusy}
                onNavigationModeChange={setThreeNavMode}
                layout={dimension === '3d' ? displayedLayout : settled3D.layout}
                cells={dimension === '3d' ? displayedCells : settled3D.cells}
                allFloors={dimension === '3d' ? allFloorsFor3D : undefined}
                floorIndex={activeFloorIndex}
                totalFloors={floors.length}
                onChangeFloor={focusFloor}
                view={view} selected={sel}
                people={dimension === '3d' ? people : settled3D.people}
                showGrid={grid} showAnchors={anchors} riskFilter={riskFilter} focusCell={focusCell} cameraView={cameraView}
                readOnly={showBefore} onMoveObstacle={moveObstacle3D} onMovePerson={updatePerson} onAddObstacle={isPlanning ? addObs : undefined} onAddPerson={isPlanning ? () => addPersonInFreeSpace('shopper') : undefined} onAddCashier={isPlanning ? () => addPersonInFreeSpace('cashier') : undefined} onAddCamera={isPlanning ? addCameraAt : undefined} onMoveCamera={moveCamera3D}
                onRotateSelected={() => rotate(1)} onDeleteSelected={deleteSelected}
                onSelect={select} onCameraView={openCameraView} onOverview={() => setCameraViewId(null)} onEditPlan={openPlanEditor} />
            </Suspense></SceneBoundary>}
            {comparison && !isPlanning && <div className="comparison-switch" role="group" aria-label="So sánh trước và sau tối ưu">
              <button className={showBefore ? 'on' : ''} aria-pressed={showBefore} onClick={() => { setShowBefore(true); setSel(null); setTool('select'); setBrush(null); }}>Trước tối ưu</button>
              <button className={!showBefore ? 'on' : ''} aria-pressed={!showBefore} onClick={() => setShowBefore(false)}>Sau tối ưu</button>
              <button type="button" disabled={!undoReady} onClick={() => { undo(); setShowBefore(false); }} title="Hoàn tác tối ưu"><Undo2 size={12} /> Hoàn tác</button>
            </div>}
          </div>
          <div className="drawing-caption">
            <div className="legend">{view === 'dori' ? (['identification', 'recognition', 'observation', 'detection', 'blind'] as const).map((key) => <span key={key}><i style={{ background: DORI_COLOR[key] }} />{{ identification: 'Nhận dạng ≥250', recognition: 'Nhận biết ≥125', observation: 'Quan sát ≥62,5', detection: 'Phát hiện ≥25', blind: 'Dưới 25 PPM' }[key]}</span>) : null}</div>
            <span className="drawing-scale">1 ô = {displayedLayout.gridM} m</span>
          </div>
          <div className="canvas-footer"><span>{dimension === 'plan' ? 'Kéo nền để di chuyển · Cuộn để thu phóng' : 'Xoay để quan sát · Chọn Di chuyển để bố trí vật thể'}</span>{sel && <span>Đang chọn {sel.id}</span>}</div>
        </section>
        <aside className="inspector-column" aria-labelledby="sidebar-title">
          <div className="context-heading"><h2 id="sidebar-title">{isPlanning ? 'Thiết lập mặt bằng' : 'Kết quả'}</h2></div>
          <div className="sidebar-body">
            <div key={step} className="sidebar-stage">
            {isPlanning ? <>
              <PlanSection id="room" title="Kích thước" icon={Ruler} expanded={group === 'room'} disableAnimation={showTutorial} onToggle={() => toggleGroup('room')}>
                <PlanningSettings layout={layout} disabled={optimizing || (dimension === '3d' && Boolean(cameraView))}
                  onRoom={setRoom} onSwapRoom={swapRoom90} onOpenCustomBuilder={() => setShowCustomBuilder(true)}
                  onGrid={setGridSize} onScale={pixelsPerMeter => patch({ pixelsPerMeter })} onCeilingHeight={setCeilingHeight} />
              </PlanSection>
              <PlanSection id="furniture" title="Nội thất" icon={Box} expanded={group === 'furniture'} disableAnimation={showTutorial} onToggle={() => toggleGroup('furniture')}>
                {group === 'furniture' && (dimension === 'plan'
                  ? <Inspector mode="room" layout={layout} sel={sel} onSelect={select} onObs={editObstacle} onCam={editCamera}
                      activeRoomId={activeRoomId} onSelectRoom={setActiveRoomId} onHoverRoom={setHoveredRoomId} onRoomsChange={updateRooms} />
                  : <SceneInspector mode="room" layout={layout} selected={sel} people={people} onSelect={select} onEdit={openPlanEditor}
                      readOnly={Boolean(cameraView)} onRotateSelected={() => rotate(1)} onDeleteSelected={deleteSelected} />)}
                {dimension === 'plan' && (
                  <details className="accordion-card fixture-catalog" data-tour="fixture-catalog">
                    <summary className="accordion-summary">
                      <span className="accordion-title-with-icon"><Box size={14} /> Thư viện nội thất</span>
                      <span className="accordion-pill">{FURNITURE_CATALOG.length} loại</span>
                      <ChevronRight size={14} className="accordion-chevron" aria-hidden="true" />
                    </summary>
                    <div className="accordion-body fixture-catalog-body">
                      <div className="fixture-group-tabs" role="tablist" aria-label="Nhóm nội thất">
                        <button type="button" role="tab" aria-selected={catalogGroup === 'all'} className={`fixture-group-tab${catalogGroup === 'all' ? ' active' : ''}`} onClick={() => setCatalogGroup('all')}>
                          Tất cả
                        </button>
                        {(['display', 'cold', 'service', 'structure'] as FixtureGroup[]).map((groupKey) => (
                          <button
                            key={groupKey}
                            type="button"
                            role="tab"
                            aria-selected={catalogGroup === groupKey}
                            className={`fixture-group-tab${catalogGroup === groupKey ? ' active' : ''}`}
                            onClick={() => setCatalogGroup(groupKey)}
                          >
                            {{ display: 'Kệ bày', cold: 'Lạnh/Khóa', service: 'Quầy', structure: 'Kết cấu' }[groupKey]}
                          </button>
                        ))}
                      </div>
                      <div key={catalogGroup} className="fixture-catalog-grid">
                        {FURNITURE_CATALOG.filter((item) => catalogGroup === 'all' || item.group === catalogGroup).map((item) => {
                          const active = placing?.type === item.type && placing?.fixture === item.fixture;
                          const spec = item.fixture ? FIXTURE_SPECS[item.fixture] : null;
                          const dims = spec
                            ? `${spec.w}×${spec.h}m`
                            : item.type === 'pos'
                              ? '2.0×1.0m'
                              : '1.5×0.2m';
                          return (
                            <button
                              key={item.key}
                              type="button"
                              className={`fixture-card-btn${active ? ' on' : ''}`}
                              onClick={() => startPlacing(item.type, item.fixture)}
                              title={`Nhấp để chọn đặt ${item.label} (${dims})`}
                            >
                              <span className="fixture-card-top">
                                <Plus size={12} className="fixture-card-plus" />
                                <strong>{item.label}</strong>
                              </span>
                              <span className="fixture-card-meta">
                                <span>{dims}</span>
                                {spec?.defaultRiskCategory === 'high' && <em className="fixture-badge-risk">CRAVED cao</em>}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  </details>
                )}
              </PlanSection>
              <PlanSection id="priority" title="Vùng ưu tiên" icon={ShieldCheck} expanded={group === 'priority'} disableAnimation={showTutorial} onToggle={() => toggleGroup('priority')}>
                <PrioritySpectrumGraphic activeBrush={brush} strokeCount={layout.riskStrokes.length} />
                <section className="panel priority-editor">
                  <h3>Cọ vùng ưu tiên</h3>
                  <div className="brush-options">
                    {([5, 3, 1] as Weight[]).map(weight => <button key={weight} disabled={layout.riskStrokes.length >= 50000}
                      className={brush === weight ? 'on' : ''} aria-pressed={brush === weight}
                      onClick={() => { setDimension('plan'); setBrush(brush === weight ? null : weight); setTool('select'); setView('risk'); }}>
                      <i className={`risk-dot risk-${weight}`} />{weight === 5 ? 'Cao' : weight === 3 ? 'Vừa' : 'Thấp'}
                    </button>)}
                  </div>
                  <button className="text-button" disabled={!layout.riskStrokes.length && !Object.keys(layout.risk).length}
                    onClick={() => setPendingConfirm({
                      title: 'Xóa toàn bộ vùng ưu tiên?',
                      body: 'Tất cả nét cọ ưu tiên bạn đã tô thủ công trên mặt bằng sẽ bị xóa.',
                      confirmLabel: 'Xóa vùng đã tô',
                      danger: true,
                      onConfirm: () => { patch({ risk: {}, riskStrokes: [] }); setBrush(null); },
                    })}>
                    <Eraser size={14} /> Xóa vùng đã tô
                  </button>
                </section>
                {group === 'priority' && <Inspector mode="risk" layout={layout} sel={sel} onSelect={select} onObs={editObstacle} onCam={editCamera}
                  activeRoomId={activeRoomId} onSelectRoom={setActiveRoomId} onHoverRoom={setHoveredRoomId} onRoomsChange={updateRooms} />}
              </PlanSection>
              <PlanSection id="camera" title="Camera và tối ưu" icon={CameraIcon} expanded={group === 'camera'} disableAnimation={showTutorial} onToggle={() => toggleGroup('camera')}>
                <CameraCountOptimizer key={floors[0]?.layout.name ?? layout.name} count={cameraBudget} mounts={layout.optimization?.mounts ?? 'mixed'} dualHeight={true}
                  handTarget={layout.optimization?.handTarget ?? 80}
                  onCountChange={setCameraBudget} onOptimize={autoOptimize} onMinimize={minimizeCameras}
                  floorAllocations={floorAllocations}
                  onFloorBudgetChange={handleFloorBudgetChange}
                  onResetFloorBudgets={() => setFloorBudgetOverrides({})}
                  redPct={score.red} yellowPct={score.yellow} handPct={score.handCoverage} currentCams={layout.cameras.length}
                  areaM2={floorArea(layout)} widthM={layout.widthM} heightM={layout.heightM}
                  onInvalid={() => { setGroup('camera'); setBrush(null); }} disabled={optimizing}
                  onMounts={mounts => patch({ optimization: { algorithm: layout.optimization?.algorithm ?? 'kpi_hybrid', mounts, dualHeight: true } })}
                  onDualHeight={() => patch({ optimization: { algorithm: layout.optimization?.algorithm ?? 'kpi_hybrid', mounts: layout.optimization?.mounts ?? 'mixed', dualHeight: true } })} />
                <BatchCameraSettings
                  spec={defaultCamSpec}
                  cameraCount={layout.cameras.length}
                  disabled={optimizing || showBefore}
                  onChangeSpec={setDefaultCamSpec}
                  onApplyAll={applySpecToAllCameras}
                />
                {group === 'camera' && (dimension === 'plan'
                  ? <Inspector mode="camera" layout={layout} sel={sel} onSelect={select} onObs={editObstacle} onCam={editCamera}
                      onViewCamera3D={(camId) => { openCameraView(camId); setDimension('3d'); setPlacing(null); setBrush(null); setTool('select'); }} />
                  : <SceneInspector mode="camera" layout={layout} selected={sel} people={people} onSelect={select} onEdit={openPlanEditor}
                      readOnly={Boolean(cameraView)} onRotateSelected={() => rotate(1)} onDeleteSelected={deleteSelected} onCameraPatch={editCamera} />)}
              </PlanSection>
              {dimension === 'plan' && sel && group !== 'priority' && <div className="selection-actions">
                <button onClick={() => rotate(1)} disabled={sel.kind === 'person'}><RotateCw size={14} /> Xoay 15°</button>
                <button onClick={deleteSelected}><Trash2 size={14} /> Xóa</button>
              </div>}
              {group === null && (
                <OpticalPipelineCard
                  variant="overview"
                  areaM2={floorArea(displayedLayout)}
                  widthM={displayedLayout.widthM}
                  heightM={displayedLayout.heightM}
                  cameraCount={displayedLayout.cameras.length}
                  highRiskCount={riskMetrics.highTotal}
                  redPct={score.red}
                  yellowPct={score.yellow}
                  handPct={score.handCoverage}
                  onJumpSection={(nextGroup) => setGroup(nextGroup)}
                  onOpenResults={() => goStep('results')}
                />
              )}
            </> : (() => {
              const isMultiFloor = floors.length > 1;
              const isCombinedResults = isMultiFloor && resultsTab === 'all';
              const activeResultSummary = typeof resultsTab === 'number' ? allFloorSummaries[resultsTab] : undefined;
              const shownResultsScore = isCombinedResults ? combinedFloorScore : (activeResultSummary?.score ?? score);
              const shownResultsManual = isCombinedResults ? combinedManualScore : (activeResultSummary?.manual ?? manual);
              const shownResultsRisk = isCombinedResults ? combinedFloorRisk : (activeResultSummary?.risk ?? riskMetrics);
              const shownBeforeScore = isCombinedResults ? comparison?.beforeCombined : comparison?.score;
              const targetUncoveredFloor = isCombinedResults ? combinedFloorRisk.firstUncoveredFloorIndex : activeFloorIndex;
              const jumpToUncoveredHigh = () => {
                if (!shownResultsRisk.firstUncovered) return;
                setShowBefore(false);
                setView('risk');
                setRiskFilter('high');
                setCameraViewId(null);
                if (isMultiFloor && targetUncoveredFloor !== null) {
                  setResultsTab(targetUncoveredFloor);
                  if (targetUncoveredFloor !== activeFloorIndex) focusFloor(targetUncoveredFloor);
                  else setFocusAllFloors(false);
                }
                const targetCell = { ...shownResultsRisk.firstUncovered };
                window.setTimeout(() => setFocusCell(targetCell), 0);
              };
              return <>
                {isMultiFloor && (
                  <div
                    ref={resultsFloorSlide.containerRef}
                    className="results-floor-tabs m-slide-host"
                    data-slide-ready={resultsFloorSlide.hasIndicator ? 'true' : undefined}
                    role="tablist"
                    aria-label="Đánh giá theo tầng"
                  >
                    {resultsFloorSlide.hasIndicator && (
                      <span ref={resultsFloorSlide.pillRef} className="m-slide-pill" style={resultsFloorSlide.indicatorStyle} aria-hidden="true" />
                    )}
                    <button
                      type="button"
                      role="tab"
                      data-slide-active={resultsTab === 'all' ? 'true' : undefined}
                      aria-selected={resultsTab === 'all'}
                      className={`results-floor-tab${resultsTab === 'all' ? ' active' : ''}`}
                      onClick={() => {
                        setResultsTab('all');
                        setShowBefore(false);
                        setFocusAllFloors(true);
                      }}
                    >
                      Tổng hợp ({floors.length} tầng)
                    </button>
                    {floors.map((f, idx) => (
                      <button
                        key={f.id}
                        type="button"
                        role="tab"
                        data-slide-active={resultsTab === idx ? 'true' : undefined}
                        aria-selected={resultsTab === idx}
                        className={`results-floor-tab${resultsTab === idx ? ' active' : ''}`}
                        onClick={() => focusFloor(idx)}
                      >
                        {f.name}
                      </button>
                    ))}
                  </div>
                )}
                <Scorecard
                  d={{
                    manual: shownResultsManual,
                    live: shownResultsScore,
                    unweighted: isCombinedResults ? null : unweighted,
                    solveMs,
                    renderMs,
                    heatMs: drawMsRef.current,
                    before: shownBeforeScore,
                  }}
                  preview={showBefore ? shownBeforeScore : undefined}
                  view="dori"
                  riskMetrics={shownResultsRisk}
                  dualHeight={Boolean(layout.optimization?.dualHeight)}
                  handTarget={layout.optimization?.handTarget ?? 80}
                  onFocusHighUncovered={jumpToUncoveredHigh}
                />
                {isCombinedResults && (
                  <section className="panel results-floor-summary" aria-label="Chi tiết từng tầng">
                    <h3>Tổng quan từng tầng</h3>
                    <div className="results-floor-list">
                      {allFloorSummaries.map((f) => (
                        <button
                          key={f.id}
                          type="button"
                          className="results-floor-row"
                          onClick={() => focusFloor(f.floorIndex)}
                          title={`Xem đánh giá riêng ${f.name}`}
                        >
                          <span className="results-floor-name">
                            <strong>{f.name}</strong>
                            <small>{f.score.cams} cam</small>
                          </span>
                          <span className="results-floor-metrics">
                            <span className={f.score.red >= 95 ? 'ok' : 'warn'}>Đỏ {f.score.red}%</span>
                            <span>Vàng {f.score.yellow}%</span>
                            {f.score.handCoverage !== undefined && <span>Tay {f.score.handCoverage}%</span>}
                          </span>
                        </button>
                      ))}
                    </div>
                  </section>
                )}
                <section className="panel result-actions">
                  <h3>Độ phủ vùng ưu tiên cao</h3>
                  <p>{shownResultsRisk.uncoveredHigh
                    ? `${shownResultsRisk.uncoveredHigh} ô chưa có camera quan sát.`
                    : shownResultsRisk.highTotal ? 'Camera đã phủ toàn bộ vùng ưu tiên cao.' : 'Chưa có vùng ưu tiên cao trên mặt bằng.'}</p>
                  {shownResultsRisk.firstUncovered && <button onClick={jumpToUncoveredHigh}><Crosshair size={15} /> Xem vùng chưa phủ</button>}
                  {!isCombinedResults && <button onClick={runUnweighted} disabled={optimizing}>So sánh không trọng số</button>}
                </section>
              </>;
            })()}
            </div>
          </div>
          <div className="sidebar-footer">
            {isPlanning
              ? <button type="button" className="primary" disabled={optimizing} onClick={minimizeCameras} title="Tìm số camera tối thiểu đạt KPI Đỏ ≥ 95%, Vàng ≥ 80%">
                  {optimizing ? <span className="spinner" /> : <Target size={14} />} {optimizing ? 'Đang tối ưu…' : 'Tối ưu phương án'}
                </button>
              : <button onClick={() => goStep('plan')}><ArrowLeft size={16} /> Chỉnh sửa mặt bằng</button>}
          </div>
        </aside>
      </main>
      <footer className="studio-status">
        <span className="status-telemetry-pill">
          <FooterSignalWave live={!showBefore} /> {showBefore ? 'Trước tối ưu' : 'Phân tích trực tiếp'}
        </span>
        <span className="status-shortcuts">{isPlanning && <><kbd>O</kbd> tối ưu </>}<kbd>G</kbd> lưới <kbd>Esc</kbd> bỏ chọn</span>
      </footer>
      {bom && <BomModal layout={layout} score={score} onClose={closeBom} />}
      {showTutorial && (
        <TutorialModal
          onClose={closeTutorial}
          onFocusStep={handleTutorialFocus}
          onOpenCustomBuilder={(dontShow) => {
            closeTutorial(dontShow);
            setBuilderTourOnOpen(true);
            setShowCustomBuilder(true);
          }}
          onActivateWallTool={(dontShow) => {
            closeTutorial(dontShow);
            setDimension('plan');
            setPlacing(null);
            setBrush(null);
            setTool('wall');
            flash('Đã bật công cụ Dựng vách (W). Chấm 2 điểm trên sơ đồ để dựng tường.');
          }}
        />
      )}
      {showCustomBuilder && (
        <CustomLayoutModal
          initialShowTour={builderTourOnOpen}
          draft={builderDraft}
          onSaveDraft={setBuilderDraft}
          onCancel={() => { setShowCustomBuilder(false); setBuilderTourOnOpen(false); }}
          onStartPolygonDraw={(seed) => { setBuilderTourOnOpen(false); startPolygonDraw(seed); }}
          onCreate={(built) => {
            setShowCustomBuilder(false);
            setBuilderTourOnOpen(false);
            loadLayout({ ...built.layout, people: built.people }, true, built.underlayDataUrl ?? null);
          }}
        />
      )}
      <PresetPickerModal
        open={showPresetPicker}
        presets={PRESETS}
        selectedIndex={selectedPreset}
        activeFloorCount={floors.length}
        onSelect={(index) => {
          const preset = PRESETS[index];
          if (preset) loadLayout(withManualCams(preset), true);
        }}
        onClose={() => setShowPresetPicker(false)}
      />
      {pendingLayout && (
        <div className="modal" role="dialog" aria-modal="true" aria-labelledby="layout-confirm-title" onClick={(event) => { if (event.target === event.currentTarget) setPendingLayout(null); }}>
          <div className="modal-box confirm-modal">
            <h2 id="layout-confirm-title">Thay đổi mặt bằng cửa hàng?</h2>
            <p className="confirm-body">Các thay đổi chưa xuất trên mặt bằng <strong>{layout.name}</strong> sẽ bị mất khi chuyển sang <strong>{pendingLayout.layout.name}</strong>.</p>
            <div className="confirm-actions">
              <button type="button" onClick={() => setPendingLayout(null)}>Hủy</button>
              <button type="button" className="primary" onClick={() => { const next = pendingLayout; setPendingLayout(null); applyLayout(next.layout, next.goPlan, next.underlayDataUrl); }}>Đổi mặt bằng</button>
            </div>
          </div>
        </div>
      )}
      {pendingConfirm && (
        <div className="modal" role="dialog" aria-modal="true" aria-labelledby="action-confirm-title" onClick={(event) => { if (event.target === event.currentTarget) setPendingConfirm(null); }}>
          <div className="modal-box confirm-modal">
            <h2 id="action-confirm-title">{pendingConfirm.title}</h2>
            <p className="confirm-body">{pendingConfirm.body}</p>
            <div className="confirm-actions">
              <button type="button" onClick={() => setPendingConfirm(null)}>Hủy</button>
              <button
                type="button"
                className={pendingConfirm.danger ? 'danger-btn' : 'primary'}
                onClick={() => { const action = pendingConfirm; setPendingConfirm(null); action.onConfirm(); }}
              >
                {pendingConfirm.confirmLabel}
              </button>
            </div>
          </div>
        </div>
      )}
      {recoverableDraft && (
        <div className="draft-banner" role="status">
          <span>Phát hiện bản nháp <strong>{recoverableDraft.name}</strong> chưa lưu từ phiên trước.</span>
          <button type="button" className="primary" onClick={() => {
            const restored = recoverableDraft;
            setRecoverableDraft(null);
            applyLayout(restored, true, null);
            flash(`Đã khôi phục bản nháp ${restored.name}`);
          }}>Khôi phục</button>
          <button type="button" onClick={() => {
            setRecoverableDraft(null);
            try { window.localStorage.removeItem(DRAFT_STORAGE_KEY); } catch { /* noop */ }
          }}>Bỏ qua</button>
        </div>
      )}
      {msg && !optimizing && (
        <div className={`toast${messageTone === 'error' ? ' toast-error' : ''}`} role="status" aria-live="polite">
          <div className="toast-row">
            <span>{msg}</span>
          </div>
        </div>
      )}
    </div>
  );
}
