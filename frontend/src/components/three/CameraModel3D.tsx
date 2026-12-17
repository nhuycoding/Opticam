import { memo, useEffect, useMemo } from 'react';
import type { ThreeEvent } from '@react-three/fiber';
import { CanvasTexture, Quaternion, SRGBColorSpace, Vector3 } from 'three';
import type { Camera, Layout } from '../../types';
import type { Selection } from '../canvas/shared';
import { cameraMount, cameraProjection } from '../../core/camera';
import { Block } from './Fixtures3D';
import { cameraAssemblyPose } from './sceneGeometry';

function CameraLabel({ id, selected }: { id: string; selected: boolean }) {
  const map = useMemo(() => {
    const canvas = document.createElement('canvas'); canvas.width = 256; canvas.height = 64;
    const context = canvas.getContext('2d')!;
    context.fillStyle = selected ? '#895b3b' : '#fffef7';
    context.beginPath(); context.roundRect(3, 3, 250, 58, 14); context.fill();
    context.strokeStyle = selected ? '#6f462b' : '#d2cbb8';
    context.lineWidth = 3;
    context.stroke();
    context.font = '600 25px sans-serif'; context.textAlign = 'center'; context.textBaseline = 'middle';
    context.fillStyle = selected ? '#fffdf6' : '#354c46'; context.fillText(id, 128, 33, 236);
    const texture = new CanvasTexture(canvas); texture.colorSpace = SRGBColorSpace; return texture;
  }, [id, selected]);
  useEffect(() => () => map.dispose(), [map]);
  return <sprite position={[0, 0.4, 0]} scale={[0.85, 0.2125, 1]}><spriteMaterial map={map} depthTest={false} transparent /></sprite>;
}

export const CameraModel3D = memo(function CameraModel3D({ camera, layout, selected, showLabel = true, onSelect, onCameraView }: {
  camera: Camera; layout: Layout; selected: boolean; showLabel?: boolean;
  onSelect: (selection: Selection) => void; onCameraView: (id: string) => void;
}) {
  const pose = cameraAssemblyPose(camera, layout);
  const isCeiling = cameraMount(camera) === 'ceiling';
  const tiltRad = -cameraProjection(camera).tilt * Math.PI / 180;
  const armEnd = pose.bodyPosition.clone().add(new Vector3(0, (isCeiling ? 0.095 : 0.06) * pose.bodyScale, 0));
  const armVector = armEnd.clone().sub(pose.mountPosition);
  const armRotation = new Quaternion().setFromUnitVectors(new Vector3(0, 1, 0), armVector.clone().normalize());
  const plateRotation = new Quaternion().setFromUnitVectors(new Vector3(0, 1, 0), pose.mountDirection);
  const click = (event: ThreeEvent<MouseEvent>) => {
    if (event.delta > 5) return;
    event.stopPropagation(); onSelect({ kind: 'cam', id: camera.id });
  };
  return <group onClick={click} onDoubleClick={event => { event.stopPropagation(); onCameraView(camera.id); }}>
    <mesh position={pose.mountPosition} quaternion={plateRotation} castShadow>
      <cylinderGeometry args={[0.095, 0.095, 0.025, 20]} /><meshStandardMaterial color="#b8c2ba" roughness={0.32} metalness={0.62} />
    </mesh>
    {armVector.lengthSq() > 0.0001 && <mesh position={pose.mountPosition.clone().add(armEnd).multiplyScalar(0.5)} quaternion={armRotation} castShadow>
      <cylinderGeometry args={[0.022, 0.026, armVector.length(), 12]} /><meshStandardMaterial color="#8e9d93" roughness={0.35} metalness={0.55} />
    </mesh>}
    <group position={pose.bodyPosition}>
      {isCeiling ? (
        <group scale={pose.bodyScale} rotation={[0, -camera.pan * Math.PI / 180, 0]}>
          {/* Ceiling Dome Camera: recessed collar, bezel trim ring, smoked acrylic bubble & internal gimbal */}
          <mesh position={[0, 0.065, 0]} castShadow>
            <cylinderGeometry args={[0.145, 0.165, 0.06, 24]} />
            <meshStandardMaterial color={selected ? '#d5b98f' : '#eef1ea'} roughness={0.34} metalness={0.18} />
          </mesh>
          <mesh position={[0, 0.032, 0]} castShadow>
            <cylinderGeometry args={[0.162, 0.156, 0.016, 24]} />
            <meshStandardMaterial color="#8c9b92" roughness={0.3} metalness={0.45} />
          </mesh>
          <group position={[0, 0.02, 0]} rotation={[0, 0, tiltRad]}>
            <mesh castShadow>
              <sphereGeometry args={[0.095, 18, 12]} />
              <meshStandardMaterial color="#1f2c2a" roughness={0.28} metalness={0.55} />
            </mesh>
            <mesh position={[0.088, 0, 0]} rotation={[0, 0, Math.PI / 2]}>
              <cylinderGeometry args={[0.044, 0.048, 0.022, 18]} />
              <meshStandardMaterial color="#122126" roughness={0.08} metalness={0.85} />
            </mesh>
            <mesh position={[0.10, 0, 0]} rotation={[0, 0, Math.PI / 2]}>
              <cylinderGeometry args={[0.028, 0.028, 0.008, 16]} />
              <meshStandardMaterial color="#254c5a" emissive="#133340" emissiveIntensity={0.45} roughness={0.05} metalness={0.9} />
            </mesh>
          </group>
          <mesh position={[0, 0.03, 0]}>
            <sphereGeometry args={[0.145, 24, 14, 0, Math.PI * 2, Math.PI / 2, Math.PI / 2]} />
            <meshStandardMaterial color="#1b2628" roughness={0.08} metalness={0.35} transparent opacity={0.46} />
          </mesh>
          <Block size={[0.02, 0.008, 0.014]} at={[0.125, 0.042, 0.075]} color="#4fc975" emissive="#45c86d" emissiveIntensity={0.95} roughness={0.25} />
          {selected && <mesh position={[0, 0.02, 0]} raycast={() => {}}><cylinderGeometry args={[0.18, 0.18, 0.16, 20]} /><meshBasicMaterial color="#bc8355" wireframe transparent opacity={0.45} /></mesh>}
        </group>
      ) : (
        <group scale={pose.bodyScale} rotation={[0, -camera.pan * Math.PI / 180, 0]}>
          <group rotation={[0, 0, tiltRad]}>
            {/* Wall Bullet IP Camera: brushed cylindrical barrel, sunshield canopy, glass lens & IR ring */}
            <mesh rotation={[0, 0, Math.PI / 2]} castShadow>
              <cylinderGeometry args={[0.082, 0.086, 0.30, 24]} />
              <meshStandardMaterial color={selected ? '#d5b98f' : '#eef1e9'} roughness={0.34} metalness={0.22} />
            </mesh>
            <mesh position={[-0.148, 0, 0]} rotation={[0, 0, Math.PI / 2]} castShadow>
              <cylinderGeometry args={[0.078, 0.082, 0.024, 24]} />
              <meshStandardMaterial color="#7b8b82" roughness={0.32} metalness={0.5} />
            </mesh>
            {/* Contoured aluminum sunshield hood */}
            <Block size={[0.31, 0.016, 0.175]} at={[0.025, 0.088, 0]} color="#f8f8f0" roughness={0.3} metalness={0.22} />
            <mesh position={[0.165, 0, 0]} rotation={[0, 0, Math.PI / 2]} castShadow>
              <cylinderGeometry args={[0.081, 0.081, 0.068, 24]} /><meshStandardMaterial color="#2a3d39" roughness={0.28} metalness={0.48} />
            </mesh>
            <mesh position={[0.201, 0, 0]} rotation={[0, 0, Math.PI / 2]}>
              <cylinderGeometry args={[0.044, 0.044, 0.008, 24]} /><meshStandardMaterial color="#0d2428" roughness={0.05} metalness={0.9} />
            </mesh>
            {Array.from({ length: 6 }, (_, index) => {
              const angle = index * Math.PI / 3;
              return <mesh key={index} position={[0.201, Math.cos(angle) * 0.06, Math.sin(angle) * 0.06]}>
                <sphereGeometry args={[0.006, 8, 6]} /><meshStandardMaterial color="#c4d0bf" roughness={0.22} metalness={0.55} />
              </mesh>;
            })}
            <Block size={[0.024, 0.009, 0.005]} at={[0.075, 0.042, 0.086]} color="#4fc975" emissive="#45c86d" emissiveIntensity={0.95} roughness={0.25} />
            {selected && <mesh raycast={() => {}}><boxGeometry args={[0.36, 0.205, 0.21]} /><meshBasicMaterial color="#bc8355" wireframe transparent opacity={0.45} /></mesh>}
          </group>
        </group>
      )}
      {showLabel && <CameraLabel id={camera.id} selected={selected} />}
    </group>
  </group>;
});
