import { memo, type RefObject } from 'react';
import type { Group } from 'three';
import { getSharedStandardMaterial, UNIT_BOX, UNIT_CYL_8 } from './renderPool';

const MERCH_PALETTES = [
  { body: '#d99252', cap: '#b87339', stripe: '#3f5f53' },
  { body: '#6f997b', cap: '#4f785c', stripe: '#d69745' },
  { body: '#5e829c', cap: '#44657d', stripe: '#dfad64' },
  { body: '#c97b63', cap: '#a35a44', stripe: '#f0e6d2' },
] as const;

export const MerchandiseBox3D = memo(function MerchandiseBox3D({
  variation = 0,
}: {
  variation?: number;
}) {
  const pal = MERCH_PALETTES[Math.abs(variation) % MERCH_PALETTES.length];
  return (
    <group>
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: pal.body, roughness: 0.62 })} scale={[0.08, 0.108, 0.062]} castShadow />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: pal.cap, roughness: 0.56 })} position={[0, 0.044, 0]} scale={[0.083, 0.022, 0.065]} />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#f4efe2', roughness: 0.72 })} position={[0, -0.005, 0.032]} scale={[0.056, 0.058, 0.002]} />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#f4efe2', roughness: 0.72 })} position={[0, -0.005, -0.032]} scale={[0.056, 0.058, 0.002]} />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: pal.stripe, roughness: 0.55 })} position={[0, 0.015, 0.0332]} scale={[0.05, 0.011, 0.002]} />
    </group>
  );
});

export const ShoppingBasket3D = memo(function ShoppingBasket3D({
  basketAddedItemRef,
  variation = 0,
}: {
  basketAddedItemRef?: RefObject<Group>;
  variation?: number;
}) {
  const bodyMat = getSharedStandardMaterial({ color: '#6e867c', roughness: 0.74 });
  const ribMat = getSharedStandardMaterial({ color: '#596e65', roughness: 0.72 });
  const rimMat = getSharedStandardMaterial({ color: '#4e635b', roughness: 0.62 });
  const handleMat = getSharedStandardMaterial({ color: '#3c4b45', roughness: 0.58 });
  const gripMat = getSharedStandardMaterial({ color: '#2f3b37', roughness: 0.65 });

  return (
    <group position={[-0.028, -0.155, 0]}>
      {/* Base floor + recessed dark inner liner */}
      <mesh geometry={UNIT_BOX} material={rimMat} position={[0, -0.08, 0]} scale={[0.175, 0.014, 0.25]} castShadow />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#35423d', roughness: 0.86 })} position={[0, -0.071, 0]} scale={[0.162, 0.008, 0.236]} />

      {/* 4 slightly flared walls forming a hollow shopping basket */}
      <mesh geometry={UNIT_BOX} material={bodyMat} position={[-0.094, 0, 0]} rotation={[0, 0, 0.09]} scale={[0.012, 0.166, 0.264]} castShadow />
      <mesh geometry={UNIT_BOX} material={bodyMat} position={[0.094, 0, 0]} rotation={[0, 0, -0.09]} scale={[0.012, 0.166, 0.264]} castShadow />
      <mesh geometry={UNIT_BOX} material={bodyMat} position={[0, 0, -0.135]} rotation={[-0.09, 0, 0]} scale={[0.196, 0.166, 0.012]} castShadow />
      <mesh geometry={UNIT_BOX} material={bodyMat} position={[0, 0, 0.135]} rotation={[0.09, 0, 0]} scale={[0.196, 0.166, 0.012]} castShadow />

      {/* Side molded ventilation ribs */}
      {[-1, 1].map((side) => (
        <group key={`rib-${side}`} position={[side * 0.102, 0.004, 0]} rotation={[0, 0, -side * 0.09]}>
          <mesh geometry={UNIT_BOX} material={ribMat} position={[0, 0.025, 0]} scale={[0.005, 0.015, 0.22]} />
          <mesh geometry={UNIT_BOX} material={ribMat} position={[0, -0.025, 0]} scale={[0.005, 0.015, 0.205]} />
        </group>
      ))}

      {/* Hollow top rim (4 edge bars) */}
      <mesh geometry={UNIT_BOX} material={rimMat} position={[-0.102, 0.082, 0]} scale={[0.018, 0.018, 0.296]} />
      <mesh geometry={UNIT_BOX} material={rimMat} position={[0.102, 0.082, 0]} scale={[0.018, 0.018, 0.296]} />
      <mesh geometry={UNIT_BOX} material={rimMat} position={[0, 0.082, -0.141]} scale={[0.218, 0.018, 0.018]} />
      <mesh geometry={UNIT_BOX} material={rimMat} position={[0, 0.082, 0.141]} scale={[0.218, 0.018, 0.018]} />

      {/* Centered U-handle posts & thicker grip bar dead-center at palm crease (0, +0.155, 0) */}
      <mesh geometry={UNIT_BOX} material={handleMat} position={[0, 0.12, -0.072]} scale={[0.014, 0.072, 0.014]} />
      <mesh geometry={UNIT_BOX} material={handleMat} position={[0, 0.12, 0.072]} scale={[0.014, 0.072, 0.014]} />
      <mesh geometry={UNIT_CYL_8} material={gripMat} position={[0, 0.155, 0]} rotation={[Math.PI / 2, 0, 0]} scale={[0.016, 0.165, 0.016]} />

      {/* Groceries nested neatly inside the basket */}
      <group position={[-0.038, -0.02, -0.042]}>
        <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#d98a4e', roughness: 0.7 })} scale={[0.064, 0.088, 0.082]} castShadow />
        <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#f3ece0', roughness: 0.75 })} position={[0, 0.01, 0.042]} scale={[0.044, 0.036, 0.002]} />
      </group>
      <group position={[0.038, -0.014, 0.048]}>
        <mesh material={getSharedStandardMaterial({ color: '#7aa892', roughness: 0.35 })} castShadow>
          <cylinderGeometry args={[0.024, 0.025, 0.104, 10]} />
        </mesh>
        <mesh material={getSharedStandardMaterial({ color: '#f2eee6', roughness: 0.45 })} position={[0, 0.06, 0]}>
          <cylinderGeometry args={[0.012, 0.016, 0.02, 8]} />
        </mesh>
      </group>
      <mesh position={[-0.01, 0.012, 0.068]} rotation={[0.35, 0.2, 0]} material={getSharedStandardMaterial({ color: '#d8a256', roughness: 0.62 })} castShadow>
        <cylinderGeometry args={[0.02, 0.018, 0.145, 8]} />
      </mesh>
      {basketAddedItemRef && (
        <group ref={basketAddedItemRef} visible={false} position={[0.036, -0.014, -0.045]} rotation={[0.1, 0.25, 0]}>
          <MerchandiseBox3D variation={variation} />
        </group>
      )}
    </group>
  );
});

export const Smartphone3D = memo(function Smartphone3D() {
  return (
    <group position={[0.005, 0.042, 0.015]} rotation={[-0.78, 0.1, 0]}>
      {/* Titanium rim & matte rear casing resting cleanly on supinated right palm */}
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#3a4146', roughness: 0.32, metalness: 0.55 })} scale={[0.072, 0.132, 0.012]} castShadow />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#262d31', roughness: 0.45 })} position={[0, 0, 0.0035]} scale={[0.066, 0.122, 0.006]} />
      {/* Rear camera island (+Z outward) */}
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#1b2124', roughness: 0.35 })} position={[0.015, 0.039, 0.0078]} scale={[0.024, 0.03, 0.004]} />
      <mesh geometry={UNIT_CYL_8} material={getSharedStandardMaterial({ color: '#111517', roughness: 0.2, metalness: 0.6 })} position={[0.011, 0.045, 0.0102]} rotation={[Math.PI / 2, 0, 0]} scale={[0.005, 0.003, 0.005]} />
      <mesh geometry={UNIT_CYL_8} material={getSharedStandardMaterial({ color: '#111517', roughness: 0.2, metalness: 0.6 })} position={[0.019, 0.033, 0.0102]} rotation={[Math.PI / 2, 0, 0]} scale={[0.005, 0.003, 0.005]} />
      {/* Front glowing display (-Z facing shopper) */}
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#cfe8f5', emissive: '#a8d8f0', emissiveIntensity: 0.45, roughness: 0.15 })} position={[0, 0, -0.0068]} scale={[0.06, 0.114, 0.0025]} />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#ffffff', emissive: '#e5f5fd', emissiveIntensity: 0.3, roughness: 0.2 })} position={[0, 0.024, -0.0085]} scale={[0.046, 0.03, 0.0015]} />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#9ec9e3', emissive: '#7cb5d8', emissiveIntensity: 0.25, roughness: 0.25 })} position={[0, -0.016, -0.0085]} scale={[0.046, 0.032, 0.0015]} />
    </group>
  );
});

export const CoffeeCup3D = memo(function CoffeeCup3D() {
  const sleeveRimMat = getSharedStandardMaterial({ color: '#a1774a', roughness: 0.8 });
  const lidMat = getSharedStandardMaterial({ color: '#2a302d', roughness: 0.42 });
  return (
    <group position={[0.048, 0.01, 0.015]}>
      <mesh material={getSharedStandardMaterial({ color: '#efeae0', roughness: 0.55 })} castShadow>
        <cylinderGeometry args={[0.048, 0.036, 0.152, 12]} />
      </mesh>
      <mesh material={getSharedStandardMaterial({ color: '#b88d5e', roughness: 0.78 })} position={[0, -0.002, 0]}>
        <cylinderGeometry args={[0.046, 0.041, 0.064, 12]} />
      </mesh>
      <mesh material={sleeveRimMat} position={[0, 0.03, 0]}>
        <cylinderGeometry args={[0.047, 0.0465, 0.005, 12]} />
      </mesh>
      <mesh material={sleeveRimMat} position={[0, -0.034, 0]}>
        <cylinderGeometry args={[0.042, 0.0415, 0.005, 12]} />
      </mesh>
      {/* Domed coffee lid with lip rim and sipping spout */}
      <mesh material={lidMat} position={[0, 0.08, 0]}>
        <cylinderGeometry args={[0.052, 0.052, 0.015, 12]} />
      </mesh>
      <mesh material={lidMat} position={[0, 0.094, 0]}>
        <cylinderGeometry args={[0.04, 0.048, 0.015, 12]} />
      </mesh>
      <mesh geometry={UNIT_BOX} material={lidMat} position={[0, 0.104, -0.028]} scale={[0.016, 0.007, 0.012]} />
    </group>
  );
});

export const ShoppingBag3D = memo(function ShoppingBag3D() {
  const kraftMat = getSharedStandardMaterial({ color: '#cfb284', roughness: 0.82 });
  const cuffMat = getSharedStandardMaterial({ color: '#be9e6e', roughness: 0.84 });
  const cordMat = getSharedStandardMaterial({ color: '#8b6d46', roughness: 0.72 });
  return (
    <group position={[-0.028, -0.152, 0]}>
      <mesh geometry={UNIT_BOX} material={kraftMat} scale={[0.115, 0.22, 0.195]} castShadow />
      <mesh geometry={UNIT_BOX} material={cuffMat} position={[0, 0.098, 0]} scale={[0.12, 0.028, 0.2]} />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#6a5234', roughness: 0.9 })} position={[0, 0.112, 0]} scale={[0.1, 0.004, 0.18]} />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#efe8d8', roughness: 0.78 })} position={[0.0585, 0.01, 0]} scale={[0.002, 0.072, 0.096]} />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#efe8d8', roughness: 0.78 })} position={[-0.0585, 0.01, 0]} scale={[0.002, 0.072, 0.096]} />
      {/* Centered twisted cord loop handles sitting cleanly inside left palm (0, +0.152, 0) */}
      <mesh geometry={UNIT_BOX} material={cordMat} position={[0, 0.132, -0.048]} scale={[0.011, 0.044, 0.011]} />
      <mesh geometry={UNIT_BOX} material={cordMat} position={[0, 0.132, 0.048]} scale={[0.011, 0.044, 0.011]} />
      <mesh geometry={UNIT_CYL_8} material={cordMat} position={[0, 0.152, 0]} rotation={[Math.PI / 2, 0, 0]} scale={[0.011, 0.11, 0.011]} />
    </group>
  );
});

export const CashierScanner3D = memo(function CashierScanner3D() {
  const gripMat = getSharedStandardMaterial({ color: '#2c3a37', roughness: 0.42 });
  const headMat = getSharedStandardMaterial({ color: '#374844', roughness: 0.35 });
  return (
    <group position={[0, -0.01, 0.035]} rotation={[0.28, 0, 0]}>
      <mesh geometry={UNIT_BOX} material={gripMat} position={[0, -0.028, -0.008]} rotation={[-0.22, 0, 0]} scale={[0.032, 0.092, 0.035]} castShadow />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#1e2725', roughness: 0.5 })} position={[0, -0.01, 0.012]} scale={[0.016, 0.024, 0.01]} />
      <mesh geometry={UNIT_BOX} material={headMat} position={[0, 0.02, 0.016]} scale={[0.044, 0.044, 0.092]} castShadow />
      <mesh geometry={UNIT_BOX} material={getSharedStandardMaterial({ color: '#e05a47', emissive: '#e05a47', emissiveIntensity: 0.65, roughness: 0.2 })} position={[0, 0.02, 0.063]} scale={[0.032, 0.022, 0.004]} />
    </group>
  );
});
