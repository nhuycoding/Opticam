import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, type MutableRefObject, type ReactNode } from 'react';
import { useFrame, useThree } from '@react-three/fiber';
import {
  ACESFilmicToneMapping, BoxGeometry, BufferGeometry, CanvasTexture, DirectionalLight, DoubleSide,
  Float32BufferAttribute, Frustum, Group, Matrix4, Mesh, MeshStandardMaterial, MOUSE, NoToneMapping,
  PerspectiveCamera, PMREMGenerator, RepeatWrapping, Scene, Sphere, SRGBColorSpace, Vector3, type Texture
} from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { EffectComposer, N8AO, Bloom, BrightnessContrast, HueSaturation, FXAA, ToneMapping } from '@react-three/postprocessing';
import { ToneMappingMode } from 'postprocessing';
import type { Camera, Cell, Fixture, Layout, ObsType, Person } from '../../types';
import { cameraMount, cameraProjection, ceilingHeightFor } from '../../core/camera';
import { floorOutline } from '../../core/footprint';
import { clamp, wallAnchors } from '../../core/geometry';
import { DORI_COLOR, priorityBand, riskColor, type PriorityBand, type Selection, type ViewMode } from '../canvas/shared';
import { Block, Fixture3D } from './Fixtures3D';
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
  onRotateSelected?: () => void;
  onDeleteSelected?: () => void;
}

function CameraController({ layout, cameraView, reset, focusCell, controlsRef, dragActive, editMode, navMode = 'orbit', lockCamera }: Pick<StoreSceneProps, 'layout' | 'cameraView' | 'reset' | 'focusCell' | 'editMode' | 'navMode' | 'lockCamera'> & { controlsRef: MutableRefObject<OrbitControls | null>; dragActive: MutableRefObject<boolean> }) {
  const { camera, gl, invalidate, size } = useThree();
  const controls = useMemo(() => new OrbitControls(camera), [camera]);
  const activeNav: NavigationMode = cameraView ? 'orbit' : navMode;
  const poseRef = useRef({ yaw: 0, pitch: 0 });
  const targetPoseRef = useRef({ yaw: 0, pitch: 0 });
  const velocityRef = useRef({ forward: 0, strafe: 0, vertical: 0 });
  const keysRef = useRef<Set<string>>(new Set());
  const prevNavRef = useRef<{ mode: NavigationMode; reset: number; layoutName: string }>({ mode: 'orbit', reset: -1, layoutName: '' });
  const layoutRef = useRef(layout);
  layoutRef.current = layout;

  useEffect(() => {
    controlsRef.current = controls;
    controls.domElement = gl.domElement;
    controls.connect();
    controls.enableDamping = true;
    controls.dampingFactor = 0.12;
    controls.maxPolarAngle = Math.PI / 2 - 0.025;
    controls.minPolarAngle = 0.08;
    controls.minDistance = 2;
    const changed = () => invalidate();
    controls.addEventListener('change', changed);
    return () => { controls.removeEventListener('change', changed); controls.dispose(); if (controlsRef.current === controls) controlsRef.current = null; };
  }, [controls, gl, invalidate, controlsRef]);
  useEffect(() => { controls.mouseButtons.LEFT = activeNav !== 'orbit' || editMode === 'move' || editMode === 'ceiling' || lockCamera ? null : MOUSE.ROTATE; }, [controls, activeNav, editMode, lockCamera]);
  useEffect(() => { controls.enabled = activeNav === 'orbit' && !cameraView && !dragActive.current && !lockCamera; }, [controls, activeNav, cameraView, dragActive, lockCamera]);

  useEffect(() => {
    keysRef.current.clear();
    velocityRef.current = { forward: 0, strafe: 0, vertical: 0 };
    if (activeNav === 'orbit' || lockCamera) return;
    const dom = gl.domElement as HTMLElement | undefined;
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    const tracked = new Set(['w', 'a', 's', 'd', 'q', 'e', 'c', ' ', 'shift', 'arrowup', 'arrowdown', 'arrowleft', 'arrowright']);
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))) return;
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const key = event.key === ' ' ? ' ' : event.key.toLowerCase();
      if (!tracked.has(key)) return;
      if (key.startsWith('arrow') || key === ' ') event.preventDefault();
      if (!keysRef.current.has(key)) {
        keysRef.current.add(key);
        invalidate();
      }
    };
    const onKeyUp = (event: KeyboardEvent) => {
      const key = event.key === ' ' ? ' ' : event.key.toLowerCase();
      keysRef.current.delete(key);
    };
    const clearKeys = () => keysRef.current.clear();
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('keyup', onKeyUp);
    window.addEventListener('blur', clearKeys);

    let dragging = false;
    let lastX = 0;
    let lastY = 0;
    const onPointerDown = (event: PointerEvent) => {
      if (event.button !== 0 && event.button !== 2) return;
      if (event.button === 2) event.preventDefault();
      dragging = true;
      lastX = event.clientX;
      lastY = event.clientY;
    };
    const onPointerMove = (event: PointerEvent) => {
      const locked = typeof document !== 'undefined' && document.pointerLockElement === dom;
      if (!dragging && !locked) return;
      const rawDx = locked ? event.movementX : event.clientX - lastX;
      const rawDy = locked ? event.movementY : event.clientY - lastY;
      if (!locked) {
        lastX = event.clientX;
        lastY = event.clientY;
      }
      if (rawDx === 0 && rawDy === 0) return;
      // Guard against occasional Chromium pointer-lock / monitor-boundary spikes.
      const dx = clamp(rawDx, -120, 120);
      const dy = clamp(rawDy, -120, 120);
      const sensitivity = locked ? 0.0022 : 0.0026;
      targetPoseRef.current.yaw -= dx * sensitivity;
      targetPoseRef.current.pitch = clamp(targetPoseRef.current.pitch - dy * sensitivity, -MAX_PITCH, MAX_PITCH);
      invalidate();
    };
    const stopDrag = () => { dragging = false; };
    const onContextMenu = (event: Event) => { event.preventDefault(); };
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const impulse = clamp(-event.deltaY * 0.008, -1, 1);
      if (Math.abs(impulse) < 1e-4) return;
      velocityRef.current.forward = clamp(velocityRef.current.forward + impulse, -1, 1);
      invalidate();
    };
    if (dom && typeof dom.addEventListener === 'function') {
      dom.addEventListener('pointerdown', onPointerDown);
      window.addEventListener('pointermove', onPointerMove);
      window.addEventListener('pointerup', stopDrag);
      window.addEventListener('pointercancel', stopDrag);
      dom.addEventListener('contextmenu', onContextMenu);
      dom.addEventListener('wheel', onWheel, { passive: false });
    }
    return () => {
      keysRef.current.clear();
      velocityRef.current = { forward: 0, strafe: 0, vertical: 0 };
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('keyup', onKeyUp);
      window.removeEventListener('blur', clearKeys);
      if (dom && typeof dom.removeEventListener === 'function') {
        dom.removeEventListener('pointerdown', onPointerDown);
        window.removeEventListener('pointermove', onPointerMove);
        window.removeEventListener('pointerup', stopDrag);
        window.removeEventListener('pointercancel', stopDrag);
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

    // Frame-rate-independent exponential look damping removes pointer quantization & micro-jitter.
    const dYaw = targetPoseRef.current.yaw - poseRef.current.yaw;
    const dPitch = targetPoseRef.current.pitch - poseRef.current.pitch;
    if (Math.abs(dYaw) > 1e-4 || Math.abs(dPitch) > 1e-4) {
      const lookAlpha = 1 - Math.exp(-20 * Math.min(dt, 0.03));
      poseRef.current.yaw += dYaw * lookAlpha;
      poseRef.current.pitch += dPitch * lookAlpha;
      if (Math.abs(targetPoseRef.current.yaw - poseRef.current.yaw) <= 1e-4) poseRef.current.yaw = targetPoseRef.current.yaw;
      if (Math.abs(targetPoseRef.current.pitch - poseRef.current.pitch) <= 1e-4) poseRef.current.pitch = targetPoseRef.current.pitch;
      applyLookRotation(camera.quaternion, poseRef.current.yaw, poseRef.current.pitch);
      dirty = true;
    }

    const keys = keysRef.current;
    const targetForward = (keys.has('w') || keys.has('arrowup') ? 1 : 0) - (keys.has('s') || keys.has('arrowdown') ? 1 : 0);
    const targetStrafe = (keys.has('d') || keys.has('arrowright') ? 1 : 0) - (keys.has('a') || keys.has('arrowleft') ? 1 : 0);
    const targetVertical = activeNav === 'freecam' ? ((keys.has('e') || keys.has(' ') ? 1 : 0) - (keys.has('q') || keys.has('c') ? 1 : 0)) : 0;

    const moveAlpha = 1 - Math.exp(-15 * dt);
    const vel = velocityRef.current;
    vel.forward += (targetForward - vel.forward) * moveAlpha;
    vel.strafe += (targetStrafe - vel.strafe) * moveAlpha;
    vel.vertical += (targetVertical - vel.vertical) * moveAlpha;
    if (targetForward === 0 && Math.abs(vel.forward) < 0.01) vel.forward = 0;
    if (targetStrafe === 0 && Math.abs(vel.strafe) < 0.01) vel.strafe = 0;
    if (targetVertical === 0 && Math.abs(vel.vertical) < 0.01) vel.vertical = 0;

    if (Math.abs(vel.forward) > 0 || Math.abs(vel.strafe) > 0 || Math.abs(vel.vertical) > 0) {
      const eyeH = Math.min(WALK_EYE_HEIGHT, Math.max(0.9, ceilingHeightFor(layoutRef.current) - 0.35));
      const next = stepFirstPersonMovement({
        mode: activeNav,
        x: camera.position.x,
        y: camera.position.y,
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
      });
      camera.position.set(next.x, next.y, next.z);
      dirty = true;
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
    const sceneReset = prev.reset !== reset || prev.layoutName !== layout.name;
    if (cameraView) {
      const pose = cameraPose(cameraView, layout), projection = cameraProjection(cameraView);
      lens.fov = projection.vfov;
      lens.aspect = projection.aspect;
      lens.far = Math.max(60, Math.hypot(layout.widthM, layout.heightM) * 2);
      lens.up.copy(cameraBasis(cameraView).up);
      lens.position.copy(pose.position);
      lens.lookAt(pose.position.clone().add(pose.direction));
    } else if (activeNav === 'walk') {
      lens.up.set(0, 1, 0);
      lens.fov = 62;
      lens.aspect = size.width / Math.max(1, size.height);
      lens.near = 0.05;
      lens.far = Math.max(60, Math.hypot(layout.widthM, layout.heightM) * 4);
      if (modeChanged || sceneReset) {
        const eyeH = Math.min(WALK_EYE_HEIGHT, Math.max(0.9, ceilingHeightFor(layout) - 0.35));
        const spawn = findWalkSpawn(layout, eyeH);
        lens.position.set(spawn.x, spawn.y, spawn.z);
        poseRef.current = { yaw: spawn.yaw, pitch: spawn.pitch };
        targetPoseRef.current = { yaw: spawn.yaw, pitch: spawn.pitch };
        velocityRef.current = { forward: 0, strafe: 0, vertical: 0 };
        applyLookRotation(lens.quaternion, spawn.yaw, spawn.pitch);
      }
    } else if (activeNav === 'freecam') {
      lens.up.set(0, 1, 0);
      lens.fov = 58;
      lens.aspect = size.width / Math.max(1, size.height);
      lens.near = 0.05;
      lens.far = Math.max(80, Math.hypot(layout.widthM, layout.heightM) * 5);
      if (sceneReset) {
        lens.position.set(layout.widthM * 0.14, Math.max(1.85, ceilingHeightFor(layout) * 0.72), layout.heightM * 0.86);
        lens.lookAt(layout.widthM / 2, 1.15, layout.heightM / 2);
        const dir = new Vector3();
        lens.getWorldDirection(dir);
        const yp = yawPitchFromDirection(dir);
        poseRef.current = { ...yp };
        targetPoseRef.current = { ...yp };
        velocityRef.current = { forward: 0, strafe: 0, vertical: 0 };
        applyLookRotation(lens.quaternion, yp.yaw, yp.pitch);
      } else if (modeChanged) {
        const dir = new Vector3();
        lens.getWorldDirection(dir);
        const yp = yawPitchFromDirection(dir);
        poseRef.current = { ...yp };
        targetPoseRef.current = { ...yp };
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
    prevNavRef.current = { mode: activeNav, reset, layoutName: layout.name };
    lens.updateProjectionMatrix();
    invalidate();
  }, [camera, controls, cameraView, activeNav, reset, layout.name, layout.widthM, layout.heightM, layout.floorPolygon, layout.ceilingHeight, size.width, size.height, invalidate, dragActive]);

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
      <N8AO aoRadius={0.34} distanceFalloff={0.8} intensity={1.18} aoSamples={5} denoiseSamples={3} denoiseRadius={6} />
      <Bloom mipmapBlur levels={4} luminanceThreshold={1.4} intensity={0.16} />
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
        : <>
          <Block size={[length + 0.015, height - 0.135, 0.12]} at={[0, (height + 0.135) / 2, 0]} color={wallTex ? '#f8f6ed' : '#e8e5d9'} map={wallTex} roughness={0.86} />
          <Block size={[length + 0.028, 0.048, 0.156]} at={[0, height, 0]} color="#c2bfb0" roughness={0.62} metalness={0.08} />
        </>}
    </group>
  </group>;
}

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

const _cullFrustum = new Frustum();
const _cullProjMatrix = new Matrix4();
const _cullSphere = new Sphere();
let _cullFrameStamp = -1;

function Cullable3D({
  x,
  y = 1.2,
  z,
  radius = 1.5,
  maxDist = Infinity,
  detailMaxDist = Infinity,
  forceVisible = false,
  children,
}: {
  x: number;
  y?: number;
  z: number;
  radius?: number;
  maxDist?: number;
  detailMaxDist?: number;
  forceVisible?: boolean;
  children: ReactNode;
}) {
  const groupRef = useRef<Group>(null);
  const lastDetailRef = useRef<boolean | null>(null);
  useFrame(({ camera }, _delta) => {
    const g = groupRef.current;
    if (!g) return;
    if (forceVisible) {
      g.visible = true;
      if (lastDetailRef.current === false) {
        lastDetailRef.current = true;
        g.traverse((obj) => { if ((obj as { isInstancedMesh?: boolean }).isInstancedMesh) obj.visible = true; });
      }
      return;
    }
    const stamp = camera.matrixWorldInverse.elements[0] + camera.matrixWorldInverse.elements[12] * 13 + camera.projectionMatrix.elements[0] * 7;
    if (stamp !== _cullFrameStamp) {
      _cullFrameStamp = stamp;
      _cullProjMatrix.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
      _cullFrustum.setFromProjectionMatrix(_cullProjMatrix);
    }
    _cullSphere.center.set(x, y, z);
    _cullSphere.radius = radius;
    const distSq = camera.position.distanceToSquared(_cullSphere.center);
    const inDist = !Number.isFinite(maxDist) || distSq <= maxDist * maxDist;
    const vis = inDist && _cullFrustum.intersectsSphere(_cullSphere);
    g.visible = vis;
    if (vis && Number.isFinite(detailMaxDist)) {
      const inDetail = distSq <= detailMaxDist * detailMaxDist;
      if (inDetail !== lastDetailRef.current) {
        lastDetailRef.current = inDetail;
        g.traverse((obj) => { if ((obj as { isInstancedMesh?: boolean }).isInstancedMesh) obj.visible = inDetail; });
      }
    }
  });
  return <group ref={groupRef}>{children}</group>;
}

export function StoreScene(props: StoreSceneProps) {
  const { layout, selected, cameraView } = props;
  const isLargeStore = layout.widthM * layout.heightM >= 400 || layout.obstacles.length > 40;
  const observationView = Boolean(props.observationView && !cameraView);
  const effShelfDist = (cameraView || observationView) ? Infinity : (props.shelfDrawDist ?? (isLargeStore ? 110 : Infinity));
  const effDetailDist = Number.isFinite(effShelfDist) ? Math.max(24, effShelfDist * 0.45) : Infinity;
  const effCamDist = Number.isFinite(effShelfDist) ? Math.max(42, effShelfDist * 0.75) : Infinity;
  const controlsRef = useRef<OrbitControls | null>(null), dragActive = useRef(false);
  const keyLightRef = useRef<DirectionalLight | null>(null);
  const { gl, scene, invalidate } = useThree();
  useEffect(() => { invalidate(); }, [effShelfDist, invalidate]);
  const cameraViewRef = useRef(cameraView);
  cameraViewRef.current = cameraView;
  const navMode: NavigationMode = cameraView ? 'orbit' : (props.navMode ?? 'orbit');
  const canMove = !props.readOnly && !cameraView && !observationView && navMode === 'orbit' && props.editMode === 'move';
  const onInteraction = useCallback((active: boolean) => {
    dragActive.current = active;
    if (controlsRef.current) controlsRef.current.enabled = !active && !cameraViewRef.current && navMode === 'orbit';
  }, [navMode]);
  const shape = useMemo(() => floorShape(layout), [layout.widthM, layout.heightM, layout.floorPolygon]);
  const outline = useMemo(() => floorOutline(layout), [layout.widthM, layout.heightM, layout.floorPolygon]);
  const walls = useMemo(() => wallSegments(layout), [layout.widthM, layout.heightM, layout.floorPolygon, layout.obstacles]);
  const anchors = useMemo(() => props.showAnchors ? wallAnchors(layout.widthM, layout.heightM, Math.max(0.5, layout.gridM), layout.floorPolygon) : [], [props.showAnchors, layout.widthM, layout.heightM, layout.gridM, layout.floorPolygon]);
  const wallHeight = ceilingHeightFor(layout);
  const placingCamera = !props.readOnly && !cameraView && !observationView && navMode === 'orbit' && props.editMode === 'ceiling';
  const productLimit = Number.POSITIVE_INFINITY;
  const stage = props.warmupStage ?? 7;
  const totalObs = layout.obstacles.length;
  const visibleCount = stage >= 3 ? totalObs : stage === 2 ? Math.ceil(totalObs * 0.55) : stage === 1 ? Math.ceil(totalObs * 0.25) : 0;
  const productCount = stage >= 6 ? totalObs : stage === 5 ? Math.ceil(totalObs * 0.68) : stage === 4 ? Math.ceil(totalObs * 0.34) : 0;
  const visibleObstacles = layout.obstacles.slice(0, visibleCount);
  const selectedCamera = selected?.kind === 'cam' ? layout.cameras.find(c => c.id === selected.id) : undefined;

  const floorTex = useMemo(() => getCachedFloorTileTexture(), []);
  const floorRoughTex = useMemo(() => getCachedFloorRoughnessTexture(), []);
  const wallTex = useMemo(() => getCachedWallPlasterTexture(), []);
  const woodTex = useMemo(() => getCachedWoodTexture(), []);
  const ceilingTex = useMemo(() => getCachedCeilingTileTexture(), []);
  const shadowTex = useMemo(() => getCachedSoftShadowTexture(), []);

  const fullBright = Boolean(props.fullBright) && !observationView;
  const fastLighting = fullBright || observationView;
  const cx = layout.widthM / 2, cz = layout.heightM / 2;
  const maxDim = Math.max(layout.widthM, layout.heightM);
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
  useEffect(() => {
    if (gl && 'shadowMap' in gl && gl.shadowMap) gl.shadowMap.needsUpdate = true;
    if (!props.hidden) invalidate?.();
  }, [gl, invalidate, stage, props.hidden, layout.widthM, layout.heightM, layout.obstacles, props.people, props.cutaway, fullBright, observationView, cameraView]);

  return <>
    <color attach="background" args={[observationView ? '#000000' : cameraView ? '#303e39' : '#26302d']} />
    {!observationView && !cameraView && <fog attach="fog" args={['#26302d', Math.max(16, maxDim * 1.9), Math.max(46, maxDim * 4.8)]} />}
    <StudioEnvironment observationView={observationView} fullBright={fullBright} />
    {fastLighting ? <>
      <ambientLight intensity={observationView ? 0.58 : 0.65} />
      <hemisphereLight args={['#ffffff', '#cdd3c8', observationView ? 0.92 : 1.15]} />
      <directionalLight ref={keyLightRef} position={[cx - shadowSpan * 0.55, 16, cz + shadowSpan * 0.65]} intensity={observationView ? 0.95 : 1.1} color="#ffffff" />
      <directionalLight position={[cx + shadowSpan * 0.7, 12, cz - shadowSpan * 0.6]} intensity={observationView ? 0.55 : 0.68} color="#f5f8fc" />
    </> : <>
      <ambientLight intensity={0.11} />
      <hemisphereLight args={['#fffdf6', '#6e786e', 0.45]} />
      <directionalLight
        ref={keyLightRef}
        position={[cx - shadowSpan * 0.5, 13, cz + shadowSpan * 0.55]}
        intensity={1.58}
        color="#fff8ea"
        castShadow
        shadow-mapSize={[1024, 1024]}
        shadow-bias={-0.00022}
        shadow-normalBias={0.01}
        shadow-radius={1.5}
        shadow-camera-left={-shadowSpan}
        shadow-camera-right={shadowSpan}
        shadow-camera-top={shadowSpan}
        shadow-camera-bottom={-shadowSpan}
        shadow-camera-near={1}
        shadow-camera-far={50}
      />
      <directionalLight position={[cx + shadowSpan * 0.65, 9, cz - shadowSpan * 0.55]} intensity={0.44} color="#d6e8fb" />
      {Array.from({ length: ledColsX }, (_, ix) =>
        Array.from({ length: ledColsZ }, (__, iz) => (
          <pointLight
            key={`aisle-light-${ix}-${iz}`}
            position={[((ix + 0.5) * layout.widthM) / ledColsX, Math.max(2.5, wallHeight - 0.18), ((iz + 0.5) * layout.heightM) / ledColsZ]}
            intensity={2.15}
            distance={10.5}
            decay={1.65}
            color="#fff5df"
          />
        ))
      )}
    </>}
    <CameraController layout={layout} cameraView={cameraView} reset={props.reset} focusCell={props.focusCell} controlsRef={controlsRef} dragActive={dragActive} editMode={placingCamera ? 'ceiling' : canMove ? 'move' : 'orbit'} navMode={navMode} lockCamera={props.lockCamera} />
    {!observationView && !cameraView && (
      <mesh position={[cx, -0.154, cz]} rotation={[-Math.PI / 2, 0, 0]} receiveShadow raycast={() => {}}>
        <planeGeometry args={[maxDim * 8, maxDim * 8]} />
        <meshStandardMaterial map={studioGridTex} color={studioGridTex ? '#ffffff' : '#202926'} roughness={0.94} metalness={0} />
      </mesh>
    )}
    <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.14, 0]} receiveShadow castShadow onClick={event => { if (event.delta <= 5) props.onSelect(null); }}>
      <extrudeGeometry args={[shape, { depth: 0.128, bevelEnabled: true, bevelThickness: 0.012, bevelSize: 0.012, bevelSegments: 2 }]} />
      <meshStandardMaterial color="#d6d4c5" side={DoubleSide} roughness={0.88} metalness={0.04} />
    </mesh>
    <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.002, 0]} receiveShadow onClick={event => { if (event.delta <= 5) props.onSelect(null); }}>
      <shapeGeometry args={[shape]} />
      <meshStandardMaterial map={floorTex} roughnessMap={floorRoughTex} color={floorTex ? '#ffffff' : '#f3f0df'} roughness={0.62} metalness={0.08} />
    </mesh>
    {stage >= 1 && (!observationView || props.view !== 'off') && <FloorOverlay layout={layout} cells={props.cells} view={props.view} showGrid={props.showGrid} riskFilter={props.riskFilter} observationView={observationView} />}
    <group visible={Boolean(cameraView) || navMode === 'walk'} userData={{ observationWall: true, physicalCeiling: true }}>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, wallHeight, 0]} raycast={() => {}}>
        <shapeGeometry args={[shape]} />
        <meshStandardMaterial map={ceilingTex} color={ceilingTex ? '#ffffff' : '#eeecdf'} roughness={0.85} side={DoubleSide} />
      </mesh>
      {(() => {
        const colsX = Math.max(1, Math.min(4, Math.floor(layout.widthM / 3.2)));
        const colsZ = Math.max(1, Math.min(3, Math.floor(layout.heightM / 3.2)));
        return Array.from({ length: colsX }, (_, ix) =>
          Array.from({ length: colsZ }, (__, iz) => {
            const lx = ((ix + 0.5) * layout.widthM) / colsX;
            const lz = ((iz + 0.5) * layout.heightM) / colsZ;
            return (
              <Block key={`led-${ix}-${iz}`} size={[1.15, 0.02, 0.28]} at={[lx, wallHeight - 0.015, lz]} color="#fffef7" emissive="#fff7df" emissiveIntensity={0.75} roughness={0.2} />
            );
          })
        );
      })()}
    </group>
    {stage >= 3 && !cameraView && !observationView && (props.showCeilingGrid || placingCamera) && <CeilingGrid layout={layout} placing={placingCamera} onAdd={props.onAddCamera} />}
    {walls.map((wall, i) => <Wall key={i} segment={wall} height={wallHeight} cutaway={!cameraView && props.cutaway} fullBright={fullBright} hideShadowStrip={observationView} wallTex={wallTex} />)}
    {visibleObstacles.map((o, idx) => <Cullable3D key={o.id} x={o.x + o.w / 2} y={Math.max(0.8, o.elev / 2)} z={o.y + o.h / 2} radius={Math.hypot(o.w, o.h) * 0.55 + 1.0} maxDist={effShelfDist} detailMaxDist={effDetailDist} forceVisible={selected?.kind === 'obs' && selected.id === o.id}><DraggableObject3D center={[o.x + o.w / 2, o.y + o.h / 2]}
      selection={{ kind: 'obs', id: o.id }} enabled={canMove && Boolean(props.onMoveObstacle)}
      onSelect={props.onSelect} onMove={(x, y) => props.onMoveObstacle?.(o.id, x, y)} onInteraction={onInteraction}>
      <Fixture3D obstacle={o} outline={outline} obstacles={layout.obstacles} wallHeight={wallHeight} productLimit={productLimit} showProducts={idx < productCount} woodTex={woodTex} shadowTex={shadowTex} selected={!observationView && selected?.kind === 'obs' && selected.id === o.id} onSelect={props.onSelect} />
    </DraggableObject3D></Cullable3D>)}
    {stage >= 1 && !cameraView && !observationView && layout.cameras.map(c => <Cullable3D key={c.id} x={c.x} y={c.height} z={c.y} radius={1.0} maxDist={effCamDist} forceVisible={selected?.kind === 'cam' && selected.id === c.id}><DraggableObject3D center={[c.x, c.y]} planeHeight={c.height}
      selection={{ kind: 'cam', id: c.id }} enabled={canMove && cameraMount(c) === 'ceiling' && Boolean(props.onMoveCamera)}
      onSelect={props.onSelect} onMove={(x, y) => props.onMoveCamera?.(c.id, x, y)} onInteraction={onInteraction}>
      <CameraModel3D camera={c} layout={layout} selected={selected?.kind === 'cam' && selected.id === c.id} onSelect={props.onSelect} onCameraView={props.onCameraView} />
    </DraggableObject3D></Cullable3D>)}
    {!cameraView && !observationView && selectedCamera && <CameraFrustum camera={selectedCamera} layout={layout} />}
    {!cameraView && !observationView && anchors.map(([x, z], i) => <mesh key={i} position={[x, 0.03, z]} rotation={[-Math.PI / 2, 0, 0]} raycast={() => {}}>
      <circleGeometry args={[0.035, 8]} /><meshBasicMaterial color="#6a9790" />
    </mesh>)}
    {stage >= 1 && props.people.map(person => <Cullable3D key={person.id} x={person.x} y={0.9} z={person.y} radius={1.2} maxDist={effCamDist} forceVisible={selected?.kind === 'person' && selected.id === person.id}><DraggableObject3D center={[person.x, person.y]}
      selection={{ kind: 'person', id: person.id }} enabled={canMove && Boolean(props.onMovePerson)}
      onSelect={props.onSelect} onMove={(x, y) => props.onMovePerson?.({ ...person, x, y })} onInteraction={onInteraction}>
      <PersonModel3D person={person} obstacles={layout.obstacles} shadowTex={shadowTex} hideShadow={observationView} selected={!observationView && selected?.kind === 'person' && selected.id === person.id} onSelect={props.onSelect} />
    </DraggableObject3D></Cullable3D>)}
    {(cameraView || observationView) && props.imageEffectSupported !== false && <CameraImageEffect layout={layout} people={props.people} cameraView={cameraView} hidden={props.hidden} warmupStage={stage} onProgress={props.onObservationProgress} />}
    {props.focusCell && !cameraView && !observationView && <mesh position={[(props.focusCell.c + 0.5) * layout.gridM, 0.025, (props.focusCell.r + 0.5) * layout.gridM]} rotation={[-Math.PI / 2, 0, 0]} raycast={() => {}}>
      <ringGeometry args={[layout.gridM * 0.5, layout.gridM * 0.64, 32]} /><meshBasicMaterial color="#ac4f37" />
    </mesh>}
    <StoreEffects enabled={stage >= 7 && !fullBright && !observationView && !cameraView} />
  </>;
}
