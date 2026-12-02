import { memo, useEffect, useMemo, useState } from 'react';
import * as THREE from 'three';
import type { Material, Mesh, MeshStandardMaterial, Object3D } from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';

export interface LoadedStaticGlb {
  scene: Object3D;
  size: THREE.Vector3;
  center: THREE.Vector3;
  minY: number;
}

const staticGlbCache = new Map<string, Promise<LoadedStaticGlb | null>>();

function canLoadStaticGlb(): boolean {
  if (typeof window === 'undefined' || typeof fetch === 'undefined') return false;
  if (typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent)) return false;
  return true;
}

function loadStaticGlbCached(url: string): Promise<LoadedStaticGlb | null> {
  if (!canLoadStaticGlb()) return Promise.resolve(null);
  let cached = staticGlbCache.get(url);
  if (!cached) {
    const loader = new GLTFLoader();
    cached = new Promise<LoadedStaticGlb | null>((resolve) => {
      loader.load(
        url,
        (gltf) => {
          gltf.scene.updateMatrixWorld(true);
          const box = new THREE.Box3().setFromObject(gltf.scene);
          const size = box.getSize(new THREE.Vector3());
          const center = box.getCenter(new THREE.Vector3());
          resolve({
            scene: gltf.scene,
            size,
            center,
            minY: box.min.y,
          });
        },
        undefined,
        () => resolve(null)
      );
    });
    staticGlbCache.set(url, cached);
  }
  return cached;
}

export function useStaticGlb(url: string | null): LoadedStaticGlb | null {
  const [loaded, setLoaded] = useState<LoadedStaticGlb | null>(null);

  useEffect(() => {
    if (!url) {
      setLoaded(null);
      return;
    }
    let active = true;
    loadStaticGlbCached(url).then((res) => {
      if (active) setLoaded(res);
    });
    return () => {
      active = false;
    };
  }, [url]);

  return loaded;
}

export const StaticGlbModel3D = memo(function StaticGlbModel3D({
  glb,
  targetSize,
  yawOffset = 0,
  materialColors,
  selected = false,
}: {
  glb: LoadedStaticGlb;
  targetSize: [number, number, number];
  yawOffset?: number;
  materialColors?: Record<string, string>;
  selected?: boolean;
}) {
  const cloned = useMemo(() => glb.scene.clone(true), [glb.scene]);

  useEffect(() => {
    const created: Material[] = [];
    cloned.traverse((obj) => {
      const mesh = obj as Mesh;
      if (!mesh.isMesh) return;
      mesh.castShadow = true;
      mesh.receiveShadow = true;

      const srcMats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      const nextMats = srcMats.map((m) => {
        const mat = m.clone() as MeshStandardMaterial;
        created.push(mat);
        if (mat.roughness !== undefined) {
          mat.roughness = 0.78;
          mat.metalness = 0.04;
        }
        const key = (mat.name || '').toLowerCase();
        const override = materialColors?.[key];
        if (override && mat.color) {
          mat.color.set(override);
        }
        if (selected && mat.emissive) {
          mat.emissive.set('#4a3016');
          mat.emissiveIntensity = 0.18;
        } else if (mat.emissive) {
          mat.emissive.set('#000000');
          mat.emissiveIntensity = 0;
        }
        return mat;
      });
      mesh.material = Array.isArray(mesh.material) ? nextMats : nextMats[0];
    });
    return () => {
      for (const m of created) m.dispose();
    };
  }, [cloned, materialColors, selected]);

  const swapXZ = Math.round(Math.abs(yawOffset / (Math.PI / 2))) % 2 === 1;
  const reqW = swapXZ ? targetSize[2] : targetSize[0];
  const reqD = swapXZ ? targetSize[0] : targetSize[2];
  const sx = glb.size.x > 0.001 ? reqW / glb.size.x : 1;
  const sy = glb.size.y > 0.001 ? targetSize[1] / glb.size.y : 1;
  const sz = glb.size.z > 0.001 ? reqD / glb.size.z : 1;

  return (
    <group rotation={[0, yawOffset, 0]}>
      <group scale={[sx, sy, sz]}>
        <primitive
          object={cloned}
          position={[-glb.center.x, -glb.minY, -glb.center.z]}
        />
      </group>
    </group>
  );
});
