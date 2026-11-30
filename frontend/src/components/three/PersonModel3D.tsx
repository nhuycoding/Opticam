import { memo } from 'react';
import type { Texture } from 'three';
import type { Obstacle, Person } from '../../types';
import type { Selection } from '../canvas/shared';
import { distToObs } from '../../core/geometry';

const SHIRT_COLORS = ['#567a6b', '#6d7792', '#a87f58', '#587e8d', '#8c6662', '#7d738d'];
const PANT_COLORS = ['#3b4541', '#48525e', '#5b5349', '#31373d'];
const SKIN_TONES = ['#d8b899', '#cfa884', '#e0c0a3', '#c69b75'];
const HAIR_COLORS = ['#38322b', '#4d4035', '#272522', '#5b4a3b'];
const SHOE_COLORS = ['#39423e', '#4f4842', '#2c3338', '#68594c'];

export const PersonModel3D = memo(function PersonModel3D({ person, obstacles, shadowTex = null, hideShadow = false, selected, onSelect }: {
  person: Person; obstacles?: Obstacle[]; shadowTex?: Texture | null; hideShadow?: boolean; selected: boolean; onSelect: (selection: Selection) => void;
}) {
  const variation = Array.from(person.id).reduce((sum, letter, idx) => sum + letter.charCodeAt(0) * (idx + 1), 0);
  const isStaff = (obstacles ?? []).some(o => o.type === 'pos' && distToObs(person.x, person.y, o) <= 1.15);
  const shirt = selected ? '#b68552' : isStaff ? '#4b6c61' : SHIRT_COLORS[variation % SHIRT_COLORS.length];
  const pants = isStaff ? '#37413d' : PANT_COLORS[variation % PANT_COLORS.length];
  const skin = SKIN_TONES[variation % SKIN_TONES.length];
  const hair = HAIR_COLORS[(variation >> 1) % HAIR_COLORS.length];
  const shoe = SHOE_COLORS[variation % SHOE_COLORS.length];
  const pose = isStaff ? 0 : variation % 4;
  const yaw = ((variation % 7) - 3) * 0.24;

  const hasBackpack = !isStaff && variation % 4 === 0;
  const hasToteBag = !isStaff && !hasBackpack && variation % 4 === 2;
  const hasGlasses = variation % 5 === 3;
  const hasCasualCap = !isStaff && variation % 6 === 1;
  const hasHoodie = !isStaff && variation % 3 === 1;

  return <group position={[person.x, 0, person.y]} onClick={event => {
    if (event.delta > 5) return;
    event.stopPropagation(); onSelect({ kind: 'person', id: person.id });
  }}>
    <group rotation={[0, yaw, 0]}>
      {/* Ground subtle feathered contact shadow */}
      {!hideShadow && <mesh position={[0, 0.004, 0]} rotation={[-Math.PI / 2, 0, 0]} raycast={() => {}}>
        <planeGeometry args={[0.58, 0.58]} />
        <meshBasicMaterial map={shadowTex ?? undefined} color={shadowTex ? '#ffffff' : '#2f352e'} transparent opacity={shadowTex ? 0.92 : 0.16} depthWrite={false} />
      </mesh>}

      {/* Head & realistic facial features (~1.58 m eye line) */}
      <group position={[0, 1.565, 0]} rotation={[pose === 0 ? -0.04 : pose === 2 ? 0.14 : 0.02, pose === 0 ? 0.15 : -0.08, 0]}>
        <mesh scale={[0.92, 1.12, 0.96]} castShadow>
          <sphereGeometry args={[0.104, 16, 12]} />
          <meshStandardMaterial color={skin} roughness={0.85} />
        </mesh>
        {/* Hair crown + varied haircuts (tucked cleanly inside cap when wearing one) */}
        <mesh
          position={[0, (isStaff || hasCasualCap) ? 0.036 : 0.044, (isStaff || hasCasualCap) ? -0.005 : -0.014]}
          scale={(isStaff || hasCasualCap) ? [0.92, 0.64, 0.93] : [0.99, 0.72, 1.03]}
          castShadow
        >
          <sphereGeometry args={[0.107, 16, 10]} />
          <meshStandardMaterial color={hair} roughness={0.9} />
        </mesh>
        {!isStaff && !hasCasualCap && variation % 2 === 1 && (
          <mesh position={[0, 0.012, -0.114]} scale={[0.92, 0.92, 0.85]} castShadow>
            <sphereGeometry args={[0.046, 10, 8]} />
            <meshStandardMaterial color={hair} roughness={0.9} />
          </mesh>
        )}
        {(isStaff || hasCasualCap) && (
          <group position={[0, 0.045, -0.004]}>
            <mesh scale={[1.05, 0.76, 1.1]} castShadow>
              <sphereGeometry args={[0.109, 16, 10, 0, Math.PI * 2, 0, Math.PI * 0.58]} />
              <meshStandardMaterial color={isStaff ? '#2e4840' : '#4a5568'} roughness={0.76} />
            </mesh>
            <mesh position={[0, 0.002, 0.122]} rotation={[0.14, 0, 0]} scale={[1.15, 0.25, 0.85]} castShadow>
              <cylinderGeometry args={[0.088, 0.092, 0.02, 14]} />
              <meshStandardMaterial color={isStaff ? '#263d36' : '#3a4454'} roughness={0.72} />
            </mesh>
          </group>
        )}
        {/* Ears, nose bridge, eyebrows, eyes & subtle mouth */}
        {[-1, 1].map((side) => (
          <mesh key={`ear-${side}`} position={[side * 0.094, -0.005, -0.005]} scale={[0.45, 0.8, 0.65]}>
            <sphereGeometry args={[0.021, 8, 6]} />
            <meshStandardMaterial color={skin} roughness={0.88} />
          </mesh>
        ))}
        <mesh position={[0, -0.008, 0.098]} scale={[0.62, 1.08, 0.75]}>
          <sphereGeometry args={[0.015, 8, 6]} />
          <meshStandardMaterial color={skin} roughness={0.85} />
        </mesh>
        {[-1, 1].map((side) => (
          <group key={`face-${side}`}>
            <mesh position={[side * 0.032, 0.012, 0.092]}>
              <sphereGeometry args={[0.0065, 8, 6]} />
              <meshStandardMaterial color="#2f332e" roughness={0.45} />
            </mesh>
            <mesh position={[side * 0.032, 0.026, 0.093]}>
              <boxGeometry args={[0.022, 0.005, 0.006]} />
              <meshStandardMaterial color={hair} roughness={0.85} />
            </mesh>
          </group>
        ))}
        {hasGlasses && (
          <group position={[0, 0.012, 0.099]}>
            {[-1, 1].map((side) => (
              <mesh key={`gl-${side}`} position={[side * 0.032, 0, 0]}>
                <boxGeometry args={[0.038, 0.024, 0.006]} />
                <meshStandardMaterial color="#252c2b" roughness={0.25} metalness={0.6} />
              </mesh>
            ))}
            <mesh>
              <boxGeometry args={[0.024, 0.005, 0.006]} />
              <meshStandardMaterial color="#252c2b" roughness={0.25} metalness={0.6} />
            </mesh>
          </group>
        )}
      </group>

      {/* Neck & Collar / Hoodie Hood */}
      <mesh position={[0, 1.42, 0]} castShadow>
        <cylinderGeometry args={[0.045, 0.056, 0.09, 12]} />
        <meshStandardMaterial color={skin} roughness={0.88} />
      </mesh>
      <mesh position={[0, 1.375, 0]} castShadow>
        <cylinderGeometry args={[0.072, 0.088, 0.032, 12]} />
        <meshStandardMaterial color={shirt} roughness={0.9} />
      </mesh>
      {hasHoodie && (
        <mesh position={[0, 1.385, -0.078]} rotation={[0.35, 0, 0]} scale={[1.1, 0.65, 0.85]} castShadow>
          <sphereGeometry args={[0.092, 12, 8]} />
          <meshStandardMaterial color={shirt} roughness={0.92} />
        </mesh>
      )}

      {/* Contoured Torso, Shoulders & Staff Apron / Backpack / Tote */}
      <mesh position={[0, 1.155, 0]} scale={[1.04, 1, 0.64]} castShadow>
        <cylinderGeometry args={[0.175, 0.142, 0.45, 14]} />
        <meshStandardMaterial color={shirt} roughness={0.88} />
      </mesh>
      {[-1, 1].map((side) => (
        <mesh key={`sh-${side}`} position={[side * 0.175, 1.335, 0]} scale={[0.9, 0.85, 0.78]} castShadow>
          <sphereGeometry args={[0.062, 10, 8]} />
          <meshStandardMaterial color={shirt} roughness={0.88} />
        </mesh>
      ))}
      {isStaff && (
        <group>
          {/* Store apron bib, waist pocket, pen & brass name badge */}
          <mesh position={[0, 1.13, 0.044]} scale={[0.92, 1, 0.56]} castShadow>
            <cylinderGeometry args={[0.132, 0.146, 0.43, 14, 1, false, -Math.PI * 0.46, Math.PI * 0.92]} />
            <meshStandardMaterial color="#2b453d" roughness={0.86} />
          </mesh>
          <mesh position={[0, 0.97, 0.114]} castShadow>
            <boxGeometry args={[0.16, 0.11, 0.014]} />
            <meshStandardMaterial color="#223831" roughness={0.85} />
          </mesh>
          <mesh position={[0.068, 1.24, 0.105]} castShadow>
            <boxGeometry args={[0.056, 0.032, 0.008]} />
            <meshStandardMaterial color="#efe8d5" roughness={0.5} />
          </mesh>
        </group>
      )}
      {hasBackpack && (
        <group position={[0, 1.16, -0.155]}>
          <mesh castShadow>
            <boxGeometry args={[0.24, 0.31, 0.115]} />
            <meshStandardMaterial color="#43525b" roughness={0.82} />
          </mesh>
          <mesh position={[0, -0.05, -0.062]} castShadow>
            <boxGeometry args={[0.19, 0.13, 0.032]} />
            <meshStandardMaterial color="#344047" roughness={0.78} />
          </mesh>
        </group>
      )}
      {hasToteBag && (
        <group position={[0.21, 0.95, 0.02]}>
          <mesh castShadow>
            <boxGeometry args={[0.085, 0.24, 0.22]} />
            <meshStandardMaterial color="#dfd3b6" roughness={0.85} />
          </mesh>
          <mesh position={[0, 0.19, 0]}>
            <boxGeometry args={[0.018, 0.16, 0.11]} />
            <meshStandardMaterial color="#9c7e54" roughness={0.75} />
          </mesh>
        </group>
      )}

      {/* Pelvis & Leather Belt */}
      <mesh position={[0, 0.92, 0]} scale={[1.02, 1, 0.66]} castShadow>
        <cylinderGeometry args={[0.145, 0.145, 0.035, 14]} />
        <meshStandardMaterial color="#363c38" roughness={0.72} />
      </mesh>
      <mesh position={[0, 0.92, 0.098]}>
        <boxGeometry args={[0.038, 0.026, 0.01]} />
        <meshStandardMaterial color="#b99c6b" roughness={0.32} metalness={0.72} />
      </mesh>
      <mesh position={[0, 0.855, 0]} scale={[1, 1, 0.68]} castShadow>
        <cylinderGeometry args={[0.144, 0.132, 0.11, 14]} />
        <meshStandardMaterial color={pants} roughness={0.92} />
      </mesh>

      {/* Left Arm (basket carrier in pose 1, paper bag in pose 3) */}
      <group position={[-0.195, 1.33, 0]} rotation={[pose === 1 ? -0.18 : pose === 3 ? -0.12 : 0.06, 0, -0.1]}>
        <mesh position={[0, -0.105, 0]} castShadow>
          <capsuleGeometry args={[0.052, 0.14, 4, 10]} />
          <meshStandardMaterial color={shirt} roughness={0.88} />
        </mesh>
        <group position={[0, -0.21, 0]} rotation={[pose === 1 ? -0.35 : pose === 3 ? -0.25 : -0.15, 0, 0.04]}>
          <mesh position={[0, -0.095, 0]} castShadow>
            <capsuleGeometry args={[0.038, 0.15, 4, 10]} />
            <meshStandardMaterial color={skin} roughness={0.86} />
          </mesh>
          <mesh position={[0, -0.205, 0.01]} scale={[0.75, 1.15, 0.58]} castShadow>
            <sphereGeometry args={[0.038, 10, 8]} />
            <meshStandardMaterial color={skin} roughness={0.86} />
          </mesh>
          {pose === 1 && !isStaff && (
            <group position={[-0.03, -0.33, 0.04]}>
              <mesh castShadow>
                <boxGeometry args={[0.19, 0.17, 0.27]} />
                <meshStandardMaterial color="#6e867c" roughness={0.74} />
              </mesh>
              <mesh position={[0, 0.09, 0]}>
                <boxGeometry args={[0.205, 0.02, 0.285]} />
                <meshStandardMaterial color="#4e635b" roughness={0.62} />
              </mesh>
              <mesh position={[0, 0.125, 0]}>
                <boxGeometry args={[0.018, 0.075, 0.14]} />
                <meshStandardMaterial color="#3c4b45" roughness={0.58} />
              </mesh>
              <mesh position={[-0.04, 0.095, -0.04]} castShadow>
                <boxGeometry args={[0.06, 0.065, 0.08]} />
                <meshStandardMaterial color="#d98a4e" roughness={0.7} />
              </mesh>
              <mesh position={[0.04, 0.1, 0.04]} castShadow>
                <cylinderGeometry args={[0.022, 0.022, 0.095, 10]} />
                <meshStandardMaterial color="#7aa892" roughness={0.35} />
              </mesh>
              <mesh position={[-0.01, 0.11, 0.07]} rotation={[0.35, 0.2, 0]} castShadow>
                <cylinderGeometry args={[0.018, 0.018, 0.14, 10]} />
                <meshStandardMaterial color="#d8a256" roughness={0.6} />
              </mesh>
            </group>
          )}
          {pose === 3 && !isStaff && (
            <group position={[-0.02, -0.34, 0.02]}>
              <mesh castShadow>
                <boxGeometry args={[0.11, 0.23, 0.19]} />
                <meshStandardMaterial color="#cfb284" roughness={0.82} />
              </mesh>
              <mesh position={[0, 0.13, 0]}>
                <boxGeometry args={[0.014, 0.055, 0.09]} />
                <meshStandardMaterial color="#9e7f52" roughness={0.7} />
              </mesh>
            </group>
          )}
        </group>
      </group>

      {/* Right Arm (reaching item in pose 0, lit phone in pose 2, takeaway coffee cup in pose 3, barcode scanner for staff) */}
      <group position={[0.195, 1.33, 0]} rotation={[pose === 0 ? -0.52 : pose === 2 ? -0.28 : pose === 3 ? -0.36 : 0.06, 0, 0.1]}>
        <mesh position={[0, -0.105, 0]} castShadow>
          <capsuleGeometry args={[0.052, 0.14, 4, 10]} />
          <meshStandardMaterial color={shirt} roughness={0.88} />
        </mesh>
        <group position={[0, -0.21, 0]} rotation={[pose === 0 ? -0.55 : pose === 2 ? -0.78 : pose === 3 ? -0.68 : -0.12, 0, -0.05]}>
          <mesh position={[0, -0.095, 0]} castShadow>
            <capsuleGeometry args={[0.038, 0.15, 4, 10]} />
            <meshStandardMaterial color={skin} roughness={0.86} />
          </mesh>
          <mesh position={[0, -0.205, 0.01]} scale={[0.75, 1.15, 0.58]} castShadow>
            <sphereGeometry args={[0.038, 10, 8]} />
            <meshStandardMaterial color={skin} roughness={0.86} />
          </mesh>
          {pose === 2 && !isStaff && (
            <group position={[-0.01, -0.215, 0.03]} rotation={[0.4, 0, 0]}>
              <mesh>
                <boxGeometry args={[0.05, 0.092, 0.008]} />
                <meshStandardMaterial color="#232a2c" roughness={0.35} />
              </mesh>
              <mesh position={[0, 0, 0.005]}>
                <boxGeometry args={[0.042, 0.08, 0.002]} />
                <meshStandardMaterial color="#cfe8f5" emissive="#a8d8f0" emissiveIntensity={0.45} roughness={0.15} />
              </mesh>
            </group>
          )}
          {pose === 3 && !isStaff && (
            <group position={[0, -0.195, 0.04]} rotation={[0.7, 0, 0]}>
              <mesh castShadow>
                <cylinderGeometry args={[0.034, 0.025, 0.115, 12]} />
                <meshStandardMaterial color="#efeae0" roughness={0.55} />
              </mesh>
              <mesh>
                <cylinderGeometry args={[0.033, 0.03, 0.045, 12]} />
                <meshStandardMaterial color="#b38c60" roughness={0.78} />
              </mesh>
              <mesh position={[0, 0.062, 0]}>
                <cylinderGeometry args={[0.036, 0.036, 0.014, 12]} />
                <meshStandardMaterial color="#2e3532" roughness={0.45} />
              </mesh>
            </group>
          )}
          {isStaff && (
            <mesh position={[0, -0.215, 0.045]} rotation={[0.3, 0, 0]}>
              <boxGeometry args={[0.028, 0.04, 0.075]} />
              <meshStandardMaterial color="#2c3a37" roughness={0.35} />
            </mesh>
          )}
        </group>
      </group>

      {/* Natural Legs & Detailed Two-Tone Sneakers */}
      {[-1, 1].map((side) => {
        const stride = side * (pose === 0 || pose === 3 ? 0.04 : 0.015);
        return (
          <group key={`leg-${side}`} position={[side * 0.082, 0, stride]}>
            <mesh position={[0, 0.625, 0]} castShadow>
              <capsuleGeometry args={[0.066, 0.25, 4, 10]} />
              <meshStandardMaterial color={pants} roughness={0.92} />
            </mesh>
            <mesh position={[0, 0.27, 0.006]} castShadow>
              <capsuleGeometry args={[0.053, 0.24, 4, 10]} />
              <meshStandardMaterial color={pants} roughness={0.92} />
            </mesh>
            <mesh position={[0, 0.052, 0.038]} rotation={[Math.PI / 2, 0, 0]} scale={[1, 1.15, 0.68]} castShadow>
              <capsuleGeometry args={[0.05, 0.11, 4, 10]} />
              <meshStandardMaterial color={shoe} roughness={0.74} />
            </mesh>
            <mesh position={[0, 0.014, 0.038]} scale={[0.98, 1, 1.12]}>
              <boxGeometry args={[0.098, 0.024, 0.195]} />
              <meshStandardMaterial color="#ecebe2" roughness={0.78} />
            </mesh>
          </group>
        );
      })}
      {selected && (
        <mesh position={[0, 0.018, 0]} rotation={[-Math.PI / 2, 0, 0]} raycast={() => {}}>
          <ringGeometry args={[0.26, 0.31, 28]} />
          <meshBasicMaterial color="#b68552" />
        </mesh>
      )}
    </group>
  </group>;
});
