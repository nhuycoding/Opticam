import { createContext, memo, startTransition, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type MutableRefObject, type ReactNode } from 'react';
import { useFrame, useThree } from '@react-three/fiber';
import {
  ACESFilmicToneMapping, BoxGeometry, BufferGeometry, CanvasTexture, DirectionalLight, DoubleSide,
  Float32BufferAttribute, Frustum, Group, Matrix4, Mesh, MeshStandardMaterial, MOUSE, NoToneMapping,
  Path, PerspectiveCamera, PMREMGenerator, RepeatWrapping, Shape, Scene, Sphere,
  SRGBColorSpace, Vector3, type Texture
} from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { EffectComposer, N8AO, Bloom, BrightnessContrast, HueSaturation, FXAA, ToneMapping } from '@react-three/postprocessing';
import { ToneMappingMode } from 'postprocessing';
import type { Camera, Cell, Fixture, Layout, ObsType, Obstacle, Person } from '../../types';
import { cameraMount, cameraProjection, ceilingHeightFor } from '../../core/camera';
import { stairDirectionForFloor, type StairDirection } from '../../core/floors';
import { floorOutline } from '../../core/footprint';
import { clamp, obsPoly, wallAnchors } from '../../core/geometry';
import { DORI_COLOR, priorityBand, riskColor, type PriorityBand, type Selection, type ViewMode } from '../canvas/shared';
import {
  Block,
  buildFloorPriceTags,
  Fixture3D,
  FloorShelfPriceTags3D,
  getFixtureProductSpec,
} from './Fixtures3D';
import {
  buildShelfStock,
  FloorShelfProducts3D,
  mergeFloorShelfStock,
  type ObstacleProductBatchItem,
  type ShelfStock,
} from './ShelfProducts3D';
import { cameraBasis, cameraPose, floorShape, wallSegments, type WallSegment } from './sceneGeometry';
import {
  applyLookRotation, findWalkSpawn, MAX_PITCH, stepFirstPersonMovement,
  WALK_EYE_HEIGHT, yawPitchFromDirection, type NavigationMode
} from './firstPersonNav';
import {
  getCachedCeilingTileTexture, getCachedFloorRoughnessTexture, getCachedFloorTileTexture,
  getCachedSoftShadowTexture, getCachedWallPlasterTexture, getCachedWoodTexture,
} from './proceduralTextures';
import { CameraModel3D } from './CameraModel3D';
import { PersonModel3D } from './PersonModel3D';
import { DraggableObject3D } from './DraggableObject3D';
import { CameraImageEffect, type ObservationProgress } from './CameraImageEffect';
import { QUALITY_PROFILES, type QualityTier, type RenderPerfStats } from './visibilityEngine';

export interface Floor3DData {
  id: string;
  name: string;
  layout: Layout;
  people: Person[];
  cells: Cell[];
}

export interface StoreSceneProps {
  layout: Layout; cells: Cell[]; view: ViewMode; selected: Selection; people: Person[];
  showGrid: boolean; showAnchors: boolean; riskFilter: PriorityBand | null;
  focusCell: { r: number; c: number } | null;
  cameraView: Camera | null; reset: number; cutaway: boolean; fullBright?: boolean;
  onSelect: (selection: Selection) => void;
  onCameraView: (id: string) => void;
  readOnly?: boolean; editMode?: 'orbit' | 'move' | 'ceiling'; navMode?: NavigationMode; showCeilingGrid?: boolean; observationView?: boolean; imageEffectSupported?: boolean;
  hidden?: boolean; warmupStage?: number; lockCamera?: boolean; shelfDrawDist?: number; onObservationProgress?: (progress: ObservationProgress) => void;
  onMoveObstacle?: (id: string, centerX: number, centerY: number) => void;
  onMovePerson?: (person: Person) => void;
  onAddCamera?: (x: number, y: number, mount: 'wall' | 'ceiling') => void;
  onMoveCamera?: (id: string, x: number, y: number) => void;
  onAddObstacle?: (type: ObsType, fixture?: Fixture) => void;
  onAddPerson?: () => void;
  onAddCashier?: () => void;
  onRotateSelected?: () => void;
  onDeleteSelected?: () => void;
  allFloors?: Floor3DData[];
  floorIndex?: number;
  totalFloors?: number;
  onChangeFloor?: (nextFloorIndex: number) => void;
  showPerfStats?: boolean;
  onPerfStats?: (stats: RenderPerfStats) => void;
  quality?: QualityTier;
  autoWalk?: boolean;
  onAutoWalkChange?: (active: boolean) => void;
  animatePeople?: boolean;
}

const NAV_CODE_TO_KEY: Record<string, string> = {
  KeyW: 'w',
  KeyA: 'a',
  KeyS: 's',
  KeyD: 'd',
  KeyQ: 'q',
  KeyE: 'e',
  KeyC: 'c',
  KeyF: 'f',
  Space: ' ',
  ShiftLeft: 'shift',
  ShiftRight: 'shift',
  ArrowUp: 'arrowup',
  ArrowDown: 'arrowdown',
  ArrowLeft: 'arrowleft',
  ArrowRight: 'arrowright',
};

function normalizeNavKey(event: KeyboardEvent): string | null {
  if (event.code && event.code in NAV_CODE_TO_KEY) return NAV_CODE_TO_KEY[event.code];
  const raw = event.key === ' ' ? ' ' : event.key.toLowerCase();
  if (raw === 'ư') return 'w';
  return ['w', 'a', 's', 'd', 'q', 'e', 'c', 'f', ' ', 'shift', 'arrowup', 'arrowdown', 'arrowleft', 'arrowright'].includes(raw) ? raw : null;
}

function CameraController({
  layout, cameraView, reset, focusCell, controlsRef, dragActive, editMode, navMode = 'orbit', autoWalk = false, onAutoWalkChange, lockCamera,
  floorIndex = 0, totalFloors = 1, activeFloorY = 0, stairDirection = 'up', downDrop, upRise, renderDist, onChangeFloor,
}: Pick<StoreSceneProps, 'layout' | 'cameraView' | 'reset' | 'focusCell' | 'editMode' | 'navMode' | 'autoWalk' | 'onAutoWalkChange' | 'lockCamera' | 'floorIndex' | 'totalFloors' | 'onChangeFloor'> & {
  controlsRef: MutableRefObject<OrbitControls | null>;
  dragActive: MutableRefObject<boolean>;
  activeFloorY?: number;
  stairDirection?: StairDirection;
  downDrop?: number;
  upRise?: number;
  renderDist?: number;
}) {
  const { camera, gl, invalidate, size } = useThree();
  const controls = useMemo(() => new OrbitControls(camera), [camera]);
  const activeNav: NavigationMode = cameraView ? 'orbit' : navMode;
  const poseRef = useRef({ yaw: 0, pitch: 0 });
  const velocityRef = useRef({ forward: 0, strafe: 0, vertical: 0 });
  const keysRef = useRef<Set<string>>(new Set());
  const autoWalkRef = useRef(Boolean(autoWalk));
  autoWalkRef.current = Boolean(autoWalk);
  const onAutoWalkChangeRef = useRef(onAutoWalkChange);
  onAutoWalkChangeRef.current = onAutoWalkChange;
  const prevNavRef = useRef<{ mode: NavigationMode; reset: number; layoutName: string; floorIndex: number }>({ mode: 'orbit', reset: -1, layoutName: '', floorIndex: -1 });
  const layoutRef = useRef(layout);
  layoutRef.current = layout;
  const floorIndexRef = useRef(floorIndex);
  floorIndexRef.current = floorIndex;
  const totalFloorsRef = useRef(totalFloors);
  totalFloorsRef.current = totalFloors;
  const activeFloorYRef = useRef(activeFloorY);
  activeFloorYRef.current = activeFloorY;
  const stairDirectionRef = useRef(stairDirection);
  stairDirectionRef.current = stairDirection;
  const downDropRef = useRef(downDrop);
  downDropRef.current = downDrop;
  const upRiseRef = useRef(upRise);
  upRiseRef.current = upRise;
  const onChangeFloorRef = useRef(onChangeFloor);
  onChangeFloorRef.current = onChangeFloor;
  const stairWalkChangeRef = useRef(false);
  const stairNeedsRearmRef = useRef(false);
  const stairCooldownRef = useRef(0);

  useEffect(() => {
    controlsRef.current = controls;
    controls.domElement = gl.domElement;
    controls.enableDamping = true;
    controls.dampingFactor = 0.12;
    controls.maxPolarAngle = Math.PI / 2 - 0.025;
    controls.minPolarAngle = 0.08;
    controls.minDistance = 2;
    const changed = () => invalidate();
    controls.addEventListener('change', changed);
    return () => { controls.removeEventListener('change', changed); controls.dispose(); if (controlsRef.current === controls) controlsRef.current = null; };
  }, [controls, gl, invalidate, controlsRef]);
  useEffect(() => {
    if (activeNav === 'orbit') {
      controls.domElement = gl.domElement;
      controls.connect();
      return () => {
        controls.disconnect();
      };
    }
    controls.disconnect();
  }, [controls, activeNav, gl]);
  useEffect(() => { controls.mouseButtons.LEFT = activeNav !== 'orbit' || editMode === 'move' || editMode === 'ceiling' || lockCamera ? null : MOUSE.ROTATE; }, [controls, activeNav, editMode, lockCamera]);
  useEffect(() => { controls.enabled = activeNav === 'orbit' && !cameraView && !dragActive.current && !lockCamera; }, [controls, activeNav, cameraView, dragActive, lockCamera]);

  useEffect(() => {
    keysRef.current.clear();
    velocityRef.current = { forward: 0, strafe: 0, vertical: 0 };
    if (activeNav === 'orbit' || lockCamera) {
      if (autoWalkRef.current) {
        autoWalkRef.current = false;
        onAutoWalkChangeRef.current?.(false);
      }
      return;
    }
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))) return;
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const key = normalizeNavKey(event);
      if (!key) return;
      if (key !== 'shift') event.preventDefault();
      if (event.repeat) return;
      if (key === 'f') {
        const next = !autoWalkRef.current;
        autoWalkRef.current = next;
        onAutoWalkChangeRef.current?.(next);
        invalidate();
        return;
      }
      if ((key === 's' || key === 'arrowdown') && autoWalkRef.current) {
        autoWalkRef.current = false;
        onAutoWalkChangeRef.current?.(false);
      }
      if (!keysRef.current.has(key)) {
        keysRef.current.add(key);
        invalidate();
      }
    };
    const onKeyUp = (event: KeyboardEvent) => {
      const key = normalizeNavKey(event);
      if (key) keysRef.current.delete(key);
    };
    const clearKeys = () => {
      keysRef.current.clear();
      velocityRef.current = { forward: 0, strafe: 0, vertical: 0 };
      if (autoWalkRef.current) {
        autoWalkRef.current = false;
        onAutoWalkChangeRef.current?.(false);
      }
    };
    window.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('keyup', onKeyUp);
    window.addEventListener('blur', clearKeys);
    return () => {
      clearKeys();
      window.removeEventListener('keydown', onKeyDown, true);
      window.removeEventListener('keyup', onKeyUp);
      window.removeEventListener('blur', clearKeys);
    };
  }, [activeNav, lockCamera, invalidate]);

  useEffect(() => {
    if (activeNav === 'orbit' || lockCamera) return;
    const dom = gl.domElement as (HTMLElement & { requestPointerLock?: () => Promise<void> | void }) | undefined;
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    let dragging = false;
    let dragMoved = false;
    let lastX = 0;
    let lastY = 0;
    const stopDrag = () => {
      dragging = false;
      dragMoved = false;
    };
    const applyMouseDelta = (rawDx: number, rawDy: number, locked: boolean) => {
      if (rawDx === 0 && rawDy === 0) return;
      // Guard against occasional Chromium pointer-lock / monitor-boundary spikes.
      const dx = clamp(rawDx, -500, 500);
      const dy = clamp(rawDy, -500, 500);
      const sensitivity = locked ? 0.0022 : 0.0026;
      poseRef.current.yaw -= dx * sensitivity;
      poseRef.current.pitch = clamp(poseRef.current.pitch - dy * sensitivity, -MAX_PITCH, MAX_PITCH);
      applyLookRotation(camera.quaternion, poseRef.current.yaw, poseRef.current.pitch);
      invalidate();
    };
    const onMouseDown = (event: MouseEvent) => {
      if (typeof document !== 'undefined' && document.pointerLockElement === dom) return;
      if (event.button !== 0 && event.button !== 2) return;
      event.preventDefault();
      dragging = true;
      dragMoved = false;
      lastX = event.clientX;
      lastY = event.clientY;
    };
    const onMouseMove = (event: MouseEvent) => {
      const locked = typeof document !== 'undefined' && document.pointerLockElement === dom;
      if (locked) {
        applyMouseDelta(event.movementX, event.movementY, true);
        return;
      }
      if (!dragging) return;
      const rawDx = event.clientX - lastX;
      const rawDy = event.clientY - lastY;
      lastX = event.clientX;
      lastY = event.clientY;
      if (Math.abs(rawDx) + Math.abs(rawDy) >= 3) {
        dragMoved = true;
      }
      applyMouseDelta(rawDx, rawDy, false);
      if ((event.buttons & 3) === 0) {
        dragging = false;
      }
    };
    const onMouseUp = (event: MouseEvent) => {
      const locked = typeof document !== 'undefined' && document.pointerLockElement === dom;
      if (dragging && !dragMoved && event.button === 0 && event.target === dom && !locked) {
        try {
          const maybePromise = dom?.requestPointerLock?.();
          if (maybePromise && typeof (maybePromise as Promise<void>).catch === 'function') {
            (maybePromise as Promise<void>).catch(() => {});
          }
        } catch { /* Pointer lock blocked in restricted contexts */ }
      }
      stopDrag();
    };
    const onContextMenu = (event: Event) => { event.preventDefault(); };
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const impulse = clamp(-event.deltaY * 0.008, -1, 1);
      if (Math.abs(impulse) < 1e-4) return;
      velocityRef.current.forward = clamp(velocityRef.current.forward + impulse, -1, 1);
      invalidate();
    };
    if (dom && typeof dom.addEventListener === 'function') {
      dom.addEventListener('mousedown', onMouseDown);
      dom.addEventListener('contextmenu', onContextMenu);
      dom.addEventListener('wheel', onWheel, { passive: false });
    }
    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
    window.addEventListener('blur', stopDrag);
    if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
      document.addEventListener('pointerlockchange', stopDrag);
    }
    return () => {
      stopDrag();
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
      window.removeEventListener('blur', stopDrag);
      if (typeof document !== 'undefined' && typeof document.removeEventListener === 'function') {
        document.removeEventListener('pointerlockchange', stopDrag);
      }
      if (dom && typeof dom.removeEventListener === 'function') {
        dom.removeEventListener('mousedown', onMouseDown);
        dom.removeEventListener('contextmenu', onContextMenu);
        dom.removeEventListener('wheel', onWheel);
      }
      if (typeof document !== 'undefined' && document.pointerLockElement === dom) {
        document.exitPointerLock?.();
      }
    };
  }, [activeNav, lockCamera, gl, camera, invalidate]);

  useFrame((_, delta) => {
    if (activeNav === 'orbit' || cameraView) {
      if (controls.enabled) controls.update();
      return;
    }
    if (lockCamera) return;
    const dt = Math.min(Math.max(delta, 1 / 240), 0.05);
    let dirty = false;

    const keys = keysRef.current;
    if (activeNav === 'walk') {
      const turnYaw = (keys.has('q') ? 1 : 0) - (keys.has('e') ? 1 : 0);
      if (turnYaw !== 0) {
        poseRef.current.yaw += turnYaw * 1.8 * dt;
        dirty = true;
      }
    }
    applyLookRotation(camera.quaternion, poseRef.current.yaw, poseRef.current.pitch);
    const targetForward = (keys.has('w') || keys.has('arrowup') || autoWalkRef.current ? 1 : 0) - (keys.has('s') || keys.has('arrowdown') ? 1 : 0);
    const targetStrafe = (keys.has('d') || keys.has('arrowright') ? 1 : 0) - (keys.has('a') || keys.has('arrowleft') ? 1 : 0);
    const targetVertical = activeNav === 'freecam' ? ((keys.has('e') || keys.has(' ') ? 1 : 0) - (keys.has('q') || keys.has('c') ? 1 : 0)) : 0;

    const moveAlpha = 1 - Math.exp(-26 * dt);
    const vel = velocityRef.current;
    vel.forward += (targetForward - vel.forward) * moveAlpha;
    vel.strafe += (targetStrafe - vel.strafe) * moveAlpha;
    vel.vertical += (targetVertical - vel.vertical) * moveAlpha;
    if (targetForward === 0 && Math.abs(vel.forward) < 0.01) vel.forward = 0;
    if (targetStrafe === 0 && Math.abs(vel.strafe) < 0.01) vel.strafe = 0;
    if (targetVertical === 0 && Math.abs(vel.vertical) < 0.01) vel.vertical = 0;

    if (Math.abs(vel.forward) > 0 || Math.abs(vel.strafe) > 0 || Math.abs(vel.vertical) > 0) {
      const wallH = ceilingHeightFor(layoutRef.current);
      const eyeH = Math.min(WALK_EYE_HEIGHT, Math.max(0.9, wallH - 0.35));
      const baseFloorY = activeNav === 'walk' ? activeFloorYRef.current : 0;
      const next = stepFirstPersonMovement({
        mode: activeNav,
        x: camera.position.x,
        y: camera.position.y - baseFloorY,
        z: camera.position.z,
        yaw: poseRef.current.yaw,
        pitch: poseRef.current.pitch,
        forward: vel.forward,
        strafe: vel.strafe,
        vertical: vel.vertical,
        sprint: keys.has('shift'),
        dt,
        layout: layoutRef.current,
        eyeHeight: eyeH,
        stairDirection: stairDirectionRef.current,
        wallHeight: wallH,
        downDrop: downDropRef.current,
        upRise: upRiseRef.current,
      });
      camera.position.set(next.x, next.y + baseFloorY, next.z);
      dirty = true;
      if (activeNav === 'walk') {
        if (!next.stairTransition) {
          stairNeedsRearmRef.current = false;
        } else if (
          !stairNeedsRearmRef.current &&
          onChangeFloorRef.current &&
          performance.now() >= stairCooldownRef.current
        ) {
          const curIdx = floorIndexRef.current;
          const targetIdx = next.stairTransition === 'up' ? curIdx + 1 : curIdx - 1;
          if (targetIdx >= 0 && targetIdx < totalFloorsRef.current) {
            stairCooldownRef.current = performance.now() + 750;
            stairWalkChangeRef.current = true;
            stairNeedsRearmRef.current = true;
            onChangeFloorRef.current(targetIdx);
          }
        }
      }
    }

    if (dirty) invalidate();
  });

  useLayoutEffect(() => {
    const lens = camera as PerspectiveCamera;
    controls.maxDistance = Math.max(layout.widthM, layout.heightM) * 4;
    controls.enabled = activeNav === 'orbit' && !cameraView && !dragActive.current && !lockCamera;
    lens.near = 0.03;
    lens.zoom = 1;
    const prev = prevNavRef.current;
    const modeChanged = prev.mode !== activeNav;
    const sceneReset = prev.reset !== reset || prev.layoutName !== layout.name || prev.floorIndex !== floorIndex;
    const isStairStepChange = sceneReset && stairWalkChangeRef.current;
    if (sceneReset) stairWalkChangeRef.current = false;
    if (!isStairStepChange && (modeChanged || sceneReset)) stairNeedsRearmRef.current = false;
    if (cameraView) {
      const pose = cameraPose(cameraView, layout), projection = cameraProjection(cameraView);
      lens.fov = projection.vfov;
      lens.aspect = projection.aspect;
      lens.far = Math.max(60, Math.hypot(layout.widthM, layout.heightM) * 2);
      lens.up.copy(cameraBasis(cameraView).up);
      lens.position.copy(pose.position);
      lens.lookAt(pose.position.clone().add(pose.direction));
    } else if (activeNav === 'walk') {
      const baseFar = Math.max(60, Math.hypot(layout.widthM, layout.heightM) * 4);
      lens.up.set(0, 1, 0);
      lens.fov = 76;
      lens.aspect = size.width / Math.max(1, size.height);
      lens.near = 0.05;
      lens.far = renderDist && Number.isFinite(renderDist) ? Math.max(18, renderDist * 1.25) : baseFar;
      if ((modeChanged || sceneReset) && !isStairStepChange) {
        const eyeH = Math.min(WALK_EYE_HEIGHT, Math.max(0.9, ceilingHeightFor(layout) - 0.35));
        const spawn = findWalkSpawn(layout, eyeH);
        lens.position.set(spawn.x, spawn.y + activeFloorY, spawn.z);
        poseRef.current = { yaw: spawn.yaw, pitch: spawn.pitch };
        velocityRef.current = { forward: 0, strafe: 0, vertical: 0 };
        applyLookRotation(lens.quaternion, spawn.yaw, spawn.pitch);
      }
    } else if (activeNav === 'freecam') {
      const baseFar = Math.max(80, Math.hypot(layout.widthM, layout.heightM) * 5);
      lens.up.set(0, 1, 0);
      lens.fov = 66;
      lens.aspect = size.width / Math.max(1, size.height);
      lens.near = 0.05;
      lens.far = renderDist && Number.isFinite(renderDist) ? Math.max(18, renderDist * 1.25) : baseFar;
      if (sceneReset) {
        lens.position.set(layout.widthM * 0.14, activeFloorY + Math.max(1.85, ceilingHeightFor(layout) * 0.72), layout.heightM * 0.86);
        lens.lookAt(layout.widthM / 2, activeFloorY + 1.15, layout.heightM / 2);
        const dir = new Vector3();
        lens.getWorldDirection(dir);
        const yp = yawPitchFromDirection(dir);
        poseRef.current = { ...yp };
        velocityRef.current = { forward: 0, strafe: 0, vertical: 0 };
        applyLookRotation(lens.quaternion, yp.yaw, yp.pitch);
      } else if (modeChanged) {
        const dir = new Vector3();
        lens.getWorldDirection(dir);
        const yp = yawPitchFromDirection(dir);
        poseRef.current = { ...yp };
        velocityRef.current = { forward: 0, strafe: 0, vertical: 0 };
        applyLookRotation(lens.quaternion, yp.yaw, yp.pitch);
      }
    } else {
      lens.up.set(0, 1, 0);
      lens.fov = 43;
      lens.aspect = size.width / Math.max(1, size.height);
      lens.near = 0.1;
      lens.far = Math.max(60, controls.maxDistance + Math.hypot(layout.widthM, layout.heightM) * 2);
      const distance = Math.max(layout.heightM, layout.widthM / Math.max(0.45, lens.aspect)) * 1.25;
      controls.target.set(layout.widthM / 2, 0.6, layout.heightM / 2);
      lens.position.set(layout.widthM / 2 + distance * 0.6, distance * 0.95, layout.heightM / 2 + distance * 0.8);
      controls.update();
    }
    prevNavRef.current = { mode: activeNav, reset, layoutName: layout.name, floorIndex };
    lens.updateProjectionMatrix();
    invalidate();
  }, [camera, controls, cameraView, activeNav, reset, floorIndex, activeFloorY, layout.name, layout.widthM, layout.heightM, layout.floorPolygon, layout.ceilingHeight, size.width, size.height, invalidate, dragActive]);

  useLayoutEffect(() => {
    if (cameraView) return;
    const lens = camera as PerspectiveCamera;
    if (activeNav === 'walk' || activeNav === 'freecam') {
      const baseFar = activeNav === 'freecam'
        ? Math.max(80, Math.hypot(layout.widthM, layout.heightM) * 5)
        : Math.max(60, Math.hypot(layout.widthM, layout.heightM) * 4);
      lens.far = renderDist && Number.isFinite(renderDist) ? Math.max(18, renderDist * 1.3) : baseFar;
      lens.updateProjectionMatrix();
      invalidate();
    }
  }, [camera, cameraView, activeNav, renderDist, layout.widthM, layout.heightM, invalidate]);

  useEffect(() => {
    if (!focusCell || cameraView) return;
    const x = (focusCell.c + 0.5) * layout.gridM, z = (focusCell.r + 0.5) * layout.gridM;
    camera.position.set(x + 4, 8, z + 6);
    controls.target.set(x, 0, z);
    controls.update(); invalidate();
  }, [focusCell, cameraView, camera, controls, layout.gridM, invalidate]);
  return null;
}

function StudioEnvironment({ observationView, fullBright }: { observationView: boolean; fullBright: boolean }) {
  const { gl, scene, invalidate } = useThree();
  useEffect(() => {
    if (!scene || !gl || typeof (gl as { getContext?: unknown }).getContext !== 'function') return;
    const pmrem = new PMREMGenerator(gl);
    const storeEnv = new Scene();
    const disposables: { dispose: () => void }[] = [];
    const addBox = (size: [number, number, number], pos: [number, number, number], params: ConstructorParameters<typeof MeshStandardMaterial>[0]) => {
      const geo = new BoxGeometry(...size);
      const mat = new MeshStandardMaterial(params);
      const mesh = new Mesh(geo, mat);
      mesh.position.set(...pos);
      storeEnv.add(mesh);
      disposables.push(geo, mat);
    };
    // Warm-slate floor bounce, parallel ceiling LED strips, cool entrance daylight glass, neutral plaster bounce cards
    addBox([16, 0.2, 16], [0, -1.6, 0], { color: '#39403a', roughness: 0.92 });
    addBox([10, 0.12, 1.35], [0, 4.2, -2.1], { color: '#fff8ea', emissive: '#fff3d6', emissiveIntensity: 1.85 });
    addBox([10, 0.12, 1.35], [0, 4.2, 2.1], { color: '#fff8ea', emissive: '#fff3d6', emissiveIntensity: 1.85 });
    addBox([11, 3.2, 0.18], [0, 1.6, 6.4], { color: '#cfe8ff', emissive: '#b9e0ff', emissiveIntensity: 1.35 });
    addBox([0.18, 4.4, 13], [-7, 1.5, 0], { color: '#dfdacf', emissive: '#eae5d8', emissiveIntensity: 0.45 });
    addBox([0.18, 4.4, 13], [7, 1.5, 0], { color: '#dfdacf', emissive: '#eae5d8', emissiveIntensity: 0.45 });

    const renderTarget = pmrem.fromScene(storeEnv, 0.035);
    disposables.forEach(d => d.dispose());
    const prevEnv = scene.environment;
    scene.environment = renderTarget.texture;
    invalidate();
    return () => {
      scene.environment = prevEnv;
      renderTarget.dispose();
      pmrem.dispose();
    };
  }, [gl, scene, invalidate]);
  useEffect(() => {
    if (scene) scene.environmentIntensity = observationView ? 0.42 : fullBright ? 0.78 : 0.42;
    if (gl && typeof gl === 'object' && 'toneMappingExposure' in gl) {
      (gl as { toneMappingExposure: number }).toneMappingExposure = observationView ? 1.04 : fullBright ? 1.08 : 0.98;
    }
    invalidate();
  }, [gl, scene, observationView, fullBright, invalidate]);
  return null;
}

function StoreEffects({ enabled }: { enabled: boolean }) {
  const { gl } = useThree();
  const hasWebGL = Boolean(gl && typeof (gl as { getContext?: unknown }).getContext === 'function');
  useEffect(() => {
    if (!enabled || !hasWebGL) return;
    const prevToneMapping = gl.toneMapping;
    gl.toneMapping = NoToneMapping;
    return () => { gl.toneMapping = prevToneMapping ?? ACESFilmicToneMapping; };
  }, [enabled, hasWebGL, gl]);
  if (!enabled || !hasWebGL) return null;
  return (
    <EffectComposer multisampling={0} enableNormalPass={false}>
      <N8AO halfRes aoRadius={0.34} distanceFalloff={0.8} intensity={1.18} aoSamples={4} denoiseSamples={2} denoiseRadius={6} />
      <Bloom mipmapBlur levels={3} luminanceThreshold={1.4} intensity={0.16} />
      <BrightnessContrast brightness={-0.015} contrast={0.08} />
      <HueSaturation saturation={0.16} />
      <FXAA />
      <ToneMapping mode={ToneMappingMode.ACES_FILMIC} />
    </EffectComposer>
  );
}

function Wall({ segment, height, cutaway, fullBright, hideShadowStrip, wallTex }: { segment: WallSegment; height: number; cutaway: boolean; fullBright: boolean; hideShadowStrip?: boolean; wallTex: Texture | null }) {
  const group = useRef<Group>(null);
  const { gl } = useThree();
  const [ax, az] = segment.start, [bx, bz] = segment.end;
  const cx = (ax + bx) / 2, cz = (az + bz) / 2, length = Math.hypot(bx - ax, bz - az);
  useFrame(({ camera }) => {
    if (!group.current) return;
    const nextVisible = !cutaway || (camera.position.x - cx) * segment.outward[0] + (camera.position.z - cz) * segment.outward[1] < 0.05;
    if (group.current.visible !== nextVisible) {
      group.current.visible = nextVisible;
      if (!fullBright && !hideShadowStrip && gl && 'shadowMap' in gl && gl.shadowMap) gl.shadowMap.needsUpdate = true;
    }
  });
  return <group position={[cx, 0, cz]} rotation={[0, -Math.atan2(bz - az, bx - ax), 0]}>
    {!segment.opening && <>
      <Block size={[length + 0.018, 0.095, 0.138]} at={[0, 0.0475, 0]} color="#7f857b" roughness={0.5} metalness={0.14} />
      <Block size={[length + 0.015, 0.04, 0.132]} at={[0, 0.115, 0]} color="#9fa194" roughness={0.58} metalness={0.08} />
      {!hideShadowStrip && <mesh position={[0, 0.004, 0]} rotation={[-Math.PI / 2, 0, 0]} raycast={() => {}}>
        <planeGeometry args={[length + 0.04, 0.34]} />
        <meshBasicMaterial color="#1b211b" transparent opacity={fullBright ? 0.04 : 0.14} depthWrite={false} />
      </mesh>}
    </>}
    <group ref={group} userData={{ observationWall: true }}>
      {segment.opening
        ? <>
          <Block size={[length, Math.max(0.06, height - 2.4), 0.12]} at={[0, 2.4 + Math.max(0.06, height - 2.4) / 2, 0]} color={wallTex ? '#f3f1e7' : '#e1dfd3'} map={wallTex} roughness={0.86} />
          <Block size={[length + 0.02, 0.045, 0.14]} at={[0, 2.4, 0]} color="#6c7a74" roughness={0.38} metalness={0.42} />
        </>
        : segment.window
          ? (() => {
            const sillH = Math.max(0.14, Math.min(height - 0.6, segment.window.sillM));
            const winH = Math.max(0.4, Math.min(height - sillH - 0.12, segment.window.heightM));
            const headBase = sillH + winH;
            const headH = Math.max(0.06, height - headBase);
            return <>
              {sillH > 0.14 && (
                <Block size={[length + 0.015, sillH - 0.135, 0.12]} at={[0, 0.135 + (sillH - 0.135) / 2, 0]} color={wallTex ? '#f8f6ed' : '#e8e5d9'} map={wallTex} roughness={0.86} />
              )}
              <Block size={[length + 0.02, 0.045, 0.145]} at={[0, sillH, 0]} color="#6c7a74" roughness={0.38} metalness={0.42} />
              <Block size={[length + 0.02, 0.045, 0.145]} at={[0, headBase, 0]} color="#6c7a74" roughness={0.38} metalness={0.42} />
              <mesh position={[0, sillH + winH / 2, 0]} raycast={() => {}}>
                <boxGeometry args={[Math.max(0.1, length - 0.04), winH, 0.035]} />
                <meshStandardMaterial color="#b7dff0" transparent opacity={0.38} roughness={0.12} metalness={0.25} depthWrite={false} />
              </mesh>
              <Block size={[length + 0.015, headH, 0.12]} at={[0, headBase + headH / 2, 0]} color={wallTex ? '#f8f6ed' : '#e8e5d9'} map={wallTex} roughness={0.86} />
              <Block size={[length + 0.028, 0.048, 0.156]} at={[0, height, 0]} color="#c2bfb0" roughness={0.62} metalness={0.08} />
            </>;
          })()
          : <>
            <Block size={[length + 0.015, height - 0.135, 0.12]} at={[0, (height + 0.135) / 2, 0]} color={wallTex ? '#f8f6ed' : '#e8e5d9'} map={wallTex} roughness={0.86} />
            <Block size={[length + 0.028, 0.048, 0.156]} at={[0, height, 0]} color="#c2bfb0" roughness={0.62} metalness={0.08} />
          </>}
    </group>
  </group>;
}

function signedPolyArea2D(pts: ReadonlyArray<readonly [number, number]>): number {
  let sum = 0;
  for (let i = 0; i < pts.length; i++) {
    const [ax, ay] = pts[i];
    const [bx, by] = pts[(i + 1) % pts.length];
    sum += ax * by - bx * ay;
  }
  return sum / 2;
}

function punchStairHoles(baseShape: Shape, layout: Layout, stairs: readonly Obstacle[]): Shape {
  if (!stairs.length) return baseShape;
  const outer2D = floorOutline(layout).map(([px, py]): [number, number] => [px, -py]);
  const outerSign = Math.sign(signedPolyArea2D(outer2D)) || -1;
  for (const st of stairs) {
    const cx = st.x + st.w / 2;
    const cy = st.y + st.h / 2;
    const scale = Math.max(0.65, Math.min((st.w - 0.08) / Math.max(0.2, st.w), (st.h - 0.08) / Math.max(0.2, st.h)));
    const hole2D = obsPoly(st).map(([px, py]): [number, number] => [
      cx + (px - cx) * scale,
      -(cy + (py - cy) * scale),
    ]);
    const holeSign = Math.sign(signedPolyArea2D(hole2D)) || 1;
    if (holeSign === outerSign) hole2D.reverse();
    const path = new Path();
    path.moveTo(hole2D[0][0], hole2D[0][1]);
    hole2D.slice(1).forEach(([hx, hy]) => path.lineTo(hx, hy));
    path.closePath();
    baseShape.holes.push(path);
  }
  return baseShape;
}

const FloorExteriorShell = memo(function FloorExteriorShell({
  layout,
  yBase,
  wallTex,
  topHoles,
}: {
  layout: Layout;
  yBase: number;
  wallTex: Texture | null;
  topHoles?: Obstacle[];
}) {
  const baseShape = useMemo(() => floorShape(layout), [layout.widthM, layout.heightM, layout.floorPolygon]);
  const topShape = useMemo(
    () => (topHoles?.length ? punchStairHoles(floorShape(layout), layout, topHoles) : baseShape),
    [baseShape, layout, topHoles]
  );
  const walls = useMemo(() => wallSegments(layout), [layout.widthM, layout.heightM, layout.floorPolygon, layout.obstacles, layout.windows]);
  const h = ceilingHeightFor(layout);

  return (
    <group position={[0, yBase, 0]}>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.14, 0]} receiveShadow raycast={() => {}}>
        <extrudeGeometry args={[baseShape, { depth: 0.138, bevelEnabled: true, bevelThickness: 0.01, bevelSize: 0.01, bevelSegments: 1 }]} />
        <meshStandardMaterial color="#c4c1b2" side={DoubleSide} roughness={0.9} metalness={0.05} />
      </mesh>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, h - 0.14, 0]} receiveShadow raycast={() => {}}>
        <extrudeGeometry args={[topShape, { depth: 0.14, bevelEnabled: false }]} />
        <meshStandardMaterial color="#b7b4a5" side={DoubleSide} roughness={0.88} metalness={0.06} />
      </mesh>
      {walls.map((segment, i) => {
        const [ax, az] = segment.start, [bx, bz] = segment.end;
        const cx = (ax + bx) / 2, cz = (az + bz) / 2;
        const length = Math.hypot(bx - ax, bz - az);
        return (
          <group key={i} position={[cx, 0, cz]} rotation={[0, -Math.atan2(bz - az, bx - ax), 0]}>
            <Block size={[length + 0.018, 0.1, 0.14]} at={[0, 0.05, 0]} color="#767c72" roughness={0.55} metalness={0.12} />
            <Block size={[length + 0.016, Math.max(0.2, h - 0.1), 0.128]} at={[0, (h + 0.1) / 2, 0]} color={wallTex ? '#e7e4d7' : '#dbd8cb'} map={wallTex} roughness={0.86} />
            <Block size={[length + 0.03, 0.06, 0.165]} at={[0, h, 0]} color="#b4b1a2" roughness={0.65} metalness={0.08} />
            {segment.opening && (
              <Block size={[Math.max(0.3, length - 0.08), Math.min(2.25, h - 0.25), 0.148]} at={[0, Math.min(2.25, h - 0.25) / 2 + 0.05, 0]} color="#2b3734" roughness={0.34} metalness={0.28} />
            )}
          </group>
        );
      })}
    </group>
  );
});

const DORI_3D_COLOR: Record<string, string> = {
  identification: 'rgba(22,163,74,.62)',
  recognition: 'rgba(132,204,22,.58)',
  observation: 'rgba(250,204,21,.58)',
  detection: 'rgba(249,115,22,.60)',
  blind: 'rgba(220,38,38,.56)',
};

function FloorOverlay({ layout, cells, view, showGrid, riskFilter, observationView }: Pick<StoreSceneProps, 'layout' | 'cells' | 'view' | 'showGrid' | 'riskFilter' | 'observationView'>) {
  const texture = useMemo(() => {
    const scale = Math.min(80, 1024 / Math.max(layout.widthM, layout.heightM));
    const canvas = document.createElement('canvas');
    canvas.width = Math.ceil(layout.widthM * scale); canvas.height = Math.ceil(layout.heightM * scale);
    const context = canvas.getContext('2d');
    if (!context) return null;
    context.scale(canvas.width / layout.widthM, canvas.height / layout.heightM);
    context.beginPath();
    floorOutline(layout).forEach(([x, y], i) => i ? context.lineTo(x, y) : context.moveTo(x, y));
    context.closePath(); context.clip();
    const g = layout.gridM;
    const byPos = view === 'risk' ? new Map(cells.map((cell) => [`${cell.r}_${cell.c}`, cell])) : null;
    if (view !== 'off') for (const cell of cells) {
      if (cell.solid) continue;
      const band = priorityBand(cell.w);
      if (view === 'risk' && riskFilter && band !== riskFilter) continue;
      const x0 = cell.c * g, y0 = cell.r * g;
      if (view === 'dori') {
        context.fillStyle = DORI_3D_COLOR[cell.dori] ?? DORI_COLOR[cell.dori];
        context.fillRect(x0, y0, g, g);
        if (cell.headOnly) {
          context.beginPath();
          context.moveTo(x0, y0 + g);
          context.lineTo(x0 + g, y0);
          context.moveTo(x0, y0 + g * 0.5);
          context.lineTo(x0 + g * 0.5, y0);
          context.moveTo(x0 + g * 0.5, y0 + g);
          context.lineTo(x0 + g, y0 + g * 0.5);
          context.strokeStyle = 'rgba(217,119,6,.82)';
          context.lineWidth = Math.max(0.015, g * 0.04);
          context.stroke();
        }
      } else {
        context.fillStyle = cell.w < 2 ? 'rgba(134,164,170,0.16)' : riskColor(cell.w).replace(/,([\d.]+)\)$/, (_, a) => `,${Math.min(0.82, parseFloat(a) * 1.45).toFixed(3)})`);
        context.fillRect(x0, y0, g, g);
      }
    }
    if (view === 'risk' && byPos) {
      context.beginPath();
      for (const cell of cells) {
        if (cell.solid) continue;
        const right = byPos.get(`${cell.r}_${cell.c + 1}`);
        const below = byPos.get(`${cell.r + 1}_${cell.c}`);
        if (right && !right.solid && priorityBand(cell.w) !== priorityBand(right.w)) {
          context.moveTo((cell.c + 1) * g, cell.r * g);
          context.lineTo((cell.c + 1) * g, (cell.r + 1) * g);
        }
        if (below && !below.solid && priorityBand(cell.w) !== priorityBand(below.w)) {
          context.moveTo(cell.c * g, (cell.r + 1) * g);
          context.lineTo((cell.c + 1) * g, (cell.r + 1) * g);
        }
      }
      context.strokeStyle = 'rgba(112,92,58,.55)';
      context.lineWidth = Math.max(0.018, g * 0.045);
      context.stroke();
    }
    if (showGrid && !observationView) {
      context.strokeStyle = '#7b837322'; context.lineWidth = 0.009;
      context.beginPath();
      for (let x = 0; x <= layout.widthM; x += layout.gridM) { context.moveTo(x, 0); context.lineTo(x, layout.heightM); }
      for (let y = 0; y <= layout.heightM; y += layout.gridM) { context.moveTo(0, y); context.lineTo(layout.widthM, y); }
      context.stroke();
    }
    const result = new CanvasTexture(canvas); result.colorSpace = SRGBColorSpace;
    return result;
  }, [layout.widthM, layout.heightM, layout.gridM, layout.floorPolygon, cells, view, showGrid, riskFilter, observationView]);
  useEffect(() => () => texture?.dispose(), [texture]);
  return texture && <mesh userData={{ observationSkipDepth: true }} rotation={[-Math.PI / 2, 0, 0]} position={[layout.widthM / 2, 0.012, layout.heightM / 2]} raycast={() => {}}>
    <planeGeometry args={[layout.widthM, layout.heightM]} />
    {observationView
      ? <meshStandardMaterial map={texture} emissive="#ffffff" emissiveMap={texture} emissiveIntensity={0.22} roughness={0.95} metalness={0} transparent depthWrite={false} polygonOffset polygonOffsetFactor={-1} />
      : <meshBasicMaterial map={texture} transparent depthWrite={false} polygonOffset polygonOffsetFactor={-1} />}
  </mesh>;
}

/** A footprint-clipped plane that is only interactive while placing a camera. */
export function CeilingGrid({ layout, placing, onAdd }: { layout: Layout; placing: boolean; onAdd?: StoreSceneProps['onAddCamera'] }) {
  const shape = useMemo(() => floorShape(layout), [layout.widthM, layout.heightM, layout.floorPolygon]);
  const grid = useMemo(() => {
    const canvas = document.createElement('canvas'); canvas.width = 64; canvas.height = 64;
    const context = canvas.getContext('2d');
    if (!context) return null;
    context.clearRect(0, 0, 64, 64);
    context.strokeStyle = '#63857b'; context.lineWidth = 1.5;
    context.beginPath(); context.moveTo(0, 64); context.lineTo(0, 0); context.lineTo(64, 0); context.stroke();
    const texture = new CanvasTexture(canvas); texture.wrapS = texture.wrapT = RepeatWrapping;
    texture.repeat.set(1 / Math.max(0.5, layout.gridM), 1 / Math.max(0.5, layout.gridM));
    texture.colorSpace = SRGBColorSpace; return texture;
  }, [layout.gridM]);
  useEffect(() => () => grid?.dispose(), [grid]);
  return <mesh name="ceiling-placement-grid" rotation={[-Math.PI / 2, 0, 0]} position={[0, ceilingHeightFor(layout) + 0.006, 0]}
    {...(!placing ? { raycast: () => {} } : {})}
    onClick={event => {
      if (!placing) return;
      event.stopPropagation();
      if (event.delta <= 5) onAdd?.(event.point.x, event.point.z, 'ceiling');
    }}>
    <shapeGeometry args={[shape]} />
    <meshBasicMaterial map={grid} color={placing ? '#a6c9bb' : '#d4e3d9'} transparent opacity={placing ? 0.3 : 0.16} depthWrite={false} side={DoubleSide} />
  </mesh>;
}

function CameraFrustum({ camera, layout }: { camera: Camera; layout: Layout }) {
  const { edgeGeometry, volumeGeometry } = useMemo(() => {
    const { position, direction } = cameraPose(camera, layout);
    const { right, up } = cameraBasis(camera);
    const distance = Math.min(camera.range, 5);
    const halfW = Math.tan(camera.fov * Math.PI / 360) * distance;
    const halfH = Math.tan(cameraProjection(camera).vfov * Math.PI / 360) * distance;
    const center = position.clone().addScaledVector(direction, distance);
    const corners = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([x, y]) => center.clone().addScaledVector(right, halfW * x).addScaledVector(up, halfH * y));
    const edgePositions = corners.flatMap((corner, i) => [...position.toArray(), ...corner.toArray(), ...corner.toArray(), ...corners[(i + 1) % 4].toArray()]);
    const facePositions = corners.flatMap((corner, i) => [...position.toArray(), ...corner.toArray(), ...corners[(i + 1) % 4].toArray()]);
    return {
      edgeGeometry: new BufferGeometry().setAttribute('position', new Float32BufferAttribute(edgePositions, 3)),
      volumeGeometry: new BufferGeometry().setAttribute('position', new Float32BufferAttribute(facePositions, 3)),
    };
  }, [camera, layout]);
  useEffect(() => () => { edgeGeometry.dispose(); volumeGeometry.dispose(); }, [edgeGeometry, volumeGeometry]);
  return <group raycast={() => {}}>
    <mesh geometry={volumeGeometry} raycast={() => {}}>
      <meshBasicMaterial color="#b88450" transparent opacity={0.08} depthWrite={false} side={DoubleSide} />
    </mesh>
    <lineSegments geometry={edgeGeometry} raycast={() => {}}>
      <lineBasicMaterial color="#a36b3f" transparent opacity={0.65} depthWrite={false} />
    </lineSegments>
  </group>;
}

interface RegisteredLodItem {
  id: string;
  x: number;
  y: number;
  z: number;
  radius: number;
  forceVisible: boolean;
  maxDistScale: number;
  lod0Ref: MutableRefObject<Group | null>;
  visible: boolean;
}

const VisibilityRegistryContext = createContext<{
  register: (item: RegisteredLodItem) => () => void;
} | null>(null);

const _lodFrustum = new Frustum();
const _lodProjMatrix = new Matrix4();
const _lodSphere = new Sphere();
let _lodFrameStamp = -1;

function LodObject3D({
  id,
  x,
  y,
  z,
  radius = 1.5,
  forceVisible = false,
  maxDistScale = 1,
  children,
}: {
  id: string;
  x: number;
  y: number;
  z: number;
  radius?: number;
  forceVisible?: boolean;
  maxDistScale?: number;
  children: ReactNode;
}) {
  const registry = useContext(VisibilityRegistryContext);
  const lod0Ref = useRef<Group>(null);

  const itemRef = useRef<RegisteredLodItem>({
    id,
    x,
    y,
    z,
    radius,
    forceVisible,
    maxDistScale,
    lod0Ref,
    visible: true,
  });
  itemRef.current.x = x;
  itemRef.current.y = y;
  itemRef.current.z = z;
  itemRef.current.radius = radius;
  itemRef.current.forceVisible = forceVisible;
  itemRef.current.maxDistScale = maxDistScale;

  useLayoutEffect(() => {
    if (!registry) return;
    return registry.register(itemRef.current);
  }, [registry]);

  return <group ref={lod0Ref}>{children}</group>;
}

function AdaptiveDprController({
  enabled,
  maxDpr,
}: {
  enabled: boolean;
  maxDpr: number;
}) {
  const { gl, invalidate } = useThree();
  const deviceDprRef = useRef(
    typeof window !== 'undefined' ? Math.max(1, window.devicePixelRatio || 1) : 1
  );
  const idleTargetDpr = Math.min(deviceDprRef.current, maxDpr);

  useEffect(() => {
    gl.setPixelRatio?.(idleTargetDpr);
    invalidate?.();
  }, [enabled, idleTargetDpr, gl, invalidate]);

  return null;
}

const FloorItems3D = memo(function FloorItems3D({
  visibleObstacles,
  visiblePeople,
  layout,
  outline,
  wallHeight,
  yBase,
  worldOffsetY,
  stairDirection,
  openBelow,
  hideDownSteps,
  lowerDrop,
  upRise,
  productLimit,
  productCount,
  showProductsAll,
  observationView,
  animatePeople,
  stage,
  woodTex,
  shadowTex,
  selectedObsId,
  selectedPersonId,
  canMoveObs,
  canMovePerson,
  obsSelect,
  onMoveObstacle,
  onMovePerson,
  onInteraction,
}: {
  visibleObstacles: Obstacle[];
  visiblePeople: Person[];
  layout: Layout;
  outline: ReturnType<typeof floorOutline>;
  wallHeight: number;
  yBase: number;
  worldOffsetY: number;
  stairDirection: StairDirection;
  openBelow: boolean;
  hideDownSteps: boolean;
  lowerDrop?: number;
  upRise: number;
  productLimit: number;
  productCount: number;
  showProductsAll: boolean;
  observationView: boolean;
  animatePeople: boolean;
  stage: number;
  woodTex: Texture | null;
  shadowTex: Texture | null;
  selectedObsId: string | null;
  selectedPersonId: string | null;
  canMoveObs: boolean;
  canMovePerson: boolean;
  obsSelect: (selection: Selection) => void;
  onMoveObstacle?: StoreSceneProps['onMoveObstacle'];
  onMovePerson?: StoreSceneProps['onMovePerson'];
  onInteraction: (active: boolean) => void;
}) {
  const batchedFloorStock = useMemo<ShelfStock>(() => {
    if (!showProductsAll || productCount <= 0) {
      return { cartons: [], bottles: [], caps: [], labels: [], accents: [], itemCount: 0 };
    }
    const items: ObstacleProductBatchItem[] = [];
    for (let idx = 0; idx < visibleObstacles.length && idx < productCount; idx++) {
      const o = visibleObstacles[idx];
      if (o.id === selectedObsId) continue;
      const spec = getFixtureProductSpec(o, outline, layout.obstacles);
      if (!spec) continue;
      const stock = buildShelfStock(
        spec.w,
        spec.d,
        spec.shelfYs,
        spec.thickness,
        spec.oneSided,
        productLimit,
        spec.tiers,
        spec.dividerCount
      );
      if (stock.itemCount > 0) {
        items.push({ stock, cx: spec.cx, cz: spec.cz, yaw: spec.yaw, offsetZ: spec.offsetZ });
      }
    }
    return mergeFloorShelfStock(items);
  }, [showProductsAll, productCount, visibleObstacles, selectedObsId, outline, layout.obstacles, productLimit]);

  const floorPriceTags = useMemo(
    () => buildFloorPriceTags(visibleObstacles, outline, layout.obstacles, selectedObsId),
    [visibleObstacles, outline, layout.obstacles, selectedObsId],
  );

  return (
    <>
      <FloorShelfProducts3D stock={batchedFloorStock} />
      <FloorShelfPriceTags3D tags={floorPriceTags} />
      {visibleObstacles.map((o, idx) => {
        const centerY = Math.max(0.8, o.elev / 2);
        const isObsSelected = selectedObsId === o.id;
        const obsForce =
          o.fixture === 'stairs' ||
          o.fixture === 'partition' ||
          o.fixture === 'column' ||
          o.type === 'entrance' ||
          isObsSelected;
        return (
          <LodObject3D
            key={o.id}
            id={`obs-${o.id}`}
            x={o.x + o.w / 2}
            y={yBase + worldOffsetY + centerY}
            z={o.y + o.h / 2}
            radius={Math.hypot(o.w, o.h) * 0.55 + 1.0}
            forceVisible={obsForce}
          >
            <DraggableObject3D
              center={[o.x + o.w / 2, o.y + o.h / 2]}
              selection={{ kind: 'obs', id: o.id }}
              enabled={canMoveObs}
              onSelect={obsSelect}
              onMove={(x, y) => onMoveObstacle?.(o.id, x, y)}
              onInteraction={onInteraction}
            >
              <Fixture3D
                obstacle={o}
                outline={outline}
                obstacles={layout.obstacles}
                wallHeight={wallHeight}
                stairDirection={stairDirection}
                openBelow={openBelow}
                hideDownSteps={hideDownSteps}
                lowerDrop={lowerDrop}
                upRise={upRise}
                productLimit={productLimit}
                showProducts={isObsSelected && showProductsAll && idx < productCount}
                showPriceTags={isObsSelected}
                woodTex={woodTex}
                shadowTex={shadowTex}
                selected={isObsSelected}
                onSelect={obsSelect}
              />
            </DraggableObject3D>
          </LodObject3D>
        );
      })}
      {stage >= 1 && visiblePeople.map(person => {
        const isPersonSelected = selectedPersonId === person.id;
        return (
          <LodObject3D
            key={person.id}
            id={`person-${person.id}`}
            x={person.x}
            y={yBase + worldOffsetY + 0.9}
            z={person.y}
            radius={animatePeople ? 2.2 : 1.2}
            maxDistScale={0.95}
            forceVisible={isPersonSelected}
          >
            <DraggableObject3D
              center={[person.x, person.y]}
              selection={{ kind: 'person', id: person.id }}
              enabled={canMovePerson}
              onSelect={obsSelect}
              onMove={(x, y) => onMovePerson?.({ ...person, x, y })}
              onInteraction={onInteraction}
            >
              <PersonModel3D
                person={person}
                obstacles={layout.obstacles}
                layout={layout}
                animate={animatePeople}
                shadowTex={shadowTex}
                hideShadow={observationView}
                selected={isPersonSelected}
                onSelect={obsSelect}
              />
            </DraggableObject3D>
          </LodObject3D>
        );
      })}
    </>
  );
});

const FloorLevel3D = memo(function FloorLevel3D({
  floor,
  floorIndex,
  totalFloors,
  yBase,
  worldOffsetY,
  floorVisible,
  isActive,
  lowerDrop,
  upRise,
  openBelow,
  hideDownSteps,
  navMode,
  cameraView,
  observationView,
  animatePeople,
  view,
  showGrid,
  showAnchors,
  riskFilter,
  focusCell,
  selected,
  cutaway,
  fullBright,
  showCeilingGrid,
  placingCamera,
  canMove,
  stage,
  effShelfDist,
  lodScale,
  showProductsEnabled,
  streamGradually = false,
  showPerfStats,
  onPerfStats,
  floorTex,
  floorRoughTex,
  wallTex,
  woodTex,
  ceilingTex,
  shadowTex,
  onSelect,
  onCameraView,
  onMoveObstacle,
  onMoveCamera,
  onMovePerson,
  onAddCamera,
  onInteraction,
}: {
  floor: Floor3DData;
  floorIndex: number;
  totalFloors: number;
  yBase: number;
  worldOffsetY: number;
  floorVisible: boolean;
  isActive: boolean;
  lowerDrop?: number;
  upRise: number;
  openBelow: boolean;
  hideDownSteps: boolean;
  navMode: NavigationMode;
  cameraView: Camera | null;
  observationView: boolean;
  animatePeople?: boolean;
  view: ViewMode;
  showGrid: boolean;
  showAnchors: boolean;
  riskFilter: PriorityBand | null;
  focusCell: { r: number; c: number } | null;
  selected: Selection;
  cutaway: boolean;
  fullBright: boolean;
  showCeilingGrid: boolean;
  placingCamera: boolean;
  canMove: boolean;
  stage: number;
  effShelfDist: number;
  lodScale: number;
  showProductsEnabled: boolean;
  streamGradually?: boolean;
  showPerfStats?: boolean;
  onPerfStats?: (stats: RenderPerfStats) => void;
  floorTex: Texture | null;
  floorRoughTex: Texture | null;
  wallTex: Texture | null;
  woodTex: Texture | null;
  ceilingTex: Texture | null;
  shadowTex: Texture | null;
  onSelect: StoreSceneProps['onSelect'];
  onCameraView: StoreSceneProps['onCameraView'];
  onMoveObstacle?: StoreSceneProps['onMoveObstacle'];
  onMoveCamera?: StoreSceneProps['onMoveCamera'];
  onMovePerson?: StoreSceneProps['onMovePerson'];
  onAddCamera?: StoreSceneProps['onAddCamera'];
  onInteraction: (active: boolean) => void;
}) {
  const { layout, people, cells } = floor;
  const stairDirection = stairDirectionForFloor(floorIndex, totalFloors);
  const activeStairs = useMemo(
    () => layout.obstacles.filter((o) => o.fixture === 'stairs'),
    [layout.obstacles]
  );
  const shape = useMemo(() => {
    const s = floorShape(layout);
    return (stairDirection === 'down' || stairDirection === 'both') && !cameraView
      ? punchStairHoles(s, layout, activeStairs)
      : s;
  }, [layout, stairDirection, activeStairs, cameraView]);
  const ceilingShape = useMemo(() => {
    const s = floorShape(layout);
    return (stairDirection === 'up' || stairDirection === 'both') && floorIndex + 1 < totalFloors && !cameraView
      ? punchStairHoles(s, layout, activeStairs)
      : s;
  }, [layout, stairDirection, floorIndex, totalFloors, activeStairs, cameraView]);
  const outline = useMemo(() => floorOutline(layout), [layout.widthM, layout.heightM, layout.floorPolygon]);
  const walls = useMemo(() => wallSegments(layout), [layout.widthM, layout.heightM, layout.floorPolygon, layout.obstacles, layout.windows]);
  const anchors = useMemo(
    () => (isActive && showAnchors ? wallAnchors(layout.widthM, layout.heightM, Math.max(0.5, layout.gridM), layout.floorPolygon) : []),
    [isActive, showAnchors, layout.widthM, layout.heightM, layout.gridM, layout.floorPolygon]
  );
  const wallHeight = ceilingHeightFor(layout);
  const productLimit = Number.POSITIVE_INFINITY;
  const totalObs = layout.obstacles.length;
  const visibleCount = stage >= 3 ? totalObs : stage === 2 ? Math.ceil(totalObs * 0.55) : stage === 1 ? Math.ceil(totalObs * 0.25) : 0;
  const productCount = stage >= 6 ? totalObs : stage === 5 ? Math.ceil(totalObs * 0.68) : stage === 4 ? Math.ceil(totalObs * 0.34) : 0;
  const shouldStream = Boolean(streamGradually) && import.meta.env.MODE !== 'test';
  const fullyStreamedRef = useRef(!shouldStream);
  const [streamBudget, setStreamBudget] = useState<{ obs: number; people: number; extras: boolean }>(() =>
    shouldStream ? { obs: 0, people: 0, extras: false } : { obs: Infinity, people: Infinity, extras: true }
  );
  useEffect(() => {
    if (!shouldStream) {
      fullyStreamedRef.current = true;
      setStreamBudget((cur) => (cur.extras && !Number.isFinite(cur.obs) ? cur : { obs: Infinity, people: Infinity, extras: true }));
      return;
    }
    if (fullyStreamedRef.current) return;
    let cancelled = false;
    let timer = 0;
    const totalNonStair = layout.obstacles.reduce((n, o) => (o.fixture === 'stairs' ? n : n + 1), 0);
    const totalPeople = people.length;
    const tick = () => {
      if (cancelled || fullyStreamedRef.current) return;
      let done = false;
      startTransition(() => {
        setStreamBudget((cur) => {
          if (cur.obs < totalNonStair) {
            return { obs: Math.min(totalNonStair, cur.obs + 6), people: cur.people, extras: false };
          }
          if (cur.people < totalPeople) {
            return { obs: cur.obs, people: Math.min(totalPeople, cur.people + 4), extras: false };
          }
          done = true;
          fullyStreamedRef.current = true;
          return { obs: Infinity, people: Infinity, extras: true };
        });
      });
      if (!done && !fullyStreamedRef.current) {
        timer = window.setTimeout(tick, 70);
      }
    };
    timer = window.setTimeout(tick, 70);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [shouldStream, layout.obstacles, people.length]);

  const visibleObstacles = useMemo(() => {
    const base = visibleCount >= totalObs ? layout.obstacles : layout.obstacles.slice(0, visibleCount);
    if (!shouldStream || fullyStreamedRef.current || streamBudget.obs >= totalObs) return base;
    let nonStairSeen = 0;
    return base.filter((o) => {
      if (o.fixture === 'stairs') return true;
      nonStairSeen += 1;
      return nonStairSeen <= streamBudget.obs;
    });
  }, [layout.obstacles, visibleCount, shouldStream, streamBudget.obs, totalObs]);
  const visiblePeople = useMemo(() => {
    if (!shouldStream || fullyStreamedRef.current || streamBudget.people >= people.length) return people;
    return people.slice(0, streamBudget.people);
  }, [people, shouldStream, streamBudget.people]);
  const extrasReady = !shouldStream || fullyStreamedRef.current || streamBudget.extras;
  const selectedCamera = isActive && selected?.kind === 'cam' ? layout.cameras.find(c => c.id === selected.id) : undefined;
  const ceilingVisible = Boolean(cameraView) || navMode === 'walk' || navMode === 'freecam' || !isActive;
  const floorCutaway = isActive && !cameraView && cutaway && navMode === 'orbit';
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;
  const onCameraViewRef = useRef(onCameraView);
  onCameraViewRef.current = onCameraView;
  const isActiveRef = useRef(isActive);
  isActiveRef.current = isActive;
  const navModeRef = useRef(navMode);
  navModeRef.current = navMode;
  const obsSelect = useCallback((selection: Selection) => {
    if (isActiveRef.current && navModeRef.current === 'orbit') onSelectRef.current(selection);
  }, []);
  const stableCameraView = useCallback((id: string) => {
    onCameraViewRef.current(id);
  }, []);

  const ledColsX = Math.max(1, Math.min(3, Math.floor(layout.widthM / 3.8)));
  const ledColsZ = Math.max(1, Math.min(2, Math.floor(layout.heightM / 3.8)));
  const itemsRef = useRef<Map<string, RegisteredLodItem>>(new Map());
  const registryValue = useMemo(() => ({
    register: (item: RegisteredLodItem) => {
      itemsRef.current.set(item.id, item);
      return () => {
        if (itemsRef.current.get(item.id) === item) itemsRef.current.delete(item.id);
      };
    },
  }), []);
  const fpsAvgMsRef = useRef(16.7);
  const lastStatsSentRef = useRef(0);

  useFrame(({ camera, gl }, delta) => {
    if (!floorVisible) return;
    const forceFull3D = Boolean(cameraView) || observationView;
    const me = camera.matrixWorldInverse.elements;
    const pe = camera.projectionMatrix.elements;
    const stamp = me[0] + me[5] * 3 + me[10] * 5 + me[12] * 13 + me[13] * 17 + me[14] * 19 + pe[0] * 7 + pe[5] * 11;
    if (stamp !== _lodFrameStamp) {
      _lodFrameStamp = stamp;
      _lodProjMatrix.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
      _lodFrustum.setFromProjectionMatrix(_lodProjMatrix);
    }
    let lod0 = 0;
    let culled = 0;

    itemsRef.current.forEach((item) => {
      let show = true;
      if (!forceFull3D && !item.forceVisible) {
        _lodSphere.center.set(item.x, item.y, item.z);
        _lodSphere.radius = item.radius;
        if (!_lodFrustum.intersectsSphere(_lodSphere)) {
          show = false;
        } else {
          const effD = effShelfDist * item.maxDistScale * lodScale;
          if (Number.isFinite(effD)) {
            const dist = camera.position.distanceTo(_lodSphere.center);
            const limit = item.visible ? effD * 1.05 : effD;
            show = dist <= limit;
          }
        }
      }
      item.visible = show;
      if (item.lod0Ref.current) item.lod0Ref.current.visible = show;
      if (show) lod0++;
      else culled++;
    });

    if (isActive && showPerfStats && onPerfStats) {
      const dtMs = Math.min(100, Math.max(1, delta * 1000));
      fpsAvgMsRef.current = fpsAvgMsRef.current * 0.82 + dtMs * 0.18;
      const now = performance.now();
      if (now - lastStatsSentRef.current >= 250) {
        lastStatsSentRef.current = now;
        onPerfStats({
          fps: Math.min(120, Math.round(1000 / Math.max(4, fpsAvgMsRef.current))),
          drawCalls: gl.info?.render?.calls ?? 0,
          triangles: gl.info?.render?.triangles ?? 0,
          lod0,
          lod1: 0,
          lod2: 0,
          culled,
          occluded: 0,
          dpr: typeof gl.getPixelRatio === 'function' ? gl.getPixelRatio() : 1,
        });
      }
    }
  });

  return (
    <VisibilityRegistryContext.Provider value={registryValue}>
    <group position={[0, yBase, 0]} visible={floorVisible}>
      <mesh
        rotation={[-Math.PI / 2, 0, 0]}
        position={[0, -0.14, 0]}
        receiveShadow
        castShadow
        {...(!isActive || navMode !== 'orbit' ? { raycast: () => {} } : { onClick: (event) => { if (event.delta <= 5) onSelect(null); } })}
      >
        <extrudeGeometry args={[shape, { depth: 0.128, bevelEnabled: true, bevelThickness: 0.012, bevelSize: 0.012, bevelSegments: 2 }]} />
        <meshStandardMaterial color="#d6d4c5" side={DoubleSide} roughness={0.88} metalness={0.04} />
      </mesh>
      <mesh
        rotation={[-Math.PI / 2, 0, 0]}
        position={[0, 0.002, 0]}
        receiveShadow
        {...(!isActive || navMode !== 'orbit' ? { raycast: () => {} } : { onClick: (event) => { if (event.delta <= 5) onSelect(null); } })}
      >
        <shapeGeometry args={[shape]} />
        <meshStandardMaterial map={floorTex} roughnessMap={floorRoughTex} color={floorTex ? '#ffffff' : '#f3f0df'} roughness={0.62} metalness={0.08} />
      </mesh>
      {extrasReady && stage >= 1 && (view !== 'off' || (showGrid && !observationView)) && (
        <FloorOverlay layout={layout} cells={cells} view={view} showGrid={showGrid} riskFilter={riskFilter} observationView={observationView} />
      )}
      <group visible={ceilingVisible} userData={isActive ? { observationWall: true, physicalCeiling: true } : undefined}>
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, wallHeight, 0]} raycast={() => {}}>
          <shapeGeometry args={[ceilingShape]} />
          <meshStandardMaterial map={ceilingTex} color={ceilingTex ? '#ffffff' : '#eeecdf'} roughness={0.85} side={DoubleSide} />
        </mesh>
        {Array.from({ length: ledColsX }, (_, ix) =>
          Array.from({ length: ledColsZ }, (__, iz) => {
            const lx = ((ix + 0.5) * layout.widthM) / ledColsX;
            const lz = ((iz + 0.5) * layout.heightM) / ledColsZ;
            const hasCeilingStairHole = (stairDirection === 'up' || stairDirection === 'both') && floorIndex + 1 < totalFloors && !cameraView;
            const overlapsStair = hasCeilingStairHole && activeStairs.some((st) =>
              lx + 0.65 >= st.x - 0.15 &&
              lx - 0.65 <= st.x + st.w + 0.15 &&
              lz + 0.25 >= st.y - 0.15 &&
              lz - 0.25 <= st.y + st.h + 0.15
            );
            if (overlapsStair) return null;
            return (
              <Block key={`led-${ix}-${iz}`} size={[1.15, 0.02, 0.28]} at={[lx, wallHeight - 0.015, lz]} color="#fffef7" emissive="#fff7df" emissiveIntensity={0.75} roughness={0.2} />
            );
          })
        )}
      </group>
      {isActive && stage >= 3 && !cameraView && !observationView && (showCeilingGrid || placingCamera) && (
        <CeilingGrid layout={layout} placing={placingCamera} onAdd={onAddCamera} />
      )}
      {walls.map((wall, i) => (
        <Wall
          key={i}
          segment={wall}
          height={wallHeight}
          cutaway={floorCutaway}
          fullBright={fullBright}
          hideShadowStrip={!isActive || observationView}
          wallTex={wallTex}
        />
      ))}
      <FloorItems3D
        visibleObstacles={visibleObstacles}
        visiblePeople={visiblePeople}
        layout={layout}
        outline={outline}
        wallHeight={wallHeight}
        yBase={yBase}
        worldOffsetY={worldOffsetY}
        stairDirection={stairDirection}
        openBelow={openBelow}
        hideDownSteps={hideDownSteps}
        lowerDrop={lowerDrop}
        upRise={upRise}
        productLimit={productLimit}
        productCount={productCount}
        showProductsAll={Boolean(cameraView) || observationView || showProductsEnabled}
        observationView={observationView}
        animatePeople={Boolean(animatePeople) && isActive && !cameraView && !observationView && !canMove}
        stage={stage}
        woodTex={woodTex}
        shadowTex={shadowTex}
        selectedObsId={isActive && !observationView && selected?.kind === 'obs' ? selected.id : null}
        selectedPersonId={isActive && !observationView && selected?.kind === 'person' ? selected.id : null}
        canMoveObs={isActive && canMove && Boolean(onMoveObstacle)}
        canMovePerson={isActive && canMove && Boolean(onMovePerson)}
        obsSelect={obsSelect}
        onMoveObstacle={onMoveObstacle}
        onMovePerson={onMovePerson}
        onInteraction={onInteraction}
      />
      {extrasReady && stage >= 1 && !cameraView && !observationView && layout.cameras.map(c => {
        const isCamSelected = isActive && selected?.kind === 'cam' && selected.id === c.id;
        return (
          <LodObject3D
            key={c.id}
            id={`cam-${c.id}`}
            x={c.x}
            y={yBase + worldOffsetY + c.height}
            z={c.y}
            radius={1.0}
            maxDistScale={0.9}
            forceVisible={isCamSelected}
          >
            <DraggableObject3D
              center={[c.x, c.y]}
              planeHeight={c.height}
              selection={{ kind: 'cam', id: c.id }}
              enabled={isActive && canMove && cameraMount(c) === 'ceiling' && Boolean(onMoveCamera)}
              onSelect={obsSelect}
              onMove={(x, y) => onMoveCamera?.(c.id, x, y)}
              onInteraction={onInteraction}
            >
              <CameraModel3D
                camera={c}
                layout={layout}
                selected={isCamSelected}
                showLabel={isActive}
                onSelect={obsSelect}
                onCameraView={stableCameraView}
              />
            </DraggableObject3D>
          </LodObject3D>
        );
      })}
      {isActive && !cameraView && !observationView && selectedCamera && <CameraFrustum camera={selectedCamera} layout={layout} />}
      {isActive && !cameraView && !observationView && anchors.map(([x, z], i) => (
        <mesh key={i} position={[x, 0.03, z]} rotation={[-Math.PI / 2, 0, 0]} raycast={() => {}}>
          <circleGeometry args={[0.035, 8]} /><meshBasicMaterial color="#6a9790" />
        </mesh>
      ))}
      {isActive && focusCell && !cameraView && !observationView && (
        <mesh position={[(focusCell.c + 0.5) * layout.gridM, 0.025, (focusCell.r + 0.5) * layout.gridM]} rotation={[-Math.PI / 2, 0, 0]} raycast={() => {}}>
          <ringGeometry args={[layout.gridM * 0.5, layout.gridM * 0.64, 32]} /><meshBasicMaterial color="#ac4f37" />
        </mesh>
      )}
    </group>
    </VisibilityRegistryContext.Provider>
  );
});

const SLAB_GAP = 0.154;

export function StoreScene(props: StoreSceneProps) {
  const { layout, selected, cameraView } = props;
  const callbacksRef = useRef({
    onSelect: props.onSelect,
    onCameraView: props.onCameraView,
    onMoveObstacle: props.onMoveObstacle,
    onMoveCamera: props.onMoveCamera,
    onMovePerson: props.onMovePerson,
    onAddCamera: props.onAddCamera,
    onPerfStats: props.onPerfStats,
  });
  callbacksRef.current = {
    onSelect: props.onSelect,
    onCameraView: props.onCameraView,
    onMoveObstacle: props.onMoveObstacle,
    onMoveCamera: props.onMoveCamera,
    onMovePerson: props.onMovePerson,
    onAddCamera: props.onAddCamera,
    onPerfStats: props.onPerfStats,
  };
  const stableOnSelect = useCallback((sel: Selection) => callbacksRef.current.onSelect(sel), []);
  const stableOnCameraView = useCallback((id: string) => callbacksRef.current.onCameraView(id), []);
  const stableOnMoveObstacle = useMemo(
    () => (props.onMoveObstacle ? (id: string, x: number, y: number) => callbacksRef.current.onMoveObstacle?.(id, x, y) : undefined),
    [Boolean(props.onMoveObstacle)]
  );
  const stableOnMoveCamera = useMemo(
    () => (props.onMoveCamera ? (id: string, x: number, y: number) => callbacksRef.current.onMoveCamera?.(id, x, y) : undefined),
    [Boolean(props.onMoveCamera)]
  );
  const stableOnMovePerson = useMemo(
    () => (props.onMovePerson ? (person: Person) => callbacksRef.current.onMovePerson?.(person) : undefined),
    [Boolean(props.onMovePerson)]
  );
  const stableOnAddCamera = useMemo(
    () => (props.onAddCamera ? (x: number, y: number, mount: 'wall' | 'ceiling') => callbacksRef.current.onAddCamera?.(x, y, mount) : undefined),
    [Boolean(props.onAddCamera)]
  );
  const stableOnPerfStats = useMemo(
    () => (props.onPerfStats ? (stats: RenderPerfStats) => callbacksRef.current.onPerfStats?.(stats) : undefined),
    [Boolean(props.onPerfStats)]
  );
  const floorStack = useMemo(() => {
    const src: Floor3DData[] = props.allFloors?.length
      ? props.allFloors
      : [{ id: 'floor-0', name: layout.name, layout, people: props.people, cells: props.cells }];
    let yCursor = 0;
    return src.map((floor, idx) => {
      const yBase = yCursor;
      const h = ceilingHeightFor(floor.layout);
      yCursor += h + SLAB_GAP;
      return { floor, yBase, wallHeight: h, idx };
    });
  }, [props.allFloors, layout, props.people, props.cells]);

  const activeIdx = clamp(props.floorIndex ?? 0, 0, Math.max(0, floorStack.length - 1));
  const activeEntry = floorStack[activeIdx];
  const activeFloorY = activeEntry?.yBase ?? 0;

  const isLargeStore = layout.widthM * layout.heightM >= 400 || layout.obstacles.length > 40;
  const observationView = Boolean(props.observationView && !cameraView);
  const effShelfDist = (cameraView || observationView) ? Infinity : (props.shelfDrawDist ?? (isLargeStore ? 110 : Infinity));
  const controlsRef = useRef<OrbitControls | null>(null), dragActive = useRef(false);
  const keyLightRef = useRef<DirectionalLight | null>(null);
  const { gl, scene, invalidate } = useThree();
  useEffect(() => { invalidate(); }, [effShelfDist, invalidate]);
  const cameraViewRef = useRef(cameraView);
  cameraViewRef.current = cameraView;
  const navMode: NavigationMode = cameraView ? 'orbit' : (props.navMode ?? 'orbit');
  const isFirstPerson = (navMode === 'walk' || navMode === 'freecam') && !cameraView && !observationView;
  const [mountedWalkFloors, setMountedWalkFloors] = useState<number[]>(() =>
    Array.from({ length: floorStack.length }, (_, i) => i).filter((i) => Math.abs(i - activeIdx) <= 1)
  );
  useEffect(() => {
    if (!isFirstPerson) {
      setMountedWalkFloors([activeIdx]);
      return;
    }
    setMountedWalkFloors((prev) =>
      prev.includes(activeIdx) ? prev : [...prev, activeIdx].sort((a, b) => a - b)
    );
    const timers: number[] = [];
    const desired = Array.from({ length: floorStack.length }, (_, i) => i).filter(
      (i) => Math.abs(i - activeIdx) <= 1
    );
    const evictTimer = window.setTimeout(() => {
      startTransition(() => {
        setMountedWalkFloors((prev) => prev.filter((i) => i === activeIdx || Math.abs(i - activeIdx) <= 1));
      });
    }, 220);
    timers.push(evictTimer);

    const missing = desired.filter((i) => i !== activeIdx);
    missing.forEach((neighborIdx, order) => {
      const addTimer = window.setTimeout(() => {
        startTransition(() => {
          setMountedWalkFloors((prev) =>
            prev.includes(neighborIdx) ? prev : [...prev, neighborIdx].sort((a, b) => a - b)
          );
        });
      }, 440 + order * 240);
      timers.push(addTimer);
    });

    return () => {
      timers.forEach((id) => window.clearTimeout(id));
    };
  }, [isFirstPerson, activeIdx, floorStack.length]);
  const worldOffsetY = isFirstPerson ? 0 : -activeFloorY;
  const canMove = !props.readOnly && !cameraView && !observationView && navMode === 'orbit' && props.editMode === 'move';
  const onInteraction = useCallback((active: boolean) => {
    dragActive.current = active;
    if (controlsRef.current) controlsRef.current.enabled = !active && !cameraViewRef.current && navMode === 'orbit';
  }, [navMode]);
  const wallHeight = ceilingHeightFor(layout);
  const placingCamera = !props.readOnly && !cameraView && !observationView && navMode === 'orbit' && props.editMode === 'ceiling';
  const stage = props.warmupStage ?? 7;

  const floorTex = useMemo(() => getCachedFloorTileTexture(), []);
  const floorRoughTex = useMemo(() => getCachedFloorRoughnessTexture(), []);
  const wallTex = useMemo(() => getCachedWallPlasterTexture(), []);
  const woodTex = useMemo(() => getCachedWoodTexture(), []);
  const ceilingTex = useMemo(() => getCachedCeilingTileTexture(), []);
  const shadowTex = useMemo(() => getCachedSoftShadowTexture(), []);

  const fullBright = Boolean(props.fullBright) && !observationView;
  const fastLighting = fullBright || observationView;
  const cx = layout.widthM / 2, cz = layout.heightM / 2;
  const maxDim = useMemo(
    () => floorStack.reduce((m, item) => Math.max(m, item.floor.layout.widthM, item.floor.layout.heightM), Math.max(layout.widthM, layout.heightM)),
    [floorStack, layout.widthM, layout.heightM]
  );
  const totalBuildingHeight = floorStack.length
    ? floorStack[floorStack.length - 1].yBase + floorStack[floorStack.length - 1].wallHeight
    : wallHeight;

  const studioGridTex = useMemo(() => {
    const canvas = document.createElement('canvas');
    canvas.width = 128; canvas.height = 128;
    const context = canvas.getContext('2d');
    if (!context) return null;
    context.fillStyle = '#202926';
    context.fillRect(0, 0, 128, 128);
    context.strokeStyle = '#2d3a35';
    context.lineWidth = 2;
    context.beginPath();
    context.moveTo(0, 0); context.lineTo(128, 0);
    context.moveTo(0, 0); context.lineTo(0, 128);
    context.stroke();
    context.strokeStyle = '#26322d';
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(64, 0); context.lineTo(64, 128);
    context.moveTo(0, 64); context.lineTo(128, 64);
    context.stroke();
    const tex = new CanvasTexture(canvas);
    tex.wrapS = tex.wrapT = RepeatWrapping;
    tex.repeat.set(maxDim * 4, maxDim * 4);
    tex.colorSpace = SRGBColorSpace;
    return tex;
  }, [maxDim]);
  useEffect(() => () => studioGridTex?.dispose(), [studioGridTex]);
  const shadowSpan = Math.max(7, maxDim * 0.68);
  const ledColsX = Math.max(1, Math.min(2, Math.round(layout.widthM / 5.5)));
  const ledColsZ = Math.max(1, Math.min(2, Math.round(layout.heightM / 7.5)));
  useLayoutEffect(() => {
    const light = keyLightRef.current;
    if (!light || !light.target) return;
    light.target.position.set(cx, 0, cz);
    light.target.updateMatrixWorld();
    if (scene && !light.target.parent && typeof scene.add === 'function') {
      scene.add(light.target);
      return () => { if (typeof scene.remove === 'function') scene.remove(light.target); };
    }
  }, [cx, cz, scene]);
  useEffect(() => {
    if (!gl || !('shadowMap' in gl) || !gl.shadowMap) return;
    gl.shadowMap.autoUpdate = false;
    return () => { gl.shadowMap.autoUpdate = true; };
  }, [gl]);

  const prevGeoSigRef = useRef<Array<{ obstacles: Obstacle[]; people: Person[]; widthM: number; heightM: number; ceilingHeight?: number; floorPolygon?: [number, number][] }>>([]);
  const geoRevisionRef = useRef(0);
  const prevSig = prevGeoSigRef.current;
  const geoChanged =
    prevSig.length !== floorStack.length ||
    floorStack.some(({ floor }, idx) => {
      const p = prevSig[idx];
      const l = floor.layout;
      return (
        p.obstacles !== l.obstacles ||
        p.people !== floor.people ||
        p.widthM !== l.widthM ||
        p.heightM !== l.heightM ||
        p.ceilingHeight !== l.ceilingHeight ||
        p.floorPolygon !== l.floorPolygon
      );
    });
  if (geoChanged) {
    geoRevisionRef.current += 1;
    prevGeoSigRef.current = floorStack.map(({ floor }) => ({
      obstacles: floor.layout.obstacles,
      people: floor.people,
      widthM: floor.layout.widthM,
      heightM: floor.layout.heightM,
      ceilingHeight: floor.layout.ceilingHeight,
      floorPolygon: floor.layout.floorPolygon,
    }));
  }
  const geoRevision = geoRevisionRef.current;
  const effectiveCutawayForShadow = isFirstPerson ? false : props.cutaway;
  useEffect(() => {
    if (gl && 'shadowMap' in gl && gl.shadowMap) gl.shadowMap.needsUpdate = true;
    if (!props.hidden) invalidate?.();
  }, [gl, invalidate, stage, props.hidden, worldOffsetY, geoRevision, effectiveCutawayForShadow, fullBright, observationView, cameraView]);

  const fogArgs = useMemo<[string, number, number]>(() => (
    isFirstPerson && Number.isFinite(effShelfDist)
      ? ['#26302d', Math.max(4, effShelfDist * 0.65), Math.max(12, effShelfDist * 1.25)]
      : ['#26302d', Math.max(16, maxDim * 1.9), Math.max(46, maxDim * 4.8)]
  ), [isFirstPerson, effShelfDist, maxDim]);

  const activeStairDir = stairDirectionForFloor(activeIdx, floorStack.length);
  const activeDownDrop = activeIdx > 0 ? floorStack[activeIdx - 1].wallHeight + SLAB_GAP : undefined;
  const activeUpRise = activeIdx + 1 < floorStack.length ? wallHeight + SLAB_GAP : wallHeight;
  const qProfile = QUALITY_PROFILES[props.quality ?? 'medium'];
  const aislePointLights = useMemo(() => {
    if (qProfile.maxAisleLights <= 0) return [];
    if (qProfile.maxAisleLights === 1) {
      return [{
        key: 'aisle-light-center',
        x: cx,
        z: cz,
        distance: Math.max(12, maxDim * 0.8),
        decay: 1.4,
      }];
    }
    if (qProfile.maxAisleLights === 2) {
      const spanDist = Math.max(12, maxDim * 0.72);
      return layout.widthM >= layout.heightM
        ? [
          { key: 'aisle-light-0', x: layout.widthM * 0.28, z: cz, distance: spanDist, decay: 1.45 },
          { key: 'aisle-light-1', x: layout.widthM * 0.72, z: cz, distance: spanDist, decay: 1.45 },
        ]
        : [
          { key: 'aisle-light-0', x: cx, z: layout.heightM * 0.28, distance: spanDist, decay: 1.45 },
          { key: 'aisle-light-1', x: cx, z: layout.heightM * 0.72, distance: spanDist, decay: 1.45 },
        ];
    }
    const items: Array<{ key: string; x: number; z: number; distance: number; decay: number }> = [];
    for (let ix = 0; ix < ledColsX; ix++) {
      for (let iz = 0; iz < ledColsZ; iz++) {
        items.push({
          key: `aisle-light-${ix}-${iz}`,
          x: ((ix + 0.5) * layout.widthM) / ledColsX,
          z: ((iz + 0.5) * layout.heightM) / ledColsZ,
          distance: 10.5,
          decay: 1.65,
        });
      }
    }
    return items.slice(0, qProfile.maxAisleLights);
  }, [qProfile.maxAisleLights, cx, cz, maxDim, ledColsX, ledColsZ, layout.widthM, layout.heightM]);

  return <>
    <color attach="background" args={[observationView ? '#000000' : cameraView ? '#303e39' : '#26302d']} />
    {!observationView && !cameraView && <fog attach="fog" args={fogArgs} />}
    <StudioEnvironment observationView={observationView} fullBright={fullBright} />
    {fastLighting ? <>
      <ambientLight intensity={observationView ? 0.58 : 0.65} />
      <hemisphereLight args={['#ffffff', '#cdd3c8', observationView ? 0.92 : 1.15]} />
      <directionalLight ref={keyLightRef} position={[cx - shadowSpan * 0.55, 16, cz + shadowSpan * 0.65]} intensity={observationView ? 0.95 : 1.1} color="#ffffff" />
      <directionalLight position={[cx + shadowSpan * 0.7, 12, cz - shadowSpan * 0.6]} intensity={observationView ? 0.55 : 0.68} color="#f5f8fc" />
    </> : <>
      <ambientLight intensity={qProfile.maxAisleLights === 0 ? (isFirstPerson ? 0.52 : 0.34) : qProfile.maxAisleLights <= 2 ? (isFirstPerson ? 0.44 : 0.18) : (isFirstPerson ? 0.38 : 0.11)} />
      <hemisphereLight args={['#fffdf6', '#6e786e', qProfile.maxAisleLights === 0 ? (isFirstPerson ? 0.96 : 0.76) : qProfile.maxAisleLights <= 2 ? (isFirstPerson ? 0.88 : 0.54) : (isFirstPerson ? 0.82 : 0.45)]} />
      <directionalLight
        ref={keyLightRef}
        position={[cx - shadowSpan * 0.5, Math.max(13, totalBuildingHeight + 8), cz + shadowSpan * 0.55]}
        intensity={1.58}
        color="#fff8ea"
        castShadow={qProfile.shadows}
        shadow-mapSize={[1024, 1024]}
        shadow-bias={-0.00022}
        shadow-normalBias={0.01}
        shadow-radius={1.5}
        shadow-camera-left={-shadowSpan}
        shadow-camera-right={shadowSpan}
        shadow-camera-top={shadowSpan}
        shadow-camera-bottom={-shadowSpan}
        shadow-camera-near={1}
        shadow-camera-far={Math.max(50, totalBuildingHeight + 30)}
      />
      <directionalLight position={[cx + shadowSpan * 0.65, 9, cz - shadowSpan * 0.55]} intensity={0.44} color="#d6e8fb" />
      {aislePointLights.map((pl) => (
        <pointLight
          key={pl.key}
          position={[pl.x, (isFirstPerson ? activeFloorY : 0) + Math.max(2.5, wallHeight - 0.18), pl.z]}
          intensity={2.15}
          distance={pl.distance}
          decay={pl.decay}
          color="#fff5df"
        />
      ))}
    </>}
    <CameraController
      layout={layout}
      cameraView={cameraView}
      reset={props.reset}
      focusCell={props.focusCell}
      controlsRef={controlsRef}
      dragActive={dragActive}
      editMode={placingCamera ? 'ceiling' : canMove ? 'move' : 'orbit'}
      navMode={navMode}
      autoWalk={props.autoWalk}
      onAutoWalkChange={props.onAutoWalkChange}
      lockCamera={props.lockCamera}
      floorIndex={activeIdx}
      totalFloors={floorStack.length}
      activeFloorY={activeFloorY}
      stairDirection={activeStairDir}
      downDrop={activeDownDrop}
      upRise={activeUpRise}
      renderDist={Number.isFinite(effShelfDist) ? effShelfDist : undefined}
      onChangeFloor={props.onChangeFloor}
    />
    <group position={[0, worldOffsetY, 0]}>
      {!observationView && !cameraView && (
        <mesh position={[cx, -0.154, cz]} rotation={[-Math.PI / 2, 0, 0]} receiveShadow raycast={() => {}}>
          <planeGeometry args={[maxDim * 8, maxDim * 8]} />
          <meshStandardMaterial map={studioGridTex} color={studioGridTex ? '#ffffff' : '#202926'} roughness={0.94} metalness={0} />
        </mesh>
      )}
      {floorStack.map(({ floor, yBase, wallHeight: flWallH, idx }) => {
        const isActive = idx === activeIdx;
        if (!isFirstPerson) {
          if (!isActive) {
            if (cameraView || observationView || idx > activeIdx) return null;
            const activeFloor = floorStack[activeIdx]?.floor;
            const activeDir = stairDirectionForFloor(activeIdx, floorStack.length);
            const isImmediateBelow = idx === activeIdx - 1;
            const topHoles =
              isImmediateBelow && (activeDir === 'down' || activeDir === 'both') && activeFloor
                ? activeFloor.layout.obstacles.filter((o) => o.fixture === 'stairs')
                : undefined;
            return (
              <FloorExteriorShell
                key={floor.id}
                layout={floor.layout}
                yBase={yBase}
                wallTex={wallTex}
                topHoles={topHoles}
              />
            );
          }
        } else if (idx !== activeIdx && !mountedWalkFloors.includes(idx)) {
          return (
            <FloorExteriorShell
              key={floor.id}
              layout={floor.layout}
              yBase={yBase}
              wallTex={wallTex}
            />
          );
        }
        const lowerDrop = idx > 0 ? floorStack[idx - 1].wallHeight + SLAB_GAP : undefined;
        const upRise = idx + 1 < floorStack.length ? flWallH + SLAB_GAP : flWallH;
        const openBelow = idx > 0 && !cameraView && !observationView;
        const hideDownSteps =
          isFirstPerson &&
          idx > 0 &&
          floorStack[idx - 1].floor.layout.obstacles.some((o) => o.fixture === 'stairs');
        return (
          <FloorLevel3D
            key={floor.id}
            floor={floor}
            floorIndex={idx}
            totalFloors={floorStack.length}
            yBase={yBase}
            worldOffsetY={worldOffsetY}
            floorVisible={true}
            isActive={isActive}
            lowerDrop={lowerDrop}
            upRise={upRise}
            openBelow={openBelow}
            hideDownSteps={hideDownSteps}
            navMode={navMode}
            cameraView={cameraView}
            observationView={observationView}
            animatePeople={props.animatePeople}
            view={props.view}
            showGrid={props.showGrid}
            showAnchors={props.showAnchors}
            riskFilter={props.riskFilter}
            focusCell={isActive ? props.focusCell : null}
            selected={isActive ? selected : null}
            cutaway={props.cutaway}
            fullBright={fullBright}
            showCeilingGrid={Boolean(props.showCeilingGrid)}
            placingCamera={placingCamera}
            canMove={canMove}
            stage={stage}
            effShelfDist={effShelfDist}
            lodScale={qProfile.lodScale}
            showProductsEnabled={qProfile.showProducts}
            streamGradually={!isActive && isFirstPerson}
            showPerfStats={props.showPerfStats}
            onPerfStats={stableOnPerfStats}
            floorTex={floorTex}
            floorRoughTex={floorRoughTex}
            wallTex={wallTex}
            woodTex={woodTex}
            ceilingTex={ceilingTex}
            shadowTex={shadowTex}
            onSelect={stableOnSelect}
            onCameraView={stableOnCameraView}
            onMoveObstacle={stableOnMoveObstacle}
            onMoveCamera={stableOnMoveCamera}
            onMovePerson={stableOnMovePerson}
            onAddCamera={stableOnAddCamera}
            onInteraction={onInteraction}
          />
        );
      })}
    </group>
    {(cameraView || observationView) && props.imageEffectSupported !== false && <CameraImageEffect layout={layout} people={props.people} cameraView={cameraView} hidden={props.hidden} warmupStage={stage} onProgress={props.onObservationProgress} />}
    <AdaptiveDprController enabled={!cameraView && !observationView} maxDpr={qProfile.maxDpr} />
    <StoreEffects enabled={qProfile.postEffects && stage >= 7 && !fullBright && !observationView && !cameraView && navMode === 'orbit'} />
  </>;
}
