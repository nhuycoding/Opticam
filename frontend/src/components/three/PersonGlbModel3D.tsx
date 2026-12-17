import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import type { Group, Material, Mesh, MeshStandardMaterial, Object3D, Texture } from 'three';
import { GLTFLoader, type GLTF } from 'three/examples/jsm/loaders/GLTFLoader.js';
import * as SkeletonUtils from 'three/examples/jsm/utils/SkeletonUtils.js';
import type { Layout, Obstacle, Person } from '../../types';
import type { Selection } from '../canvas/shared';
import { isCashierPerson } from '../../core/person';
import { isWalkablePoint } from './firstPersonNav';
import { getSharedBasicMaterial, UNIT_PLANE } from './renderPool';
import {
  CashierScanner3D,
  CoffeeCup3D,
  MerchandiseBox3D,
  ShoppingBag3D,
  ShoppingBasket3D,
  Smartphone3D,
} from './PersonProps3D';
import {
  buildNearbyShelfSpots,
  findNearbySeat,
  findNearestPosYaw,
  HAIR_COLORS,
  lerpVal,
  PANT_COLORS,
  SHIRT_COLORS,
  SHOE_COLORS,
  shortestAngleDiff,
  SKIN_TONES,
  type CashierMode,
  type SeatPose,
  type ShelfSpot,
  type ShopperState,
} from './PersonModel3D';

export const GLB_PERSON_URLS = {
  cashier: '/models/cashier.glb',
  shoppers: ['/models/shopper-1.glb', '/models/shopper-2.glb', '/models/shopper-3.glb'] as const,
};

const glbCache = new Map<string, Promise<GLTF | null>>();

function canLoadGlbAssets(): boolean {
  if (typeof window === 'undefined' || typeof fetch === 'undefined') return false;
  if (typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent)) return false;
  return true;
}

function loadGlbCached(url: string): Promise<GLTF | null> {
  if (!canLoadGlbAssets()) return Promise.resolve(null);
  let cached = glbCache.get(url);
  if (!cached) {
    const loader = new GLTFLoader();
    cached = new Promise<GLTF | null>((resolve) => {
      loader.load(
        url,
        (gltf) => resolve(gltf),
        undefined,
        () => resolve(null)
      );
    });
    glbCache.set(url, cached);
  }
  return cached;
}

export function usePersonGlb(url: string): GLTF | null {
  const [gltf, setGltf] = useState<GLTF | null>(null);

  useEffect(() => {
    let active = true;
    loadGlbCached(url).then((loaded) => {
      if (active) setGltf(loaded);
    });
    return () => {
      active = false;
    };
  }, [url]);

  return gltf;
}

interface BoneEntry {
  bone: Object3D;
  rest: THREE.Quaternion;
  pWorld: THREE.Quaternion;
  pWorldInv: THREE.Quaternion;
}

interface FingerEntry {
  entry: BoneEntry;
  weight: number;
}

interface RigHandle {
  hips?: BoneEntry;
  hipsRestPos: THREE.Vector3;
  abdomen?: BoneEntry;
  torso?: BoneEntry;
  chest?: BoneEntry;
  neck?: BoneEntry;
  head?: BoneEntry;
  upperArmL?: BoneEntry;
  lowerArmL?: BoneEntry;
  handL?: BoneEntry;
  palmMidL?: BoneEntry;
  upperArmR?: BoneEntry;
  lowerArmR?: BoneEntry;
  handR?: BoneEntry;
  palmMidR?: BoneEntry;
  fingersL: FingerEntry[];
  fingersR: FingerEntry[];
  thumbsL: BoneEntry[];
  thumbsR: BoneEntry[];
  upperLegL?: BoneEntry;
  lowerLegL?: BoneEntry;
  footL?: BoneEntry;
  upperLegR?: BoneEntry;
  lowerLegR?: BoneEntry;
  footR?: BoneEntry;
  hipJointY: number;
}

const AXIS_X = new THREE.Vector3(1, 0, 0);
const AXIS_Y = new THREE.Vector3(0, 1, 0);
const AXIS_Z = new THREE.Vector3(0, 0, 1);

const Q_ARM_DOWN_L = new THREE.Quaternion().setFromAxisAngle(AXIS_Z, -1.36);
const Q_ARM_DOWN_R = new THREE.Quaternion().setFromAxisAngle(AXIS_Z, 1.36);
const Q_ARM_DOWN_L_INV = Q_ARM_DOWN_L.clone().invert();
const Q_ARM_DOWN_R_INV = Q_ARM_DOWN_R.clone().invert();
const Q_IDENTITY = new THREE.Quaternion();

const tmpQ1 = new THREE.Quaternion();
const tmpQ2 = new THREE.Quaternion();
const tmpQ3 = new THREE.Quaternion();
const tmpQArm = new THREE.Quaternion();
const tmpQElbow = new THREE.Quaternion();
const tmpPos = new THREE.Vector3();
const tmpTip = new THREE.Vector3();
const tmpPalmOffset = new THREE.Vector3();
const tmpWorldPos = new THREE.Vector3();
const tmpEuler = new THREE.Euler(0, 0, 0, 'YXZ');

function normalizeBoneKey(name: string): string {
  return name.replace(/[^a-zA-Z0-9]/g, '').toLowerCase();
}

function captureBone(boneMap: Map<string, Object3D>, name: string): BoneEntry | undefined {
  const bone = boneMap.get(normalizeBoneKey(name));
  if (!bone || !bone.parent) return undefined;
  const pWorld = new THREE.Quaternion();
  bone.parent.getWorldQuaternion(pWorld);
  return {
    bone,
    rest: bone.quaternion.clone(),
    pWorld,
    pWorldInv: pWorld.clone().invert(),
  };
}

function captureFingers(boneMap: Map<string, Object3D>, side: 'L' | 'R'): FingerEntry[] {
  const specs: Array<[string, number]> = [
    ['Index', 0.9],
    ['Middle', 1.0],
    ['Ring', 1.1],
    ['Pinky', 1.2],
  ];
  const entries: FingerEntry[] = [];
  for (const [finger, weight] of specs) {
    for (let seg = 1; seg <= 4; seg += 1) {
      const captured = captureBone(boneMap, `${finger}${seg}.${side}`);
      if (captured) entries.push({ entry: captured, weight });
    }
  }
  return entries;
}

function captureThumbs(boneMap: Map<string, Object3D>, side: 'L' | 'R'): BoneEntry[] {
  const entries: BoneEntry[] = [];
  for (let seg = 1; seg <= 3; seg += 1) {
    const captured = captureBone(boneMap, `Thumb${seg}.${side}`);
    if (captured) entries.push(captured);
  }
  return entries;
}

function buildRigHandle(clone: Object3D): RigHandle {
  clone.position.set(0, 0, 0);
  clone.rotation.set(0, 0, 0);
  clone.scale.set(1, 1, 1);
  clone.updateMatrixWorld(true);

  const boneMap = new Map<string, Object3D>();
  clone.traverse((obj) => {
    if (!obj.name) return;
    const key = normalizeBoneKey(obj.name);
    const existing = boneMap.get(key);
    if (!existing || (obj as THREE.Bone).isBone) {
      boneMap.set(key, obj);
    }
  });

  const hips = captureBone(boneMap, 'Hips');
  const upperLegL = captureBone(boneMap, 'UpperLeg.L');
  const hipWorldPos = new THREE.Vector3();
  if (upperLegL) {
    upperLegL.bone.getWorldPosition(hipWorldPos);
  } else {
    hipWorldPos.set(0, 0.96, 0);
  }

  return {
    hips,
    hipsRestPos: hips ? hips.bone.position.clone() : new THREE.Vector3(),
    abdomen: captureBone(boneMap, 'Abdomen'),
    torso: captureBone(boneMap, 'Torso'),
    chest: captureBone(boneMap, 'Chest'),
    neck: captureBone(boneMap, 'Neck'),
    head: captureBone(boneMap, 'Head'),
    upperArmL: captureBone(boneMap, 'UpperArm.L'),
    lowerArmL: captureBone(boneMap, 'LowerArm.L'),
    handL: captureBone(boneMap, 'Hand.L'),
    palmMidL: captureBone(boneMap, 'Middle2.L') ?? captureBone(boneMap, 'Middle1.L'),
    upperArmR: captureBone(boneMap, 'UpperArm.R'),
    lowerArmR: captureBone(boneMap, 'LowerArm.R'),
    handR: captureBone(boneMap, 'Hand.R'),
    palmMidR: captureBone(boneMap, 'Middle2.R') ?? captureBone(boneMap, 'Middle1.R'),
    fingersL: captureFingers(boneMap, 'L'),
    fingersR: captureFingers(boneMap, 'R'),
    thumbsL: captureThumbs(boneMap, 'L'),
    thumbsR: captureThumbs(boneMap, 'R'),
    upperLegL,
    lowerLegL: captureBone(boneMap, 'LowerLeg.L'),
    footL: captureBone(boneMap, 'Foot.L'),
    upperLegR: captureBone(boneMap, 'UpperLeg.R'),
    lowerLegR: captureBone(boneMap, 'LowerLeg.R'),
    footR: captureBone(boneMap, 'Foot.R'),
    hipJointY: hipWorldPos.y,
  };
}

function applyCharQuat(entry: BoneEntry | undefined, qChar: THREE.Quaternion) {
  if (!entry) return;
  entry.bone.quaternion
    .copy(entry.pWorldInv)
    .multiply(qChar)
    .multiply(entry.pWorld)
    .multiply(entry.rest);
}

function applyCharEulerXYZ(entry: BoneEntry | undefined, rx: number, ry: number, rz: number) {
  if (!entry) return;
  tmpQ1.setFromAxisAngle(AXIS_Y, ry);
  tmpQ2.setFromAxisAngle(AXIS_X, rx);
  tmpQ3.setFromAxisAngle(AXIS_Z, rz);
  tmpQ1.multiply(tmpQ2).multiply(tmpQ3);
  applyCharQuat(entry, tmpQ1);
}

function applyArmPose(
  upper: BoneEntry | undefined,
  lower: BoneEntry | undefined,
  isLeft: boolean,
  armX: number,
  armY: number,
  armZ: number,
  elbowX: number
) {
  const qDown = isLeft ? Q_ARM_DOWN_L : Q_ARM_DOWN_R;
  const qDownInv = isLeft ? Q_ARM_DOWN_L_INV : Q_ARM_DOWN_R_INV;

  tmpQ1.setFromAxisAngle(AXIS_Y, armY);
  tmpQ2.setFromAxisAngle(AXIS_X, armX);
  tmpQ3.setFromAxisAngle(AXIS_Z, armZ);
  tmpQArm.copy(tmpQ1).multiply(tmpQ2).multiply(tmpQ3).multiply(qDown);
  applyCharQuat(upper, tmpQArm);

  tmpQ2.setFromAxisAngle(AXIS_X, elbowX);
  tmpQElbow.copy(qDownInv).multiply(tmpQ2).multiply(qDown);
  applyCharQuat(lower, tmpQElbow);
}

function applyHandCurl(rig: RigHandle, isLeft: boolean, grip: boolean, gentle = false) {
  const curl = gentle ? 0.38 : grip ? 0.68 : 0.34;
  const sideSign = isLeft ? -1 : 1;
  const fingers = isLeft ? rig.fingersL : rig.fingersR;
  const thumbs = isLeft ? rig.thumbsL : rig.thumbsR;

  for (const { entry, weight } of fingers) {
    applyCharQuat(entry, tmpQ1.setFromAxisAngle(AXIS_Z, sideSign * curl * weight));
  }

  const thumbX = gentle ? 0.24 : grip ? 0.42 : 0.22;
  const thumbY = sideSign * (gentle ? 0.18 : grip ? 0.3 : 0.16);
  for (const entry of thumbs) {
    applyCharEulerXYZ(entry, thumbX, thumbY, 0);
  }
}

function styleClonedMaterials(
  clone: Object3D,
  options: {
    shirt: string;
    pants: string;
    skin: string;
    hair: string;
    shoe: string;
    isStaff: boolean;
    selected: boolean;
  }
): Material[] {
  const created: Material[] = [];
  clone.traverse((obj) => {
    const mesh = obj as Mesh;
    if (!mesh.isMesh) return;
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    if ((mesh as THREE.SkinnedMesh).isSkinnedMesh) {
      mesh.frustumCulled = false;
    }

    const srcMats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    const clonedMats = srcMats.map((m) => {
      const mat = m.clone() as MeshStandardMaterial;
      created.push(mat);
      const name = (mat.name || '').toLowerCase();

      if (mat.roughness !== undefined && !name.includes('eye')) {
        mat.roughness = 0.85;
        mat.metalness = 0.02;
      }

      if (name === 'skin') {
        mat.color.set(options.skin);
      } else if (name === 'skin_darker') {
        mat.color.set(options.skin).multiplyScalar(0.84);
      } else if (options.isStaff) {
        if (name === 'worker_vest') {
          mat.color.set(options.selected ? '#b68552' : '#2b453d');
        } else if (name === 'worker_yellow') {
          mat.color.set(options.selected ? '#cfa274' : '#4b6c61');
        } else if (name === 'brown2' || name === 'brown_02' || name === 'brown') {
          mat.color.set('#37413d');
        } else if (name === 'darkbrown' || name === 'hair') {
          mat.color.set(options.hair);
        } else if (name === 'white') {
          mat.color.set('#e8e4da');
        }
      } else {
        if (name === 'purple' || name === 'orange' || name === 'red_dark' || name === 'lightbrown') {
          mat.color.set(options.shirt);
        } else if (name === 'lightblue' || name === 'grey') {
          mat.color.set(options.pants);
        } else if (name === 'hair' || name === 'hair_blond' || name === 'hair_brown') {
          mat.color.set(options.hair);
        } else if (name === 'brown') {
          mat.color.set(options.shoe);
        } else if (name === 'white') {
          mat.color.set('#ebe8e0');
        }
      }

      if (options.selected && !name.includes('eye') && !name.includes('skin')) {
        mat.emissive?.set('#4a3016');
        mat.emissiveIntensity = 0.2;
      } else if (mat.emissive) {
        mat.emissive.set('#000000');
        mat.emissiveIntensity = 0;
      }
      return mat;
    });

    mesh.material = Array.isArray(mesh.material) ? clonedMats : clonedMats[0];
  });
  return created;
}

export const PersonGlbModel3D = memo(function PersonGlbModel3D({
  gltf,
  person,
  obstacles,
  layout,
  animate = false,
  shadowTex = null,
  hideShadow = false,
  selected,
  onSelect,
}: {
  gltf: GLTF;
  person: Person;
  obstacles?: Obstacle[];
  layout?: Layout;
  animate?: boolean;
  shadowTex?: Texture | null;
  hideShadow?: boolean;
  selected: boolean;
  onSelect: (selection: Selection) => void;
}) {
  const variation = useMemo(
    () => Array.from(person.id).reduce((sum, letter, idx) => sum + letter.charCodeAt(0) * (idx + 1), 0),
    [person.id]
  );
  const isCashier = isCashierPerson(person, obstacles);

  const seat: SeatPose | null = useMemo(() => findNearbySeat(person, obstacles, layout), [person, obstacles, layout]);
  const posYaw = useMemo(() => (isCashier ? findNearestPosYaw(person, obstacles) : null), [isCashier, person, obstacles]);
  const seated = Boolean(seat);
  const baseX = seat ? seat.x : person.x;
  const baseZ = seat ? seat.y : person.y;
  const baseYaw = seat ? seat.yaw : posYaw ?? ((variation % 7) - 3) * 0.24;
  const modelScale = 0.94 + (variation % 5) * 0.014;

  const shirt = selected ? '#b68552' : isCashier ? '#4b6c61' : SHIRT_COLORS[variation % SHIRT_COLORS.length];
  const pants = isCashier ? '#37413d' : PANT_COLORS[variation % PANT_COLORS.length];
  const skin = SKIN_TONES[variation % SKIN_TONES.length];
  const hair = HAIR_COLORS[(variation >> 1) % HAIR_COLORS.length];
  const shoe = SHOE_COLORS[variation % SHOE_COLORS.length];
  const pose = isCashier ? 0 : variation % 4;

  const leftHandFree = !isCashier && !seated && (pose === 0 || pose === 2);
  const rightHandFree = !isCashier && !seated && (pose === 0 || pose === 1);
  const hasBasket = !isCashier && !seated && pose === 1;
  const hasFreeHand = leftHandFree || rightHandFree;
  const useLeftHand = !rightHandFree && leftHandFree;
  const bothHandsFree = leftHandFree && rightHandFree;

  const { clonedScene, rig } = useMemo(() => {
    const clone = SkeletonUtils.clone(gltf.scene);
    const rigHandle = buildRigHandle(clone);
    return { clonedScene: clone, rig: rigHandle };
  }, [gltf]);

  useEffect(() => {
    const mats = styleClonedMaterials(clonedScene, {
      shirt,
      pants,
      skin,
      hair,
      shoe,
      isStaff: isCashier,
      selected,
    });
    return () => {
      for (const m of mats) m.dispose();
    };
  }, [clonedScene, shirt, pants, skin, hair, shoe, isCashier, selected]);

  const seatDrop = seat ? seat.seatY + 0.05 - rig.hipJointY * modelScale : 0;

  const rootRef = useRef<Group>(null);
  const modelWrapRef = useRef<Group>(null);
  const leftHandPropRef = useRef<Group>(null);
  const rightHandPropRef = useRef<Group>(null);
  const heldItemRef = useRef<Group>(null);
  const basketAddedItemRef = useRef<Group>(null);
  const frameCountRef = useRef(variation);
  const accumDeltaRef = useRef(0);
  const handCacheRef = useRef<{
    rig: RigHandle | null;
    leftGrip: boolean | null;
    rightGrip: boolean | null;
    holdingPhone: boolean | null;
  }>({ rig: null, leftGrip: null, rightGrip: null, holdingPhone: null });

  const shelfSpots = useMemo(
    () => (seated || isCashier ? [] : buildNearbyShelfSpots(baseX, baseZ, layout)),
    [seated, isCashier, baseX, baseZ, layout]
  );

  // Rest joint parameters in anatomical character coordinates
  // Note: for Left arm (+X), inward Z < 0, outward Z > 0; for Right arm (-X), inward Z > 0, outward Z < 0.
  const baseLeftArmX = seated ? -0.35 : pose === 1 ? -0.18 : pose === 3 ? -0.12 : 0.04;
  const baseRightArmX = seated ? -0.42 : pose === 0 ? -0.44 : pose === 2 ? -0.28 : pose === 3 ? -0.34 : 0.04;
  const baseRightArmY = !seated && pose === 2 ? 0.22 : 0;
  const baseLeftForearmX = seated ? -0.68 : pose === 1 ? -0.35 : pose === 3 ? -0.25 : -0.16;
  const baseRightForearmX = seated ? -0.72 : pose === 0 ? -0.52 : pose === 2 ? -0.78 : pose === 3 ? -0.68 : -0.14;
  const baseHeadX = seated ? 0.04 : pose === 0 ? -0.04 : pose === 2 ? 0.14 : 0.02;
  const baseHeadY = seated ? 0 : pose === 0 ? 0.12 : -0.08;

  const poseStateRef = useRef({
    bodyY: seatDrop,
    bodyX: 0,
    headX: baseHeadX,
    headY: baseHeadY,
    lArmX: baseLeftArmX,
    lArmY: 0,
    lArmZ: 0.04,
    rArmX: baseRightArmX,
    rArmY: baseRightArmY,
    rArmZ: -0.04,
    lForearmX: baseLeftForearmX,
    rForearmX: baseRightForearmX,
    lLegX: seated ? -1.42 : 0,
    rLegX: seated ? -1.42 : 0,
    lKneeX: seated ? 1.42 : 0,
    rKneeX: seated ? 1.42 : 0,
  });

  const simRef = useRef({
    x: baseX,
    z: baseZ,
    yaw: baseYaw,
    heading: ((variation % 12) / 12) * Math.PI * 2,
    speed: 0.58 + (variation % 5) * 0.05,
    phase: (variation % 628) / 100,
    idleTime: 0,
    seed: (variation % 997) + 1,
    cashierMode: (['scan', 'register', 'greet'] as const)[variation % 3] as CashierMode,
    cashierTimer: 2.2 + (variation % 4) * 0.7,
    shopperState: (!seated && !isCashier && !selected && Boolean(layout) && variation % 5 !== 0 ? 'walk' : 'browse') as ShopperState,
    stateTimer: 1.5 + (variation % 4) * 0.8,
    stateElapsed: 0,
    targetSpot: null as ShelfSpot | null,
    lastProgressX: baseX,
    lastProgressZ: baseZ,
    stuckTimer: 0,
    briskEscapeTimer: 0,
    shelfVisits: variation % 3,
  });

  const getPalmLocalPos = (
    root: Object3D,
    hand: BoneEntry | undefined,
    palmMid: BoneEntry | undefined,
    out: THREE.Vector3
  ): boolean => {
    if (!hand) return false;
    hand.bone.getWorldPosition(out);
    if (palmMid) {
      palmMid.bone.getWorldPosition(tmpTip);
      out.lerp(tmpTip, 0.78);
    }
    root.worldToLocal(out);
    return true;
  };

  const syncHandsAndProps = () => {
    const root = rootRef.current;
    const wrap = modelWrapRef.current;
    if (!root || !wrap) return;
    root.updateMatrixWorld(true);

    const p = poseStateRef.current;
    if (leftHandPropRef.current && getPalmLocalPos(root, rig.handL, rig.palmMidL, tmpPos)) {
      leftHandPropRef.current.position.copy(tmpPos);
      if ((pose === 1 || pose === 3) && !isCashier && !seated) {
        // Basket and paper bag hang naturally downward under gravity
        leftHandPropRef.current.rotation.set(p.lArmX * 0.18, p.lArmY, 0);
      } else {
        leftHandPropRef.current.rotation.set(p.lArmX + p.lForearmX, p.lArmY, p.lArmZ);
      }
      leftHandPropRef.current.updateMatrixWorld(true);
    }

    if (rightHandPropRef.current && getPalmLocalPos(root, rig.handR, rig.palmMidR, tmpPos)) {
      rightHandPropRef.current.position.copy(tmpPos);
      if (pose === 3 && !isCashier) {
        rightHandPropRef.current.rotation.set(p.rArmX * 0.12, p.rArmY, 0);
      } else if (pose === 2 && !isCashier) {
        rightHandPropRef.current.rotation.set(p.rArmX * 0.15, p.rArmY, 0);
      } else {
        rightHandPropRef.current.rotation.set(p.rArmX + p.rForearmX, p.rArmY, p.rArmZ);
      }
      rightHandPropRef.current.updateMatrixWorld(true);
    }

    if (heldItemRef.current) {
      const handBone = useLeftHand ? rig.handL : rig.handR;
      const palmBone = useLeftHand ? rig.palmMidL : rig.palmMidR;
      const ax = useLeftHand ? p.lArmX : p.rArmX;
      const ay = useLeftHand ? p.lArmY : p.rArmY;
      const az = useLeftHand ? p.lArmZ : p.rArmZ;
      const fx = useLeftHand ? p.lForearmX : p.rForearmX;
      if (getPalmLocalPos(root, handBone, palmBone, tmpPos)) {
        const sideSign = useLeftHand ? 1 : -1;
        tmpEuler.set(ax + fx, ay, az, 'YXZ');
        tmpPalmOffset.set(-sideSign * 0.035, -0.01, 0.015).applyEuler(tmpEuler);
        heldItemRef.current.position.copy(tmpPos).add(tmpPalmOffset);
        heldItemRef.current.rotation.set(ax + fx, ay, az);
      }
    }
  };

  const applyCurrentPoseToRig = () => {
    const p = poseStateRef.current;
    if (modelWrapRef.current) modelWrapRef.current.position.y = p.bodyY;
    applyCharEulerXYZ(rig.chest, p.bodyX * 0.65, 0, 0);
    applyCharEulerXYZ(rig.torso, p.bodyX * 0.35, 0, 0);
    applyCharEulerXYZ(rig.head, p.headX, p.headY, 0);
    applyArmPose(rig.upperArmL, rig.lowerArmL, true, p.lArmX, p.lArmY, p.lArmZ, p.lForearmX);
    applyArmPose(rig.upperArmR, rig.lowerArmR, false, p.rArmX, p.rArmY, p.rArmZ, p.rForearmX);
    const holdingPhone = pose === 2 && !isCashier;
    const holdingHeld = Boolean(heldItemRef.current?.visible);
    const leftGrip = (!isCashier && !seated && (pose === 1 || pose === 3)) || (useLeftHand && holdingHeld);
    const rightGrip = isCashier || (!seated && (pose === 2 || pose === 3)) || (!useLeftHand && hasFreeHand && holdingHeld);
    const hc = handCacheRef.current;
    const rigChanged = hc.rig !== rig;
    if (rigChanged) hc.rig = rig;
    if (rigChanged || hc.holdingPhone !== holdingPhone) {
      applyCharQuat(rig.handL, Q_IDENTITY);
      applyCharQuat(rig.handR, holdingPhone ? tmpQ1.setFromAxisAngle(AXIS_X, -1.35) : Q_IDENTITY);
    }
    if (rigChanged || hc.leftGrip !== leftGrip) {
      hc.leftGrip = leftGrip;
      applyHandCurl(rig, true, leftGrip);
    }
    if (rigChanged || hc.rightGrip !== rightGrip || hc.holdingPhone !== holdingPhone) {
      hc.rightGrip = rightGrip;
      applyHandCurl(rig, false, rightGrip, holdingPhone);
    }
    hc.holdingPhone = holdingPhone;
    applyCharEulerXYZ(rig.upperLegL, p.lLegX, 0, 0);
    applyCharEulerXYZ(rig.upperLegR, p.rLegX, 0, 0);
    applyCharEulerXYZ(rig.lowerLegL, p.lKneeX, 0, 0);
    applyCharEulerXYZ(rig.lowerLegR, p.rKneeX, 0, 0);
    syncHandsAndProps();
  };

  useLayoutEffect(() => {
    handCacheRef.current = { rig: null, leftGrip: null, rightGrip: null, holdingPhone: null };
    accumDeltaRef.current = 0;
    const s = simRef.current;
    s.x = baseX;
    s.z = baseZ;
    s.yaw = baseYaw;
    s.lastProgressX = baseX;
    s.lastProgressZ = baseZ;
    s.stuckTimer = 0;
    s.briskEscapeTimer = 0;
    s.targetSpot = shelfSpots.length ? shelfSpots[variation % shelfSpots.length] : null;
    s.shopperState = !seated && !isCashier && !selected && Boolean(layout) && variation % 5 !== 0 ? 'walk' : 'browse';
    s.stateElapsed = 0;
    s.stateTimer = s.shopperState === 'walk' ? 4.5 : 1.6 + (variation % 3) * 0.8;

    const p = poseStateRef.current;
    p.bodyY = seatDrop;
    p.bodyX = 0;
    p.headX = baseHeadX;
    p.headY = baseHeadY;
    p.lArmX = baseLeftArmX;
    p.lArmY = 0;
    p.lArmZ = 0.04;
    p.rArmX = baseRightArmX;
    p.rArmY = baseRightArmY;
    p.rArmZ = -0.04;
    p.lForearmX = baseLeftForearmX;
    p.rForearmX = baseRightForearmX;
    p.lLegX = seated ? -1.42 : 0;
    p.rLegX = seated ? -1.42 : 0;
    p.lKneeX = seated ? 1.42 : 0;
    p.rKneeX = seated ? 1.42 : 0;

    if (rootRef.current) {
      rootRef.current.position.set(baseX, 0, baseZ);
      rootRef.current.rotation.y = baseYaw;
    }
    if (heldItemRef.current) {
      heldItemRef.current.visible = false;
      heldItemRef.current.scale.set(1, 1, 1);
    }
    if (basketAddedItemRef.current) basketAddedItemRef.current.visible = false;

    applyCurrentPoseToRig();
  }, [animate, baseX, baseZ, baseYaw, seatDrop, seated, isCashier, selected, pose, layout, variation, shelfSpots, baseHeadX, baseHeadY, baseLeftArmX, baseRightArmX, baseRightArmY, baseLeftForearmX, baseRightForearmX]);

  const nextRand = (s: { seed: number }) => {
    s.seed = (s.seed * 1664525 + 1013904223) >>> 0;
    return (s.seed % 1000) / 1000;
  };

  useFrame(({ camera }, rawDelta) => {
    if (!animate) return;
    const root = rootRef.current;
    if (!root) return;

    accumDeltaRef.current += Math.min(rawDelta, 0.05);
    frameCountRef.current = (frameCountRef.current + 1) | 0;

    let farFromCam = false;
    if (camera && camera.position) {
      root.getWorldPosition(tmpWorldPos);
      farFromCam = tmpWorldPos.distanceToSquared(camera.position) > 196;
    }
    const isLowRateIdle = seated || selected || !layout || farFromCam;
    if (isLowRateIdle && (frameCountRef.current & 1) !== 0) {
      return;
    }

    const delta = Math.min(accumDeltaRef.current, 0.08);
    accumDeltaRef.current = 0;
    const s = simRef.current;
    const p = poseStateRef.current;
    const heldItem = heldItemRef.current;
    const basketAddedItem = basketAddedItemRef.current;

    s.idleTime += delta;
    s.stateElapsed += delta;
    const ease = Math.min(1, delta * 9);

    if (heldItem && (!hasFreeHand || isCashier || seated || selected || s.shopperState === 'walk' || s.shopperState === 'browse')) {
      heldItem.visible = false;
      heldItem.scale.set(1, 1, 1);
    }

    // 1. Cashier POS animations
    if (isCashier && !selected) {
      s.cashierTimer -= delta;
      if (s.cashierTimer <= 0) {
        const modes: CashierMode[] = ['scan', 'register', 'greet'];
        s.cashierMode = modes[Math.floor(nextRand(s) * modes.length) % modes.length];
        s.cashierTimer = 3.0 + nextRand(s) * 2.2;
      }

      root.position.set(baseX, 0, baseZ);
      root.rotation.y = lerpVal(root.rotation.y, baseYaw, delta * 6);
      const t = s.idleTime;

      if (s.cashierMode === 'scan') {
        p.bodyY = lerpVal(p.bodyY, Math.sin(t * 2.2) * 0.008, ease);
        p.bodyX = lerpVal(p.bodyX, 0.06, ease);
        p.headX = lerpVal(p.headX, 0.16, ease);
        p.headY = lerpVal(p.headY, Math.sin(t * 1.8) * 0.18, ease);
        p.rArmX = lerpVal(p.rArmX, -0.68, ease);
        p.rArmY = lerpVal(p.rArmY, Math.sin(t * 3.6) * 0.28, ease);
        p.rArmZ = lerpVal(p.rArmZ, 0.04, ease);
        p.rForearmX = lerpVal(p.rForearmX, -0.78 - Math.cos(t * 3.6) * 0.14, ease);
        p.lArmX = lerpVal(p.lArmX, -0.52 + Math.sin(t * 2.2) * 0.14, ease);
        p.lArmY = lerpVal(p.lArmY, 0, ease);
        p.lArmZ = lerpVal(p.lArmZ, -0.04, ease);
        p.lForearmX = lerpVal(p.lForearmX, -0.62, ease);
      } else if (s.cashierMode === 'register') {
        p.bodyY = lerpVal(p.bodyY, Math.sin(t * 1.8) * 0.006, ease);
        p.bodyX = lerpVal(p.bodyX, 0.04, ease);
        p.headX = lerpVal(p.headX, -0.02, ease);
        p.headY = lerpVal(p.headY, Math.sin(t * 1.1) * 0.08, ease);
        p.lArmX = lerpVal(p.lArmX, -0.55, ease);
        p.lArmY = lerpVal(p.lArmY, -0.06, ease);
        p.lArmZ = lerpVal(p.lArmZ, -0.04, ease);
        p.rArmX = lerpVal(p.rArmX, -0.58, ease);
        p.rArmY = lerpVal(p.rArmY, 0.06, ease);
        p.rArmZ = lerpVal(p.rArmZ, 0.04, ease);
        p.lForearmX = lerpVal(p.lForearmX, -0.82 + Math.cos(t * 6.5) * 0.08, ease);
        p.rForearmX = lerpVal(p.rForearmX, -0.86 + Math.sin(t * 7.5) * 0.09, ease);
      } else {
        p.bodyY = lerpVal(p.bodyY, Math.sin(t * 1.6) * 0.006, ease);
        p.bodyX = lerpVal(p.bodyX, 0.02, ease);
        p.headX = lerpVal(p.headX, -0.05, ease);
        p.headY = lerpVal(p.headY, Math.sin(t * 1.2) * 0.28, ease);
        p.rArmX = lerpVal(p.rArmX, -0.35, ease);
        p.rArmY = lerpVal(p.rArmY, 0, ease);
        p.rArmZ = lerpVal(p.rArmZ, -0.08, ease);
        p.rForearmX = lerpVal(p.rForearmX, -0.45 + Math.sin(t * 2.5) * 0.1, ease);
        p.lArmX = lerpVal(p.lArmX, -0.18, ease);
        p.lArmY = lerpVal(p.lArmY, 0, ease);
        p.lArmZ = lerpVal(p.lArmZ, 0.06, ease);
        p.lForearmX = lerpVal(p.lForearmX, -0.32, ease);
      }
      applyCurrentPoseToRig();
      return;
    }

    // 2. Seated / Selected idle
    if (seated || selected || !layout) {
      root.position.set(baseX, 0, baseZ);
      root.rotation.y = baseYaw;
      const idlePhase = s.idleTime * 1.7 + (variation % 11) * 0.7;
      p.bodyY = seatDrop + Math.sin(idlePhase) * 0.006;
      p.bodyX = lerpVal(p.bodyX, 0, ease);
      p.headX = baseHeadX + Math.sin(idlePhase * 0.6) * 0.03;
      p.headY = baseHeadY + Math.sin(idlePhase * 0.42) * (seated ? 0.2 : 0.12);
      p.lArmX = lerpVal(p.lArmX, baseLeftArmX + Math.sin(idlePhase * 0.8) * 0.03, ease);
      p.lArmY = lerpVal(p.lArmY, 0, ease);
      p.lArmZ = lerpVal(p.lArmZ, 0.04, ease);
      p.rArmX = lerpVal(p.rArmX, baseRightArmX + Math.cos(idlePhase * 0.75) * 0.035, ease);
      p.rArmY = lerpVal(p.rArmY, baseRightArmY, ease);
      p.rArmZ = lerpVal(p.rArmZ, -0.04, ease);
      p.lForearmX = lerpVal(p.lForearmX, baseLeftForearmX, ease);
      p.rForearmX = lerpVal(p.rForearmX, baseRightForearmX, ease);
      p.lLegX = seated ? -1.42 : lerpVal(p.lLegX, 0, ease);
      p.rLegX = seated ? -1.42 : lerpVal(p.rLegX, 0, ease);
      p.lKneeX = seated ? 1.42 : lerpVal(p.lKneeX, 0, ease);
      p.rKneeX = seated ? 1.42 : lerpVal(p.rKneeX, 0, ease);
      applyCurrentPoseToRig();
      return;
    }

    // 3. Standing shopper state machine
    if (s.briskEscapeTimer > 0) s.briskEscapeTimer = Math.max(0, s.briskEscapeTimer - delta);

    const pickShelfAction = (hasSpot: boolean): { nextState: ShopperState; duration: number } => {
      if (!hasSpot || !hasFreeHand) {
        return { nextState: 'browse', duration: hasSpot ? 2.6 + nextRand(s) * 1.4 : 1.5 + nextRand(s) * 2.0 };
      }
      s.shelfVisits += 1;
      const r = nextRand(s);
      if (s.shelfVisits % 3 === 0 || r < 0.25) return { nextState: 'steal', duration: 4.4 };
      if (r < 0.65) return { nextState: 'grab', duration: 4.2 };
      return { nextState: 'browse', duration: 2.5 + nextRand(s) * 1.4 };
    };

    const startNextWalk = () => {
      s.shopperState = 'walk';
      s.stateElapsed = 0;
      s.stuckTimer = 0;
      s.lastProgressX = s.x;
      s.lastProgressZ = s.z;
      if (shelfSpots.length > 0) {
        s.targetSpot = shelfSpots[Math.floor(nextRand(s) * shelfSpots.length) % shelfSpots.length];
        s.stateTimer = 5.5 + nextRand(s) * 3.5;
      } else {
        s.targetSpot = null;
        s.stateTimer = 2.6 + nextRand(s) * 3.2;
        const distHome = Math.hypot(s.x - baseX, s.z - baseZ);
        s.heading = distHome > 2.0
          ? Math.atan2(baseX - s.x, baseZ - s.z) + (nextRand(s) - 0.5) * 1.0
          : s.heading + (nextRand(s) - 0.5) * 2.2;
      }
    };

    if (s.shopperState === 'walk') {
      const activeSpeed = s.briskEscapeTimer > 0 ? s.speed * 1.32 : s.speed;
      if (s.targetSpot) {
        const toX = s.targetSpot.x - s.x;
        const toZ = s.targetSpot.z - s.z;
        if (Math.hypot(toX, toZ) < 0.28) {
          const picked = pickShelfAction(true);
          s.shopperState = picked.nextState;
          s.stateTimer = picked.duration;
          s.stateElapsed = 0;
        } else {
          s.heading = Math.atan2(toX, toZ);
        }
      } else {
        s.stateTimer -= delta;
        if (s.stateTimer <= 0) {
          const picked = pickShelfAction(false);
          s.shopperState = picked.nextState;
          s.stateTimer = picked.duration;
          s.stateElapsed = 0;
        }
      }

      let walkingNow = false;
      if (s.shopperState === 'walk') {
        const nx = s.x + Math.sin(s.heading) * activeSpeed * delta;
        const nz = s.z + Math.cos(s.heading) * activeSpeed * delta;
        if (Math.hypot(nx - baseX, nz - baseZ) <= 5.2 && isWalkablePoint(nx, nz, layout, 0.28)) {
          s.x = nx;
          s.z = nz;
          walkingNow = true;
          s.yaw += shortestAngleDiff(s.yaw, s.heading) * Math.min(1, delta * 8);
          s.stuckTimer += delta;
          if (s.stuckTimer >= 0.7) {
            const movedDist = Math.hypot(s.x - s.lastProgressX, s.z - s.lastProgressZ);
            s.lastProgressX = s.x;
            s.lastProgressZ = s.z;
            s.stuckTimer = 0;
            if (movedDist < 0.08) {
              s.targetSpot = null;
              s.heading += (nextRand(s) > 0.5 ? 1 : -1) * 1.6;
            }
          }
        } else {
          s.targetSpot = null;
          const r = nextRand(s);
          const toHome = Math.atan2(baseX - s.x, baseZ - s.z);
          s.heading = Math.hypot(s.x - baseX, s.z - baseZ) > 2.2
            ? toHome + (r - 0.5) * 1.1
            : s.heading + (r > 0.5 ? 1 : -1) * (1.2 + r * 1.1);
          if ((s.seed & 3) === 0) {
            const picked = pickShelfAction(false);
            s.shopperState = picked.nextState;
            s.stateTimer = picked.duration;
            s.stateElapsed = 0;
          }
        }
        if (s.targetSpot && s.stateElapsed >= s.stateTimer) {
          s.targetSpot = null;
          s.stateTimer = 2.0;
          s.stateElapsed = 0;
        }
      }

      root.position.set(s.x, 0, s.z);
      root.rotation.y = s.yaw;

      if (walkingNow) {
        s.phase += delta * activeSpeed * 7.2;
        const swing = Math.sin(s.phase) * 0.44;
        const breathBob = Math.abs(Math.sin(s.phase)) * 0.026;
        const concealing = s.briskEscapeTimer > 0;
        const concealRight = concealing && rightHandFree;
        const concealLeft = concealing && useLeftHand;

        p.bodyY = breathBob - (concealing ? 0.015 : 0);
        p.bodyX = lerpVal(p.bodyX, concealing ? 0.08 : 0, ease);
        p.headX = baseHeadX * 0.4 + Math.cos(s.phase * 2) * 0.02;
        p.headY = concealing ? Math.sin(s.idleTime * 2.4) * 0.36 : Math.sin(s.idleTime * 0.8 + (variation % 7)) * 0.14;

        if (concealLeft) {
          p.lArmX = lerpVal(p.lArmX, -0.35, ease);
          p.lArmY = lerpVal(p.lArmY, 0, ease);
          p.lArmZ = lerpVal(p.lArmZ, -0.18, ease);
          p.lForearmX = lerpVal(p.lForearmX, -0.95, ease);
        } else {
          p.lArmX = baseLeftArmX * 0.45 - swing * 0.52;
          p.lArmY = lerpVal(p.lArmY, 0, ease);
          p.lArmZ = lerpVal(p.lArmZ, 0.04, ease);
          p.lForearmX = lerpVal(p.lForearmX, baseLeftForearmX * 0.5, ease);
        }

        if (concealRight) {
          p.rArmX = lerpVal(p.rArmX, -0.35, ease);
          p.rArmY = lerpVal(p.rArmY, 0, ease);
          p.rArmZ = lerpVal(p.rArmZ, 0.18, ease);
          p.rForearmX = lerpVal(p.rForearmX, -0.95, ease);
        } else {
          p.rArmX = baseRightArmX * 0.45 + swing * 0.52;
          p.rArmY = lerpVal(p.rArmY, baseRightArmY, ease);
          p.rArmZ = lerpVal(p.rArmZ, -0.04, ease);
          p.rForearmX = lerpVal(p.rForearmX, baseRightForearmX * 0.5, ease);
        }

        p.lLegX = swing;
        p.rLegX = -swing;
        p.lKneeX = Math.max(0, Math.sin(s.phase + 0.55)) * 0.42;
        p.rKneeX = Math.max(0, Math.sin(s.phase + Math.PI + 0.55)) * 0.42;
        applyCurrentPoseToRig();
        return;
      }
    }

    // Shopper stationary shelf actions
    s.stateTimer -= delta;
    if (s.stateTimer <= 0) {
      if (s.shopperState === 'steal') s.briskEscapeTimer = 2.6;
      startNextWalk();
      return;
    }

    if (s.targetSpot) {
      s.yaw += shortestAngleDiff(s.yaw, s.targetSpot.faceYaw) * Math.min(1, delta * 7.5);
    }
    root.position.set(s.x, 0, s.z);
    root.rotation.y = s.yaw;

    const tAct = s.stateElapsed;
    // Anatomical sign helpers: left side = +1, right side = -1; outward Z = +sideSign, inward Z = -sideSign
    const activeSideSign = useLeftHand ? 1 : -1;
    const activeBaseArmX = useLeftHand ? baseLeftArmX : baseRightArmX;
    const activeBaseForearmX = useLeftHand ? baseLeftForearmX : baseRightForearmX;
    const offBaseArmX = useLeftHand ? baseRightArmX : baseLeftArmX;
    const offBaseArmY = useLeftHand ? baseRightArmY : 0;
    const offBaseForearmX = useLeftHand ? baseRightForearmX : baseLeftForearmX;

    const setActiveArm = (ax: number, ay: number, az: number, fx: number, rate = ease) => {
      if (useLeftHand) {
        p.lArmX = lerpVal(p.lArmX, ax, rate);
        p.lArmY = lerpVal(p.lArmY, ay, rate);
        p.lArmZ = lerpVal(p.lArmZ, az, rate);
        p.lForearmX = lerpVal(p.lForearmX, fx, rate);
      } else {
        p.rArmX = lerpVal(p.rArmX, ax, rate);
        p.rArmY = lerpVal(p.rArmY, ay, rate);
        p.rArmZ = lerpVal(p.rArmZ, az, rate);
        p.rForearmX = lerpVal(p.rForearmX, fx, rate);
      }
    };

    const setOffArm = (ax: number, ay: number, az: number, fx: number, rate = ease) => {
      if (useLeftHand) {
        p.rArmX = lerpVal(p.rArmX, ax, rate);
        p.rArmY = lerpVal(p.rArmY, ay, rate);
        p.rArmZ = lerpVal(p.rArmZ, az, rate);
        p.rForearmX = lerpVal(p.rForearmX, fx, rate);
      } else {
        p.lArmX = lerpVal(p.lArmX, ax, rate);
        p.lArmY = lerpVal(p.lArmY, ay, rate);
        p.lArmZ = lerpVal(p.lArmZ, az, rate);
        p.lForearmX = lerpVal(p.lForearmX, fx, rate);
      }
    };

    if (s.shopperState === 'browse') {
      p.lLegX = lerpVal(p.lLegX, 0, ease);
      p.rLegX = lerpVal(p.rLegX, 0, ease);
      p.lKneeX = lerpVal(p.lKneeX, 0, ease);
      p.rKneeX = lerpVal(p.rKneeX, 0, ease);
      const idlePhase = s.idleTime * 1.7 + (variation % 11) * 0.7;
      p.bodyY = lerpVal(p.bodyY, Math.sin(idlePhase) * 0.006, ease);
      p.bodyX = lerpVal(p.bodyX, 0.02, ease);
      p.headX = lerpVal(p.headX, -0.06 + Math.sin(tAct * 0.9) * 0.14, ease);
      p.headY = lerpVal(p.headY, Math.sin(tAct * 1.4) * 0.34, ease);
      p.lArmX = lerpVal(p.lArmX, useLeftHand ? -0.22 + Math.sin(tAct * 1.2) * 0.08 : baseLeftArmX, ease);
      p.lArmY = lerpVal(p.lArmY, 0, ease);
      p.lArmZ = lerpVal(p.lArmZ, 0.04, ease);
      p.lForearmX = lerpVal(p.lForearmX, useLeftHand ? -0.35 : baseLeftForearmX, ease);
      p.rArmX = lerpVal(p.rArmX, rightHandFree ? -0.22 + Math.sin(tAct * 1.2) * 0.08 : baseRightArmX + Math.cos(idlePhase * 0.75) * 0.035, ease);
      p.rArmY = lerpVal(p.rArmY, rightHandFree ? 0 : baseRightArmY, ease);
      p.rArmZ = lerpVal(p.rArmZ, -0.04, ease);
      p.rForearmX = lerpVal(p.rForearmX, rightHandFree ? -0.35 : baseRightForearmX, ease);
    } else if (s.shopperState === 'grab') {
      p.lLegX = lerpVal(p.lLegX, 0, ease);
      p.rLegX = lerpVal(p.rLegX, 0, ease);
      p.lKneeX = lerpVal(p.lKneeX, 0, ease);
      p.rKneeX = lerpVal(p.rKneeX, 0, ease);

      if (hasBasket) {
        if (tAct < 0.85) {
          p.bodyY = lerpVal(p.bodyY, 0, ease);
          p.bodyX = lerpVal(p.bodyX, 0.1, ease);
          p.headX = lerpVal(p.headX, 0.04, ease);
          p.headY = lerpVal(p.headY, 0, ease);
          p.rArmX = lerpVal(p.rArmX, -1.15, ease);
          p.rArmY = lerpVal(p.rArmY, 0, ease);
          p.rArmZ = lerpVal(p.rArmZ, -0.02, ease);
          p.rForearmX = lerpVal(p.rForearmX, -0.22, ease);
          p.lArmX = lerpVal(p.lArmX, baseLeftArmX, ease);
          p.lArmY = lerpVal(p.lArmY, 0, ease);
          p.lArmZ = lerpVal(p.lArmZ, 0.04, ease);
          p.lForearmX = lerpVal(p.lForearmX, baseLeftForearmX, ease);
          if (heldItem) { heldItem.visible = false; heldItem.scale.set(1, 1, 1); }
        } else if (tAct < 2.05) {
          p.bodyY = lerpVal(p.bodyY, 0, ease);
          p.bodyX = lerpVal(p.bodyX, 0.03, ease);
          p.headX = lerpVal(p.headX, 0.22, ease);
          p.headY = lerpVal(p.headY, -0.08, ease);
          p.rArmX = lerpVal(p.rArmX, -0.45, ease);
          p.rArmY = lerpVal(p.rArmY, 0.08, ease);
          p.rArmZ = lerpVal(p.rArmZ, 0.06, ease);
          p.rForearmX = lerpVal(p.rForearmX, -1.12, ease);
          p.lArmX = lerpVal(p.lArmX, baseLeftArmX, ease);
          p.lArmY = lerpVal(p.lArmY, 0, ease);
          p.lArmZ = lerpVal(p.lArmZ, 0.04, ease);
          p.lForearmX = lerpVal(p.lForearmX, baseLeftForearmX, ease);
          if (heldItem) { heldItem.visible = true; heldItem.scale.set(1, 1, 1); }
        } else if (tAct < 3.25) {
          // Put item across from Right arm (-X) into Left basket (+X)
          p.bodyY = lerpVal(p.bodyY, 0, ease);
          p.bodyX = lerpVal(p.bodyX, 0.06, ease);
          p.headX = lerpVal(p.headX, 0.24, ease);
          p.headY = lerpVal(p.headY, 0.24, ease);
          p.lArmX = lerpVal(p.lArmX, -0.42, ease);
          p.lArmY = lerpVal(p.lArmY, -0.14, ease);
          p.lArmZ = lerpVal(p.lArmZ, -0.12, ease);
          p.lForearmX = lerpVal(p.lForearmX, -0.58, ease);
          p.rArmX = lerpVal(p.rArmX, -0.52, ease);
          p.rArmY = lerpVal(p.rArmY, 0.45, ease);
          p.rArmZ = lerpVal(p.rArmZ, 0.24, ease);
          p.rForearmX = lerpVal(p.rForearmX, -0.68, ease);
          if (heldItem) {
            if (tAct < 2.55) {
              heldItem.visible = true;
              heldItem.scale.set(1, 1, 1);
            } else {
              const drop = Math.min(1, (tAct - 2.55) / 0.4);
              const sDrop = 1 - drop * 0.8;
              heldItem.visible = drop < 1;
              heldItem.scale.set(sDrop, sDrop, sDrop);
            }
          }
          if (basketAddedItem && tAct >= 2.85) basketAddedItem.visible = true;
        } else {
          p.bodyY = lerpVal(p.bodyY, 0, ease);
          p.bodyX = lerpVal(p.bodyX, 0, ease);
          p.headX = lerpVal(p.headX, baseHeadX, ease);
          p.headY = lerpVal(p.headY, baseHeadY, ease);
          p.rArmX = lerpVal(p.rArmX, baseRightArmX, ease);
          p.rArmY = lerpVal(p.rArmY, 0, ease);
          p.rArmZ = lerpVal(p.rArmZ, -0.04, ease);
          p.rForearmX = lerpVal(p.rForearmX, baseRightForearmX, ease);
          p.lArmX = lerpVal(p.lArmX, baseLeftArmX, ease);
          p.lArmY = lerpVal(p.lArmY, 0, ease);
          p.lArmZ = lerpVal(p.lArmZ, 0.04, ease);
          p.lForearmX = lerpVal(p.lForearmX, baseLeftForearmX, ease);
          if (heldItem) { heldItem.visible = false; heldItem.scale.set(1, 1, 1); }
        }
      } else if (tAct < 0.85) {
        p.bodyY = lerpVal(p.bodyY, 0, ease);
        p.bodyX = lerpVal(p.bodyX, 0.1, ease);
        p.headX = lerpVal(p.headX, 0.04, ease);
        p.headY = lerpVal(p.headY, 0, ease);
        setActiveArm(-1.15, 0, activeSideSign * 0.02, -0.22);
        setOffArm(offBaseArmX, offBaseArmY, -activeSideSign * 0.04, offBaseForearmX);
        if (heldItem) { heldItem.visible = false; heldItem.scale.set(1, 1, 1); }
      } else if (tAct < 2.25) {
        p.bodyY = lerpVal(p.bodyY, 0, ease);
        p.bodyX = lerpVal(p.bodyX, 0.03, ease);
        p.headX = lerpVal(p.headX, 0.22, ease);
        p.headY = lerpVal(p.headY, activeSideSign * 0.08, ease);
        setActiveArm(-0.44, -activeSideSign * 0.1, -activeSideSign * 0.08, -1.12);
        setOffArm(bothHandsFree ? -0.32 : offBaseArmX, bothHandsFree ? 0 : offBaseArmY, bothHandsFree ? activeSideSign * 0.06 : -activeSideSign * 0.04, bothHandsFree ? -0.74 : offBaseForearmX);
        if (heldItem) { heldItem.visible = true; heldItem.scale.set(1, 1, 1); }
      } else if (tAct < 3.25) {
        p.bodyY = lerpVal(p.bodyY, 0, ease);
        p.bodyX = lerpVal(p.bodyX, 0.09, ease);
        p.headX = lerpVal(p.headX, 0.06, ease);
        p.headY = lerpVal(p.headY, 0, ease);
        setActiveArm(-1.12, 0, activeSideSign * 0.02, -0.24);
        setOffArm(offBaseArmX, offBaseArmY, -activeSideSign * 0.04, offBaseForearmX);
        if (heldItem) { heldItem.visible = tAct < 3.05; heldItem.scale.set(1, 1, 1); }
      } else {
        p.bodyY = lerpVal(p.bodyY, 0, ease);
        p.bodyX = lerpVal(p.bodyX, 0, ease);
        p.headX = lerpVal(p.headX, baseHeadX, ease);
        p.headY = lerpVal(p.headY, 0, ease);
        setActiveArm(activeBaseArmX, 0, activeSideSign * 0.04, activeBaseForearmX);
        setOffArm(offBaseArmX, offBaseArmY, -activeSideSign * 0.04, offBaseForearmX);
        if (heldItem) { heldItem.visible = false; heldItem.scale.set(1, 1, 1); }
      }
    } else {
      // 'steal': knees crouch -> glance left/right -> snatch -> tuck smoothly into hip pocket / tote bag
      p.lLegX = lerpVal(p.lLegX, -0.2, ease);
      p.rLegX = lerpVal(p.rLegX, -0.2, ease);
      p.lKneeX = lerpVal(p.lKneeX, 0.38, ease);
      p.rKneeX = lerpVal(p.rKneeX, 0.38, ease);

      if (tAct < 1.05) {
        p.bodyY = lerpVal(p.bodyY, -0.025, ease);
        p.bodyX = lerpVal(p.bodyX, 0.12, ease);
        p.headX = lerpVal(p.headX, -0.04, ease);
        p.headY = lerpVal(p.headY, Math.sin(tAct * 5.2) * 0.68, delta * 12);
        setActiveArm(-0.25, 0, activeSideSign * 0.02, -0.35);
        setOffArm(bothHandsFree ? -0.22 : offBaseArmX, bothHandsFree ? 0 : offBaseArmY, -activeSideSign * 0.04, bothHandsFree ? -0.35 : offBaseForearmX);
        if (heldItem) { heldItem.visible = false; heldItem.scale.set(1, 1, 1); }
      } else if (tAct < 1.85) {
        p.bodyY = lerpVal(p.bodyY, -0.02, ease);
        p.bodyX = lerpVal(p.bodyX, 0.12, ease);
        p.headX = lerpVal(p.headX, 0.12, ease);
        p.headY = lerpVal(p.headY, activeSideSign * 0.1, ease);
        setActiveArm(-1.18, 0, activeSideSign * 0.02, -0.18, delta * 14);
        setOffArm(bothHandsFree ? -0.22 : offBaseArmX, bothHandsFree ? 0 : offBaseArmY, -activeSideSign * 0.04, bothHandsFree ? -0.35 : offBaseForearmX);
        if (heldItem) { heldItem.visible = tAct >= 1.45; heldItem.scale.set(1, 1, 1); }
      } else if (tAct < 2.55) {
        p.bodyY = lerpVal(p.bodyY, -0.035, ease);
        p.bodyX = lerpVal(p.bodyX, 0.15, ease);
        p.headX = lerpVal(p.headX, 0.18, ease);
        p.headY = lerpVal(p.headY, activeSideSign * 0.42, delta * 10);
        setActiveArm(0.22, 0, -activeSideSign * 0.14, -0.74, delta * 12);
        setOffArm(bothHandsFree ? 0.12 : offBaseArmX, bothHandsFree ? 0 : offBaseArmY, bothHandsFree ? activeSideSign * 0.14 : -activeSideSign * 0.04, bothHandsFree ? -0.68 : offBaseForearmX);
        if (heldItem) { heldItem.visible = true; heldItem.scale.set(1, 1, 1); }
      } else if (tAct < 3.45) {
        p.bodyY = lerpVal(p.bodyY, -0.035, ease);
        p.bodyX = lerpVal(p.bodyX, 0.15, ease);
        p.headX = lerpVal(p.headX, 0.08, ease);
        p.headY = lerpVal(p.headY, tAct > 2.95 ? -0.72 : 0.68, delta * 10);
        setActiveArm(0.08, 0, -activeSideSign * 0.18, -0.44, delta * 12);
        setOffArm(bothHandsFree ? 0.12 : offBaseArmX, bothHandsFree ? 0 : offBaseArmY, bothHandsFree ? activeSideSign * 0.14 : -activeSideSign * 0.04, bothHandsFree ? -0.68 : offBaseForearmX);
        if (heldItem) {
          const tuck = Math.min(1, Math.max(0, (tAct - 2.55) / 0.45));
          const sItem = 1 - tuck * 0.85;
          heldItem.visible = tuck < 1;
          heldItem.scale.set(sItem, sItem, sItem);
        }
      } else {
        p.bodyY = lerpVal(p.bodyY, -0.015, ease);
        p.bodyX = lerpVal(p.bodyX, 0.06, ease);
        p.headX = lerpVal(p.headX, baseHeadX, ease);
        p.headY = lerpVal(p.headY, (variation % 2 === 0 ? 1 : -1) * 0.55, ease);
        setActiveArm(activeBaseArmX, 0, activeSideSign * 0.04, activeBaseForearmX);
        setOffArm(offBaseArmX, offBaseArmY, -activeSideSign * 0.04, offBaseForearmX);
        if (heldItem) { heldItem.visible = false; heldItem.scale.set(1, 1, 1); }
      }
    }

    applyCurrentPoseToRig();
  });

  return (
    <group
      ref={rootRef}
      position={[baseX, 0, baseZ]}
      rotation={[0, baseYaw, 0]}
      onClick={(event) => {
        if (event.delta > 5) return;
        event.stopPropagation();
        onSelect({ kind: 'person', id: person.id });
      }}
    >
      {/* Ground subtle feathered contact shadow */}
      {!hideShadow && !seated && (
        <mesh
          geometry={UNIT_PLANE}
          material={getSharedBasicMaterial({
            map: shadowTex ?? undefined,
            color: shadowTex ? '#ffffff' : '#2f352e',
            transparent: true,
            opacity: shadowTex ? 0.92 : 0.16,
            depthWrite: false,
          })}
          position={[0, 0.004, 0]}
          rotation={[-Math.PI / 2, 0, 0]}
          scale={[0.58, 0.58, 1]}
          raycast={() => {}}
        />
      )}

      <group ref={modelWrapRef} position={[0, seatDrop, 0]} scale={[modelScale, modelScale, modelScale]}>
        <primitive object={clonedScene} />
      </group>

      {/* Left-hand carried props (pose 1 shopping basket, pose 3 paper bag) */}
      <group ref={leftHandPropRef}>
        {pose === 1 && !isCashier && !seated && (
          <ShoppingBasket3D basketAddedItemRef={basketAddedItemRef} variation={variation} />
        )}
        {pose === 3 && !isCashier && !seated && <ShoppingBag3D />}
      </group>

      {/* Right-hand carried props (pose 2 phone, pose 3 coffee cup, cashier scanner) */}
      <group ref={rightHandPropRef}>
        {pose === 2 && !isCashier && <Smartphone3D />}
        {pose === 3 && !isCashier && <CoffeeCup3D />}
        {isCashier && <CashierScanner3D />}
      </group>

      {/* Active shelf/stolen merchandise item held by active free hand */}
      {hasFreeHand && (
        <group ref={heldItemRef} visible={false}>
          <MerchandiseBox3D variation={variation} />
        </group>
      )}
      {selected && (
        <mesh position={[0, 0.018, 0]} rotation={[-Math.PI / 2, 0, 0]} raycast={() => {}}>
          <ringGeometry args={[0.26, 0.31, 28]} />
          <meshBasicMaterial color="#b68552" />
        </mesh>
      )}
    </group>
  );
});
