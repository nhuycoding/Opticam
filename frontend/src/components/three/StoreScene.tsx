import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, type MutableRefObject } from 'react';
import { useFrame, useThree } from '@react-three/fiber';
import {
  ACESFilmicToneMapping, BoxGeometry, BufferGeometry, CanvasTexture, DirectionalLight, DoubleSide,
  Float32BufferAttribute, Group, Mesh, MeshStandardMaterial, MOUSE, NoToneMapping,
  PerspectiveCamera, PMREMGenerator, RepeatWrapping, Scene, SRGBColorSpace, type Texture
} from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { EffectComposer, N8AO, Bloom, BrightnessContrast, HueSaturation, SMAA, ToneMapping } from '@react-three/postprocessing';
import { ToneMappingMode } from 'postprocessing';
import type { Camera, Cell, Fixture, Layout, ObsType, Person } from '../../types';
import { cameraMount, cameraProjection, ceilingHeightFor } from '../../core/camera';
import { floorOutline } from '../../core/footprint';
import { wallAnchors } from '../../core/geometry';
import { DORI_COLOR, priorityBand, riskColor, type PriorityBand, type Selection, type ViewMode } from '../canvas/shared';
import { Block, Fixture3D } from './Fixtures3D';
import { cameraBasis, cameraPose, floorShape, wallSegments, type WallSegment } from './sceneGeometry';
import { createCeilingTileTexture, createFloorRoughnessTexture, createFloorTileTexture, createSoftShadowTexture, createWallPlasterTexture, createWoodTexture } from './proceduralTextures';
import { CameraModel3D } from './CameraModel3D';
import { PersonModel3D } from './PersonModel3D';
import { DraggableObject3D } from './DraggableObject3D';
import { CameraImageEffect } from './CameraImageEffect';

export interface StoreSceneProps {
  layout: Layout; cells: Cell[]; view: ViewMode; selected: Selection; people: Person[];
  showGrid: boolean; showAnchors: boolean; riskFilter: PriorityBand | null;
  focusCell: { r: number; c: number } | null;
  cameraView: Camera | null; reset: number; cutaway: boolean; fullBright?: boolean;
  onSelect: (selection: Selection) => void;
  onCameraView: (id: string) => void;
  readOnly?: boolean; editMode?: 'orbit' | 'move' | 'ceiling'; showCeilingGrid?: boolean; observationView?: boolean; imageEffectSupported?: boolean;
  onMoveObstacle?: (id: string, centerX: number, centerY: number) => void;
  onMovePerson?: (person: Person) => void;
  onAddCamera?: (x: number, y: number, mount: 'wall' | 'ceiling') => void;
  onMoveCamera?: (id: string, x: number, y: number) => void;
  onAddObstacle?: (type: ObsType, fixture?: Fixture) => void;
  onAddPerson?: () => void;
  onRotateSelected?: () => void;
  onDeleteSelected?: () => void;
}

function CameraController({ layout, cameraView, reset, focusCell, controlsRef, dragActive, editMode }: Pick<StoreSceneProps, 'layout' | 'cameraView' | 'reset' | 'focusCell' | 'editMode'> & { controlsRef: MutableRefObject<OrbitControls | null>; dragActive: MutableRefObject<boolean> }) {
  const { camera, gl, invalidate, size } = useThree();
  const controls = useMemo(() => new OrbitControls(camera), [camera]);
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
  useEffect(() => { controls.mouseButtons.LEFT = editMode === 'move' || editMode === 'ceiling' ? null : MOUSE.ROTATE; }, [controls, editMode]);
  useFrame(() => { if (controls.enabled) controls.update(); });

  useLayoutEffect(() => {
    const lens = camera as PerspectiveCamera;
    controls.maxDistance = Math.max(layout.widthM, layout.heightM) * 4;
    controls.enabled = !cameraView && !dragActive.current;
    lens.near = 0.03;
    lens.zoom = 1;
    if (cameraView) {
      const pose = cameraPose(cameraView, layout), projection = cameraProjection(cameraView);
      lens.fov = projection.vfov;
      lens.aspect = projection.aspect;
      lens.far = Math.max(60, Math.hypot(layout.widthM, layout.heightM) * 2);
      lens.up.copy(cameraBasis(cameraView).up);
      lens.position.copy(pose.position);
      lens.lookAt(pose.position.clone().add(pose.direction));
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
    lens.updateProjectionMatrix();
    invalidate();
  }, [camera, controls, cameraView, reset, layout.name, layout.widthM, layout.heightM, layout.floorPolygon, layout.ceilingHeight, size.width, size.height, invalidate, dragActive]);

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
      <N8AO aoRadius={0.34} distanceFalloff={0.8} intensity={1.18} quality="low" />
      <Bloom mipmapBlur luminanceThreshold={1.4} intensity={0.16} />
      <BrightnessContrast brightness={-0.015} contrast={0.08} />
      <HueSaturation saturation={0.16} />
      <SMAA />
      <ToneMapping mode={ToneMappingMode.ACES_FILMIC} />
    </EffectComposer>
  );
}

function Wall({ segment, height, cutaway, fullBright, wallTex }: { segment: WallSegment; height: number; cutaway: boolean; fullBright: boolean; wallTex: Texture | null }) {
  const group = useRef<Group>(null);
  const [ax, az] = segment.start, [bx, bz] = segment.end;
  const cx = (ax + bx) / 2, cz = (az + bz) / 2, length = Math.hypot(bx - ax, bz - az);
  useFrame(({ camera }) => {
    if (group.current) group.current.visible = !cutaway || (camera.position.x - cx) * segment.outward[0] + (camera.position.z - cz) * segment.outward[1] < 0.05;
  });
  return <group position={[cx, 0, cz]} rotation={[0, -Math.atan2(bz - az, bx - ax), 0]}>
    {!segment.opening && <>
      <Block size={[length + 0.018, 0.095, 0.138]} at={[0, 0.0475, 0]} color="#7f857b" roughness={0.5} metalness={0.14} />
      <Block size={[length + 0.015, 0.04, 0.132]} at={[0, 0.115, 0]} color="#9fa194" roughness={0.58} metalness={0.08} />
      <mesh position={[0, 0.004, 0]} rotation={[-Math.PI / 2, 0, 0]} raycast={() => {}}>
        <planeGeometry args={[length + 0.04, 0.34]} />
        <meshBasicMaterial color="#1b211b" transparent opacity={fullBright ? 0.04 : 0.14} depthWrite={false} />
      </mesh>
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

function FloorOverlay({ layout, cells, view, showGrid, riskFilter }: Pick<StoreSceneProps, 'layout' | 'cells' | 'view' | 'showGrid' | 'riskFilter'>) {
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
    if (view !== 'off') for (const cell of cells) {
      if (cell.solid || (view === 'risk' && riskFilter && priorityBand(cell.w) !== riskFilter)) continue;
      context.fillStyle = view === 'dori' ? DORI_COLOR[cell.dori] : riskColor(cell.w);
      context.fillRect(cell.cx - layout.gridM / 2, cell.cy - layout.gridM / 2, layout.gridM, layout.gridM);
    }
    if (showGrid) {
      context.strokeStyle = '#7b837322'; context.lineWidth = 0.009;
      context.beginPath();
      for (let x = 0; x <= layout.widthM; x += layout.gridM) { context.moveTo(x, 0); context.lineTo(x, layout.heightM); }
      for (let y = 0; y <= layout.heightM; y += layout.gridM) { context.moveTo(0, y); context.lineTo(layout.widthM, y); }
      context.stroke();
    }
    const result = new CanvasTexture(canvas); result.colorSpace = SRGBColorSpace;
    return result;
  }, [layout.widthM, layout.heightM, layout.gridM, layout.floorPolygon, cells, view, showGrid, riskFilter]);
  useEffect(() => () => texture?.dispose(), [texture]);
  return texture && <mesh rotation={[-Math.PI / 2, 0, 0]} position={[layout.widthM / 2, 0.012, layout.heightM / 2]} raycast={() => {}}>
    <planeGeometry args={[layout.widthM, layout.heightM]} />
    <meshBasicMaterial map={texture} transparent depthWrite={false} polygonOffset polygonOffsetFactor={-1} />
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

export function StoreScene(props: StoreSceneProps) {
  const { layout, selected, cameraView } = props;
  const observationView = Boolean(props.observationView && !cameraView);
  const controlsRef = useRef<OrbitControls | null>(null), dragActive = useRef(false);
  const keyLightRef = useRef<DirectionalLight | null>(null);
  const { scene } = useThree();
  const cameraViewRef = useRef(cameraView);
  cameraViewRef.current = cameraView;
  const canMove = !props.readOnly && !cameraView && !observationView && props.editMode === 'move';
  const onInteraction = useCallback((active: boolean) => {
    dragActive.current = active;
    if (controlsRef.current) controlsRef.current.enabled = !active && !cameraViewRef.current;
  }, []);
  const shape = useMemo(() => floorShape(layout), [layout.widthM, layout.heightM, layout.floorPolygon]);
  const outline = useMemo(() => floorOutline(layout), [layout.widthM, layout.heightM, layout.floorPolygon]);
  const walls = useMemo(() => wallSegments(layout), [layout.widthM, layout.heightM, layout.floorPolygon, layout.obstacles]);
  const anchors = useMemo(() => props.showAnchors ? wallAnchors(layout.widthM, layout.heightM, Math.max(0.5, layout.gridM), layout.floorPolygon) : [], [props.showAnchors, layout.widthM, layout.heightM, layout.gridM, layout.floorPolygon]);
  const wallHeight = ceilingHeightFor(layout);
  const placingCamera = !props.readOnly && !cameraView && !observationView && props.editMode === 'ceiling';
  const productLimit = Math.min(480, Math.floor(9600 / Math.max(1, layout.obstacles.length)));
  const selectedCamera = selected?.kind === 'cam' ? layout.cameras.find(c => c.id === selected.id) : undefined;

  const floorTex = useMemo(() => createFloorTileTexture(), []);
  const floorRoughTex = useMemo(() => createFloorRoughnessTexture(), []);
  const wallTex = useMemo(() => createWallPlasterTexture(), []);
  const woodTex = useMemo(() => createWoodTexture(), []);
  const ceilingTex = useMemo(() => createCeilingTileTexture(), []);
  const shadowTex = useMemo(() => createSoftShadowTexture(), []);
  useEffect(() => () => { floorTex?.dispose(); floorRoughTex?.dispose(); wallTex?.dispose(); woodTex?.dispose(); ceilingTex?.dispose(); shadowTex?.dispose(); }, [floorTex, floorRoughTex, wallTex, woodTex, ceilingTex, shadowTex]);

  const fullBright = Boolean(props.fullBright) && !observationView;
  const cx = layout.widthM / 2, cz = layout.heightM / 2;
  const maxDim = Math.max(layout.widthM, layout.heightM);
  const shadowSpan = Math.max(7, maxDim * 0.68);
  const ledColsX = Math.max(1, Math.min(3, Math.round(layout.widthM / 4.5)));
  const ledColsZ = Math.max(1, Math.min(2, Math.round(layout.heightM / 4.5)));
  const coolerAnchor = layout.obstacles.find(o => o.fixture === 'fridge' || o.fixture === 'freezer');
  const warmAnchor = layout.obstacles.find(o => o.fixture === 'bakery-case' || o.fixture === 'snack-bar' || o.type === 'pos');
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

  return <>
    <color attach="background" args={[observationView ? '#000000' : cameraView ? '#e2e8e3' : '#e5e4da']} />
    {!observationView && !cameraView && <fog attach="fog" args={['#e5e4da', Math.max(48, maxDim * 4.5), Math.max(115, maxDim * 9)]} />}
    <StudioEnvironment observationView={observationView} fullBright={fullBright} />
    {fullBright ? <>
      <ambientLight intensity={0.65} />
      <hemisphereLight args={['#ffffff', '#cdd3c8', 1.15]} />
      <directionalLight ref={keyLightRef} position={[cx - shadowSpan * 0.55, 16, cz + shadowSpan * 0.65]} intensity={1.1} color="#ffffff" />
      <directionalLight position={[cx + shadowSpan * 0.7, 12, cz - shadowSpan * 0.6]} intensity={0.68} color="#f5f8fc" />
    </> : <>
      <ambientLight intensity={0.11} />
      <hemisphereLight args={['#fffdf6', '#6e786e', 0.45]} />
      <directionalLight
        ref={keyLightRef}
        position={[cx - shadowSpan * 0.5, 13, cz + shadowSpan * 0.55]}
        intensity={1.58}
        color="#fff8ea"
        castShadow
        shadow-mapSize={[2048, 2048]}
        shadow-bias={-0.00018}
        shadow-normalBias={0.009}
        shadow-radius={2}
        shadow-camera-left={-shadowSpan}
        shadow-camera-right={shadowSpan}
        shadow-camera-top={shadowSpan}
        shadow-camera-bottom={-shadowSpan}
        shadow-camera-near={1}
        shadow-camera-far={50}
      />
      <directionalLight position={[cx + shadowSpan * 0.65, 9, cz - shadowSpan * 0.55]} intensity={0.38} color="#d6e8fb" />
      {Array.from({ length: ledColsX }, (_, ix) =>
        Array.from({ length: ledColsZ }, (__, iz) => (
          <pointLight
            key={`aisle-light-${ix}-${iz}`}
            position={[((ix + 0.5) * layout.widthM) / ledColsX, Math.max(2.5, wallHeight - 0.18), ((iz + 0.5) * layout.heightM) / ledColsZ]}
            intensity={1.85}
            distance={8.2}
            decay={1.75}
            color="#fff5df"
          />
        ))
      )}
      {coolerAnchor && (
        <pointLight
          position={[coolerAnchor.x + coolerAnchor.w / 2, Math.min(wallHeight - 0.25, coolerAnchor.elev + 0.3), coolerAnchor.y + coolerAnchor.h / 2]}
          intensity={0.72}
          distance={4.2}
          decay={1.8}
          color="#bce7ff"
        />
      )}
      {warmAnchor && (
        <pointLight
          position={[warmAnchor.x + warmAnchor.w / 2, Math.min(wallHeight - 0.25, warmAnchor.elev + 0.6), warmAnchor.y + warmAnchor.h / 2]}
          intensity={0.82}
          distance={4.5}
          decay={1.8}
          color="#ffd394"
        />
      )}
    </>}
    <CameraController layout={layout} cameraView={cameraView} reset={props.reset} focusCell={props.focusCell} controlsRef={controlsRef} dragActive={dragActive} editMode={placingCamera ? 'ceiling' : canMove ? 'move' : 'orbit'} />
    {!observationView && !cameraView && (
      <mesh position={[cx, -0.154, cz]} rotation={[-Math.PI / 2, 0, 0]} receiveShadow raycast={() => {}}>
        <planeGeometry args={[maxDim * 8, maxDim * 8]} />
        <meshStandardMaterial color="#e8e7dd" roughness={0.96} metalness={0} />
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
    {!observationView && <FloorOverlay layout={layout} cells={props.cells} view={props.view} showGrid={props.showGrid} riskFilter={props.riskFilter} />}
    <group visible={Boolean(cameraView)} userData={{ observationWall: true, physicalCeiling: true }}>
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
    {!cameraView && !observationView && (props.showCeilingGrid || placingCamera) && <CeilingGrid layout={layout} placing={placingCamera} onAdd={props.onAddCamera} />}
    {walls.map((wall, i) => <Wall key={i} segment={wall} height={wallHeight} cutaway={!cameraView && props.cutaway} fullBright={fullBright} wallTex={wallTex} />)}
    {layout.obstacles.map(o => <DraggableObject3D key={o.id} center={[o.x + o.w / 2, o.y + o.h / 2]}
      selection={{ kind: 'obs', id: o.id }} enabled={canMove && Boolean(props.onMoveObstacle)}
      onSelect={props.onSelect} onMove={(x, y) => props.onMoveObstacle?.(o.id, x, y)} onInteraction={onInteraction}>
      <Fixture3D obstacle={o} outline={outline} obstacles={layout.obstacles} productLimit={productLimit} woodTex={woodTex} shadowTex={shadowTex} selected={!observationView && selected?.kind === 'obs' && selected.id === o.id} onSelect={props.onSelect} />
    </DraggableObject3D>)}
    {!cameraView && !observationView && layout.cameras.map(c => <DraggableObject3D key={c.id} center={[c.x, c.y]} planeHeight={c.height}
      selection={{ kind: 'cam', id: c.id }} enabled={canMove && cameraMount(c) === 'ceiling' && Boolean(props.onMoveCamera)}
      onSelect={props.onSelect} onMove={(x, y) => props.onMoveCamera?.(c.id, x, y)} onInteraction={onInteraction}>
      <CameraModel3D camera={c} layout={layout} selected={selected?.kind === 'cam' && selected.id === c.id} onSelect={props.onSelect} onCameraView={props.onCameraView} />
    </DraggableObject3D>)}
    {!cameraView && !observationView && selectedCamera && <CameraFrustum camera={selectedCamera} layout={layout} />}
    {!cameraView && !observationView && anchors.map(([x, z], i) => <mesh key={i} position={[x, 0.03, z]} rotation={[-Math.PI / 2, 0, 0]} raycast={() => {}}>
      <circleGeometry args={[0.035, 8]} /><meshBasicMaterial color="#6a9790" />
    </mesh>)}
    {props.people.map(person => <DraggableObject3D key={person.id} center={[person.x, person.y]}
      selection={{ kind: 'person', id: person.id }} enabled={canMove && Boolean(props.onMovePerson)}
      onSelect={props.onSelect} onMove={(x, y) => props.onMovePerson?.({ ...person, x, y })} onInteraction={onInteraction}>
      <PersonModel3D person={person} obstacles={layout.obstacles} shadowTex={shadowTex} selected={!observationView && selected?.kind === 'person' && selected.id === person.id} onSelect={props.onSelect} />
    </DraggableObject3D>)}
    {(cameraView || observationView) && props.imageEffectSupported !== false && <CameraImageEffect layout={layout} people={props.people} cameraView={cameraView} />}
    {props.focusCell && !cameraView && !observationView && <mesh position={[(props.focusCell.c + 0.5) * layout.gridM, 0.025, (props.focusCell.r + 0.5) * layout.gridM]} rotation={[-Math.PI / 2, 0, 0]} raycast={() => {}}>
      <ringGeometry args={[layout.gridM * 0.5, layout.gridM * 0.64, 32]} /><meshBasicMaterial color="#ac4f37" />
    </mesh>}
    <StoreEffects enabled={!fullBright && !observationView && !cameraView} />
  </>;
}
