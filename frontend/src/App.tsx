import { floorArea, validateFloorPolygon } from './core/footprint';
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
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
import { OptiCamCanvas } from './components/canvas/OptiCamCanvas';
import { DORI_COLOR, PAD, priorityBand, type PriorityBand, type Segment, type Selection, type Tool, type ViewMode } from './components/canvas/shared';
import { Inspector } from './components/Inspector';
import { BomModal } from './components/BomModal';
import { PresetPickerModal } from './components/PresetPickerModal';
import { SmoothLoadingOverlay, SmoothProgressView, publishLoadingSlot } from './components/SmoothLoadingOverlay';
import { Scorecard, type RiskMetrics } from './components/Scorecard';
import { PRESETS, withManualCams } from './data/presets';
import { buildZones, evaluate, RISK_DEFAULTS, SHELF_RISK_PROFILES } from './core/optics';
import { makeCamera, manualFourCorners } from './core/optimizer';
import { solveLocally } from './core/localSolver';
import { evaluateInWorker } from './core/asyncEval';
import { requestOptimize } from './core/api';
import { addObstacle, buildCustomLayout, makePlacementDraft, moveObstacle, removeObstacle, resizeObstacle, resizeRoom, rotateLayout90, rotateObstacle, type PlacementDraft } from './core/editor';
import { exportBundle, download, parseBundle } from './core/io';
import { snapAngle, wallAnchors, type Pt } from './core/geometry';
import { canPlacePerson, MAX_PEOPLE } from './core/person';
import { SceneInspector } from './components/three/SceneInspector';
import { SceneBoundary } from './components/three/SceneBoundary';
import { CameraSchedule } from './components/CameraSchedule';
import { cameraNumber, cameraMount, ceilingHeightFor, normalizeCameraPlacement } from './core/camera';
import { canPlaceCeilingCamera, ceilingInsertionPoint, placeEditedCamera } from './core/cameraEditing';
import { PlanningSettings } from './components/PlanningSettings';
import { CAMERA_OPTIMIZATION_FORM, CameraCountOptimizer } from './components/CameraCountOptimizer';
import { BatchCameraSettings, type DefaultCameraSpec } from './components/BatchCameraSettings';
import type { Camera, Fixture, Layout, Obstacle, ObsType, Person, RiskStroke, RoomZone, Score, ShelfRiskCategory, Weight } from './types';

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
type Step = typeof STEPS[number]['id'];
type PlanGroup = 'room' | 'furniture' | 'priority' | 'camera';

function PlanSection({ id, title, icon: Icon, expanded, disableAnimation = false, onToggle, children }: {
  id: PlanGroup; title: string; icon: typeof Map; expanded: boolean; disableAnimation?: boolean; onToggle: () => void; children: ReactNode;
}) {
  const prevExpanded = useRef(expanded);
  const collapseRef = useRef<HTMLDivElement>(null);
  const [collapsing, setCollapsing] = useState(false);
  const [bounceKind, setBounceKind] = useState<'close' | 'open' | null>(null);

  useEffect(() => {
    if (import.meta.env.MODE === 'test' || disableAnimation) {
      prevExpanded.current = expanded;
      setCollapsing(false);
      setBounceKind(null);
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
    let bounceTimer = 0;
    if (expanded) {
      setCollapsing(false);
      setBounceKind(null);
      el.style.overflow = 'hidden';
      el.style.height = '0px';
      el.style.opacity = '0';
      el.style.transform = 'translateY(-6px)';
      void el.offsetHeight;
      el.style.transition = 'height 210ms var(--ease-out), opacity 180ms var(--ease-out), transform 210ms var(--ease-out)';
      el.style.height = `${el.scrollHeight}px`;
      el.style.opacity = '1';
      el.style.transform = 'translateY(0)';
      timer = window.setTimeout(() => {
        el.style.height = '';
        el.style.opacity = '';
        el.style.transform = '';
        el.style.overflow = '';
        el.style.transition = '';
        setBounceKind('open');
        bounceTimer = window.setTimeout(() => setBounceKind(null), 300);
      }, 215);
    } else {
      setCollapsing(true);
      setBounceKind(null);
      el.style.overflow = 'hidden';
      el.style.height = `${el.scrollHeight}px`;
      el.style.opacity = '1';
      el.style.transform = 'translateY(0)';
      void el.offsetHeight;
      el.style.transition = 'height 200ms var(--ease-out), opacity 160ms var(--ease-out), transform 200ms var(--ease-out)';
      el.style.height = '0px';
      el.style.opacity = '0';
      el.style.transform = 'translateY(-6px)';
      timer = window.setTimeout(() => {
        el.style.height = '';
        el.style.opacity = '';
        el.style.transform = '';
        el.style.overflow = '';
        el.style.transition = '';
        setCollapsing(false);
        setBounceKind('close');
        bounceTimer = window.setTimeout(() => setBounceKind(null), 300);
      }, 205);
    }
    return () => {
      window.clearTimeout(timer);
      if (bounceTimer) window.clearTimeout(bounceTimer);
    };
  }, [expanded, disableAnimation]);

  const showBody = expanded || collapsing;
  return <section className={`sidebar-group${bounceKind === 'close' ? ' is-bouncing' : bounceKind === 'open' ? ' is-bouncing-open' : ''}`}>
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
  const [comparison, setComparison] = useState<{ before: Layout; after: Layout; score: Score } | null>(null);
  const [showBefore, setShowBefore] = useState(false);
  const [brush, setBrush] = useState<Weight | null>(null);
  const [riskFilter, setRiskFilter] = useState<PriorityBand | null>(null);
  const [focusCell, setFocusCell] = useState<{ r: number; c: number } | null>(null);
  const [sel, setSel] = useState<Selection>(null);
  const [people, setPeople] = useState<Person[]>(() => structuredClone(PRESETS[0].people ?? []));
  const [grid, setGrid] = useState(true), [anchors, setAnchors] = useState(false), [bom, setBom] = useState(false);
  const [defaultCamSpec, setDefaultCamSpec] = useState<DefaultCameraSpec>({ res: 2560, fov: 85, range: 12, model: 'OptiCam IP 4MP 1440p' });
  const [catalogGroup, setCatalogGroup] = useState<'all' | FixtureGroup>('all');
  const [showCustomBuilder, setShowCustomBuilder] = useState(false);
  const [showPresetPicker, setShowPresetPicker] = useState(false);
  const [builderDraft, setBuilderDraft] = useState<CustomBuilderDraft | null>(null);
  const [builderTourOnOpen, setBuilderTourOnOpen] = useState(false);
  const [exportState, setExportState] = useState<'idle' | 'png' | 'done-png' | 'done-json'>('idle');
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
  const [pendingLayout, setPendingLayout] = useState<{ layout: Layout; goPlan: boolean } | null>(null);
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
  const layoutRef = useRef(layout);
  layoutRef.current = layout;
  const [optimizing, setOptimizing] = useState(false);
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
    if (isHeavyEval) return null;
    const z = buildZones(layout);
    const ev = evaluate(layout, z);
    const m = evaluate({ ...layout, cameras: manualFourCorners(layout) }, z).score;
    return { zones: z, cells: ev.cells, score: ev.score, manual: m };
  }, [isHeavyEval, layout]);

  useEffect(() => {
    if (!isHeavyEval) {
      publishLoadingSlot('eval', null);
      return;
    }
    let cancelled = false;
    const slowTimer = window.setTimeout(() => {
      if (!cancelled) publishLoadingSlot('eval', { label: 'Đang phân tích lưới & vùng phủ…', pct: 48 });
    }, 60);
    evaluateInWorker(layout)
      .then((res) => {
        if (cancelled) return;
        window.clearTimeout(slowTimer);
        publishLoadingSlot('eval', null);
        setWorkerEval({ key: layout, zones: res.zones, cells: res.cells, score: res.score, manual: res.manual });
        if (pendingOptRevealRef.current === layout) {
          publishLoadingSlot('opt', { label: 'Đang hiển thị kết quả DORI…', pct: 85 });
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
  const applyLayout = (l: Layout, goPlan = false) => {
    const commit = () => {
      const next = withDualHeight(l);
      optimizationController.current?.abort();
      setBrush(null); setTool('select'); setMeasure(null); setRiskFilter(null); setFocusCell(null);
      setCameraViewId(null); setActiveRoomId(null); setHoveredRoomId(null);
      const nextPeople = structuredClone(next.people ?? []);
      resetHistory(next, nextPeople); setLayout(next); setPeople(nextPeople); setSel(null); setUnweighted(null); setSolveMs(0); setCameraBudget(next.cameras.length || 3);
      if (goPlan) goStep('plan');
    };
    const isHeavy = (l.widthM / l.gridM) * (l.heightM / l.gridM) > 2000 || l.obstacles.length > 40 || l.cameras.length > 25;
    if (!isHeavy || import.meta.env.MODE === 'test') {
      commit();
      return;
    }
    publishLoadingSlot('switch', { label: 'Đang nạp mặt bằng lớn…', pct: 18 });
    window.setTimeout(() => {
      try {
        commit();
      } finally {
        window.setTimeout(() => publishLoadingSlot('switch', null), 60);
      }
    }, 24);
  };
  const loadLayout = (l: Layout, goPlan = false) => {
    setPendingLayout({ layout: l, goPlan });
    return false;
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
    applyLayout(blank.layout, true);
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
      details.classList.remove('is-bouncing', 'is-bouncing-open');

      if (details.open) {
        details.classList.add('is-collapsing');
        const h = body.scrollHeight;
        body.style.overflow = 'hidden';
        body.style.boxSizing = 'border-box';
        body.style.height = `${h}px`;
        body.style.opacity = '1';
        body.style.transform = 'translateY(0)';
        void body.offsetHeight;
        body.style.transition = 'height 200ms var(--ease-out), opacity 160ms var(--ease-out), transform 200ms var(--ease-out), padding-top 200ms var(--ease-out), padding-bottom 200ms var(--ease-out)';
        body.style.height = '0px';
        body.style.paddingTop = '0px';
        body.style.paddingBottom = '0px';
        body.style.opacity = '0';
        body.style.transform = 'translateY(-6px)';
        window.setTimeout(() => {
          details.classList.remove('is-collapsing');
          details.open = false;
          body.style.cssText = '';
          delete details.dataset.animating;
          details.classList.add('is-bouncing');
          window.setTimeout(() => details.classList.remove('is-bouncing'), 300);
        }, 205);
      } else {
        details.open = true;
        const targetH = body.scrollHeight;
        body.style.overflow = 'hidden';
        body.style.boxSizing = 'border-box';
        body.style.height = '0px';
        body.style.paddingTop = '0px';
        body.style.paddingBottom = '0px';
        body.style.opacity = '0';
        body.style.transform = 'translateY(-6px)';
        void body.offsetHeight;
        body.style.transition = 'height 210ms var(--ease-out), opacity 180ms var(--ease-out), transform 210ms var(--ease-out), padding-top 210ms var(--ease-out), padding-bottom 210ms var(--ease-out)';
        body.style.height = `${targetH}px`;
        body.style.paddingTop = '';
        body.style.paddingBottom = '';
        body.style.opacity = '1';
        body.style.transform = 'translateY(0)';
        window.setTimeout(() => {
          body.style.cssText = '';
          delete details.dataset.animating;
          details.classList.add('is-bouncing-open');
          window.setTimeout(() => details.classList.remove('is-bouncing-open'), 300);
        }, 215);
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
  const addPerson = (x: number, y: number) => {
    if (people.length >= MAX_PEOPLE) return flash(`Mặt bằng đã có ${MAX_PEOPLE} người.`, 'error');
    if (!canPlacePerson(x, y, layout.widthM, layout.heightM, layout.obstacles, layout.floorPolygon)) return flash('Không thể đặt người sát tường hoặc chồng lên vật cản');
    const used = new Set(people.map((person) => person.id));
    let index = 1;
    while (used.has(`PERSON-${String(index).padStart(2, '0')}`)) index++;
    const person = { id: `PERSON-${String(index).padStart(2, '0')}`, x, y };
    setPeople((current) => [...current, person]);
    select({ kind: 'person', id: person.id });
    setTool('select');
  };
  const addPersonInFreeSpace = () => {
    const points: [number, number][] = [];
    const spacing = Math.max(0.5, layout.gridM);
    for (let y = spacing; y < layout.heightM; y += spacing) for (let x = spacing; x < layout.widthM; x += spacing) points.push([x, y]);
    points.sort((a, b) => Math.hypot(a[0] - layout.widthM / 2, a[1] - layout.heightM / 2) - Math.hypot(b[0] - layout.widthM / 2, b[1] - layout.heightM / 2));
    const spot = points.find(([x, y]) => canPlacePerson(x, y, layout.widthM, layout.heightM, layout.obstacles, layout.floorPolygon) && people.every(person => Math.hypot(x - person.x, y - person.y) >= 0.6));
    if (spot) addPerson(...spot);
    else flash('Không còn vị trí trống để thêm người.', 'error');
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
  const cameraProfilesFor = (count: number) => {
    const fallbackSpec = layout.cameras[0]
      ? { fov: layout.cameras[0].fov, res: layout.cameras[0].res, range: layout.cameras[0].range, height: layout.cameras[0].height, model: layout.cameras[0].model }
      : defaultCamSpec;
    return Array.from({ length: count }, (_, index) =>
      layout.cameras[index] ?? { ...makeCamera(`CAM-${String(index + 1).padStart(2, '0')}`, 0, 0, 0), ...fallbackSpec }
    );
  };
  const finishOptWithDoriReveal = (after: Layout) => {
    const heavyAfter =
      Math.ceil(after.widthM / after.gridM) * Math.ceil(after.heightM / after.gridM) > 1500 ||
      after.obstacles.length > 40 ||
      after.cameras.length > 25;
    if (heavyAfter && import.meta.env.MODE !== 'test') {
      pendingOptRevealRef.current = after;
      publishLoadingSlot('opt', { pct: 82, label: 'Đang phủ vùng DORI & hoàn tất kết quả…' });
    } else {
      pendingOptRevealRef.current = null;
      publishLoadingSlot('opt', null);
    }
  };
  const autoOptimize = async (count = cameraBudget) => {
    if (!Number.isInteger(count) || count < 1) return flash('Nhập số camera nguyên từ 1 trở lên.', 'error');
    if (optimizationController.current) return;
    if (!zones.some((zone) => !zone.solid)) return flash('Mặt bằng không có ô sàn trống để đánh giá.', 'error');
    const controller = new AbortController();
    optimizationController.current = controller;
    const inputLayout = layout;
    if (messageTimer.current !== null) { clearTimeout(messageTimer.current); messageTimer.current = null; }
    setOptimizing(true);
    publishLoadingSlot('opt', { pct: 35, label: `Đang tối ưu vị trí cho ${count} camera…`, indeterminate: true });
    setMsg(`Đang tối ưu vị trí cho tối đa ${count} camera…`);
    const t0 = performance.now();
    const cameraProfiles = cameraProfilesFor(count);
    let handedOffToDori = false;
    try {
      const { cameras } = await requestOptimize(layout, zones, count, cameraProfiles, controller.signal);
      if (controller.signal.aborted) return flash('Đã hủy tối ưu.');
      if (layoutRef.current !== inputLayout) return flash('Mặt bằng đã thay đổi. Hãy tối ưu lại với cấu hình mới.', 'error');
      const t1 = performance.now();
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
    } catch (error) {
      flash((error as Error).name === 'AbortError' ? 'Đã hủy tối ưu.' : `Tối ưu thất bại — ${(error as Error).message}`, (error as Error).name === 'AbortError' ? 'success' : 'error');
    } finally {
      optimizationController.current = null;
      setOptimizing(false);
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
    const inputLayout = layout;
    if (messageTimer.current !== null) { clearTimeout(messageTimer.current); messageTimer.current = null; }
    setOptimizing(true);
    publishLoadingSlot('opt', { pct: 10, label: 'Đang chuẩn bị tìm số camera tối thiểu…' });
    const dualEnabled = Boolean(layout.optimization?.dualHeight);
    const handTarget = layout.optimization?.handTarget ?? 80;
    setMsg(dualEnabled ? `Đang tìm số camera theo KPI Đỏ ≥95%, Vàng ≥80% và Tầm tay ≥${handTarget}%…` : 'Đang tìm số camera theo KPI Đỏ ≥95% và Vàng ≥80%…');
    const t0 = performance.now();
    const maxSearch = Math.min(200, Math.max(layout.cameras.length, Math.ceil((layout.widthM * layout.heightM) / 35)));
    const cameraProfiles = cameraProfilesFor(maxSearch);
    let handedOffToDori = false;
    try {
      const result = await solveLocally(
        { layout, zones, count: cameraProfiles.length, profiles: cameraProfiles, mode: 'minimum' },
        controller.signal,
        (p) => publishLoadingSlot('opt', { ...p, pct: Math.round(10 + (Math.max(0, Math.min(100, p.pct)) / 100) * 76) })
      );
      if (controller.signal.aborted) return flash('Đã hủy tối ưu.');
      if (layoutRef.current !== inputLayout) return flash('Mặt bằng đã thay đổi. Hãy tối ưu lại với cấu hình mới.', 'error');
      setSel(null);
      const t1 = performance.now();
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
    } catch (error) {
      flash((error as Error).name === 'AbortError' ? 'Đã hủy tối ưu.' : `Tìm số camera thất bại — ${(error as Error).message}`, (error as Error).name === 'AbortError' ? 'success' : 'error');
    } finally {
      optimizationController.current = null;
      setOptimizing(false);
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
    publishLoadingSlot('export', { label: 'Đang kết xuất bản vẽ PNG…', pct: 20 });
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
      publishLoadingSlot('export', { label: 'Đang kết xuất bản vẽ PNG…', pct: 75 });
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
    publishLoadingSlot('export', { label: 'Đang đọc tệp dự án JSON…', pct: 35 });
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
      if (dimension === '3d' && !cameraViewId && threeNavMode !== 'orbit' && ['escape', 'a', 'b', 'c', 'g', 'o', 'r', 'w', '1', '2', '3', '4', '5', '6', '7', '8', '9'].includes(k)) return;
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
    if (comparison && layout !== comparison.after) { setComparison(null); setShowBefore(false); }
  }, [layout, comparison]);
  const beforeEvaluation = useMemo(() => comparison ? evaluate(comparison.before, buildZones(comparison.before)) : null, [comparison]);
  const displayedLayout = showBefore && comparison ? comparison.before : layout;
  const displayedCells = showBefore && beforeEvaluation ? beforeEvaluation.cells : cells;
  const cameraView = displayedLayout.cameras.find(camera => camera.id === cameraViewId) ?? null;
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
  const shouldRender3D = dimension === '3d' || (prewarmEnabled && (mountWarm3D || hasEntered3D));
  useEffect(() => {
    if (sel?.kind === 'cam' && !displayedLayout.cameras.some(camera => camera.id === sel.id)) setSel(null);
    if (sel?.kind === 'obs' && !displayedLayout.obstacles.some(obstacle => obstacle.id === sel.id)) setSel(null);
    if (sel?.kind === 'person' && !people.some(person => person.id === sel.id)) setSel(null);
    if (cameraViewId && !displayedLayout.cameras.some(camera => camera.id === cameraViewId)) setCameraViewId(null);
  }, [people, displayedLayout.cameras, displayedLayout.obstacles, sel, cameraViewId]);
  const goStep = (next: Step) => {
    setStep(next); setShowBefore(false); setPlacing(null); setBrush(null); setTool('select'); setSel(null); setMeasure(null);
    setView(next === 'results' ? 'dori' : 'off');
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
  return (
    <div className={`app${showTutorial ? ' is-tutorial-active' : ''}`}>
      <header className="app-header">
        <a className="brand-lockup" href="#" onClick={(event) => { event.preventDefault(); goStep('plan'); }} aria-label="OptiCam Studio, về mặt bằng">
          <span className="brand-mark"><ScanLine size={21} strokeWidth={1.5} /></span>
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
        <nav className="workflow" aria-label="Quy trình thiết kế">
          {STEPS.map(({ id, title, icon: Icon }) => <button key={id} className={`workflow-step${step === id ? ' current' : ''}`} aria-current={step === id ? 'step' : undefined} onClick={() => { if (step !== id) goStep(id); }}>
            <Icon size={16} aria-hidden="true" /><strong>{title}</strong>
          </button>)}
        </nav>
        <div className="history-actions">
          <button onClick={undo} disabled={!undoReady} title="Hoàn tác (Ctrl+Z)" aria-label="Hoàn tác"><Undo2 size={17} /></button>
          <button onClick={redo} disabled={!redoReady} title="Làm lại (Ctrl+Y)" aria-label="Làm lại"><Redo2 size={17} /></button>
        </div>
        <div className="header-actions">
          <button type="button" onClick={() => setShowTutorial(true)} title="Hướng dẫn nhanh" aria-label="Hướng dẫn nhanh"><HelpCircle size={17} /></button>
          <details className="export-menu"><summary aria-label="Xuất dự án"><Download size={15} /><span>Xuất dự án</span><ChevronDown size={13} /></summary>
            <div className="menu-popover">
              <button onClick={() => {
                download('opticam_layout.json', exportBundle({ ...layout, people }, score));
                setExportState('done-json');
                flash('Đã lưu dự án JSON ✓');
                setTimeout(() => setExportState(s => s === 'done-json' ? 'idle' : s), 1800);
              }}><FileJson size={14} /> {exportState === 'done-json' ? 'Đã lưu JSON ✓' : 'Lưu dự án JSON'}</button>
              <button disabled={exportState === 'png'} onClick={() => savePng().catch(() => { setExportState('idle'); flash('Không thể xuất ảnh PNG.', 'error'); })}><ImageDown size={14} /> {exportState === 'png' ? 'Đang xuất PNG…' : exportState === 'done-png' ? 'Đã tải PNG ✓' : 'Xuất bản vẽ PNG'}</button>
              <button onClick={() => setBom(true)}><Download size={14} /> Bảng thông số lắp đặt (CSV)</button>
              <label className="btn"><FolderOpen size={14} /> Mở dự án JSON<input type="file" accept=".json" hidden onChange={openProject} /></label>
            </div>
          </details>
          {optimizing && <button onClick={() => optimizationController.current?.abort()}>Hủy</button>}
        </div>
      </header>
      <main className={`planner${dimension === '3d' ? ' planner-3d' : ''}`}>
        <section className="workspace" aria-label="Không gian thiết kế">
          <div className="workspace-heading">
            <h1>{dimension === '3d' ? 'Không gian cửa hàng' : 'Mặt bằng cửa hàng'}</h1>
            <span className="drawing-id">{displayedLayout.widthM} × {displayedLayout.heightM} m · {floorArea(displayedLayout)} m²</span>
          </div>
          <div className="workspace-controls" data-tour="workspace-layers">
            <div className="layer-switch" role="group" aria-label="Lớp phân tích">
              {(['off', 'dori', 'risk'] as ViewMode[]).map((mode) => <button key={mode} disabled={optimizing || threeBusy} className={view === mode ? 'on' : ''} aria-pressed={view === mode} onClick={() => setView(mode)}>
                {mode === 'off' ? <Map size={14} /> : mode === 'dori' ? <Layers size={14} /> : <ShieldCheck size={14} />}
                {{ off: 'Mặt bằng', dori: 'Chất lượng DORI', risk: 'Vùng ưu tiên' }[mode]}
              </button>)}
            </div>
            <div className="canvas-options">
              <div className="dimension-switch" role="group" aria-label="Chế độ hiển thị">
                <button disabled={optimizing || threeBusy} className={dimension === 'plan' ? 'on' : ''} aria-pressed={dimension === 'plan'} onClick={() => setDimension('plan')}>2.5D</button>
                <button disabled={optimizing || threeBusy} className={dimension === '3d' ? 'on' : ''} aria-pressed={dimension === '3d'} onClick={() => { setDimension('3d'); setPlacing(null); setBrush(null); setTool('select'); setMeasure(null); }}>
                  3D{prewarmEnabled && warmupStep < TOTAL_WARMUP_STEPS && <span className="ready-dot" title="Đang nạp sẵn 3D trong nền…" aria-hidden="true" />}
                </button>
              </div>
              <button className={grid ? 'on' : ''} onClick={() => setGrid(!grid)} aria-pressed={grid} title={view === 'risk' ? 'Ranh giới mức ưu tiên' : 'Bật / tắt lưới'} aria-label="Bật tắt lưới"><Grid2X2 size={16} /></button>
              <button className={anchors ? 'on' : ''} onClick={() => setAnchors(!anchors)} aria-pressed={anchors} title="Điểm gắn camera trên tường" aria-label="Bật tắt điểm neo"><Crosshair size={16} /></button>
              {underlayUrl && <button className={showUnderlay ? 'on' : ''} onClick={() => setShowUnderlay(!showUnderlay)} aria-pressed={showUnderlay} title="Hiện / ẩn bản vẽ nền đối chiếu" aria-label="Hiện ẩn bản vẽ nền"><ImageDown size={16} /></button>}
            </div>
          </div>
          <div className="drawing-area">
            {dimension === 'plan' && isPlanning && <nav className="tool-rail" data-tour="tool-rail" aria-label="Công cụ mặt bằng">
              <button className={`rail-button${tool === 'select' && brush === null && !placing ? ' active' : ''}`} aria-pressed={tool === 'select' && brush === null && !placing} title="Chọn và kéo đối tượng" onClick={() => { setPlacing(null); setBrush(null); setTool('select'); }}><MousePointer2 size={19} /><small>Chọn</small></button>
              <button className={`rail-button${placing?.type === 'shelf' && !placing.fixture ? ' active' : ''}`} disabled={showBefore} title="Đặt kệ hàng lên mặt bằng" onClick={() => startPlacing('shelf')}><Columns3 size={19} /><small>Kệ</small></button>
              <button className={`rail-button${placing?.type === 'pos' ? ' active' : ''}`} disabled={showBefore} title="Đặt quầy POS lên mặt bằng" onClick={() => startPlacing('pos')}><Monitor size={19} /><small>POS</small></button>
              <button className={`rail-button${placing?.type === 'entrance' ? ' active' : ''}`} disabled={showBefore} title="Đặt cửa ra vào lên tường" onClick={() => startPlacing('entrance')}><DoorOpen size={19} /><small>Cửa</small></button>
              <button className={`rail-button${tool === 'wall' ? ' active' : ''}`} disabled={showBefore} aria-pressed={tool === 'wall'} aria-label="Tự dựng tường vách" title="Tự dựng tường / vách ngăn (W)" onClick={() => { setPlacing(null); setBrush(null); setMeasure(null); setTool(tool === 'wall' ? 'select' : 'wall'); }}><BrickWall size={19} /><small>Dựng vách</small></button>
              <button className={`rail-button${tool === 'measure' ? ' active' : ''}`} aria-pressed={tool === 'measure'} title="Đo khoảng cách" onClick={() => { setPlacing(null); setTool(tool === 'measure' ? 'select' : 'measure'); setBrush(null); setMeasure(null); }}><Ruler size={19} /><small>Đo</small></button>
              <button className="rail-button" title="Thêm camera (C)" aria-label="Thêm camera trên tường" onClick={addCamera}><CameraIcon size={19} /><small>Tường</small></button>
              <button className="rail-button" title="Thêm camera trên trần" onClick={addCeilingCamera}><CameraIcon size={19} /><small>Trần</small></button>
              <button className={`rail-button${tool === 'person' ? ' active' : ''}`} disabled={showBefore} aria-pressed={tool === 'person'} title="Đặt người kiểm tra DORI" onClick={() => { setPlacing(null); setTool(tool === 'person' ? 'select' : 'person'); setBrush(null); }}><UserRound size={19} /><small>Kiểm tra</small></button>
            </nav>}
            <div className="plan-viewport" hidden={dimension !== 'plan'}>
              <OptiCamCanvas layout={displayedLayout} cells={displayedCells} view={view} tool={tool} brush={brush} selected={sel} people={people} riskFilter={riskFilter} focusCell={focusCell} readOnly={showBefore}
                placing={placing} onPlaceObstacle={placeObstacleAt} onCancelPlacing={() => setPlacing(null)}
                onAutoPlace={() => { if (placing) addObs(placing.type, placing.fixture); }}
                onRotatePlacing={(dir) => setPlacing((cur) => cur && cur.type !== 'entrance' ? { ...cur, angle: snapAngle(cur.angle + dir * 15) } : cur)}
                onBuildWall={buildWallSegment} onCompletePolygon={completePolygon} onExitTool={() => setTool('select')}
                underlayUrl={showUnderlay ? underlayUrl : null}
                highlightedRoomId={hoveredRoomId ?? activeRoomId}
                onRiskFilter={setRiskFilter} onAddPerson={addPerson} onPerson={updatePerson} onInvalidPerson={() => flash('Không thể đặt người sát tường hoặc chồng lên vật cản')} showGrid={grid} showAnchors={anchors} measure={measure} stageRef={stageRef} drawMsRef={drawMsRef}
                onCamera={updateCamera} onObstacle={updateObstacle} onPaint={paint} onSelect={select} onRotate={rotate} onMeasure={setMeasure} />
              <SmoothLoadingOverlay onCancel={optimizing ? () => optimizationController.current?.abort() : undefined} />
              {isPlanning && <CameraSchedule cameras={displayedLayout.cameras} selected={sel} onSelect={select} />}
            </div>
            {shouldRender3D && <SceneBoundary onEditPlan={openPlanEditor} silent={dimension !== '3d'}><Suspense fallback={dimension === '3d' ? <SmoothProgressView className="three-loading" label={warmupLabel} pct={warmupProgress} /> : null}>
              <Store3D hidden={dimension !== '3d'}
                warmupStage={prewarmEnabled ? sceneWarmupStage : 7}
                loadingProgress={prewarmEnabled && warmupStep < TOTAL_WARMUP_STEPS ? warmupProgress : undefined}
                loadingLabel={warmupLabel}
                optimizing={optimizing}
                onBusyChange={setThreeBusy}
                onNavigationModeChange={setThreeNavMode}
                layout={dimension === '3d' ? displayedLayout : settled3D.layout}
                cells={dimension === '3d' ? displayedCells : settled3D.cells}
                view={view} selected={sel}
                people={dimension === '3d' ? people : settled3D.people}
                showGrid={grid} showAnchors={anchors} riskFilter={riskFilter} focusCell={focusCell} cameraView={cameraView}
                readOnly={showBefore} onMoveObstacle={moveObstacle3D} onMovePerson={updatePerson} onAddObstacle={isPlanning ? addObs : undefined} onAddPerson={isPlanning ? addPersonInFreeSpace : undefined} onAddCamera={isPlanning ? addCameraAt : undefined} onMoveCamera={moveCamera3D}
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
                <CameraCountOptimizer key={layout.name} count={cameraBudget} mounts={layout.optimization?.mounts ?? 'mixed'} dualHeight={true}
                  handTarget={layout.optimization?.handTarget ?? 80}
                  onCountChange={setCameraBudget} onOptimize={autoOptimize} onMinimize={minimizeCameras}
                  redPct={score.red} yellowPct={score.yellow} handPct={score.handCoverage} currentCams={layout.cameras.length}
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
            </> : <>
              <Scorecard d={{ manual, live: score, unweighted, solveMs, renderMs, heatMs: drawMsRef.current, before: comparison?.score }} preview={showBefore ? comparison?.score : undefined} view="dori" riskMetrics={riskMetrics} dualHeight={Boolean(layout.optimization?.dualHeight)} handTarget={layout.optimization?.handTarget ?? 80} onFocusHighUncovered={() => { if (riskMetrics.firstUncovered) { setShowBefore(false); setView('risk'); setRiskFilter('high'); setCameraViewId(null); setFocusCell({ ...riskMetrics.firstUncovered }); } }} />
              <section className="panel result-actions">
                <h3>Độ phủ vùng ưu tiên cao</h3>
                <p>{riskMetrics.uncoveredHigh
                  ? `${riskMetrics.uncoveredHigh} ô chưa có camera quan sát.`
                  : riskMetrics.highTotal ? 'Camera đã phủ toàn bộ vùng ưu tiên cao.' : 'Chưa có vùng ưu tiên cao trên mặt bằng.'}</p>
                {riskMetrics.firstUncovered && <button onClick={() => {
                  setShowBefore(false); setView('risk'); setRiskFilter('high'); setCameraViewId(null);
                  setFocusCell(riskMetrics.firstUncovered ? { ...riskMetrics.firstUncovered } : null);
                }}><Crosshair size={15} /> Xem vùng chưa phủ</button>}
                <button onClick={runUnweighted} disabled={optimizing}>So sánh không trọng số</button>
              </section>
            </>}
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
        <span><i className="status-dot" /> {showBefore ? 'Trước tối ưu' : 'Phân tích trực tiếp'}</span>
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
            setUnderlayUrl(built.underlayDataUrl ?? null);
            setShowUnderlay(Boolean(built.underlayDataUrl));
            loadLayout({ ...built.layout, people: built.people }, true);
          }}
        />
      )}
      <PresetPickerModal
        open={showPresetPicker}
        presets={PRESETS}
        selectedIndex={selectedPreset}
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
              <button type="button" className="primary" onClick={() => { const next = pendingLayout; setPendingLayout(null); applyLayout(next.layout, next.goPlan); }}>Đổi mặt bằng</button>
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
            applyLayout(restored, true);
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
