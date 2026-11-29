import { memo, useEffect, useMemo } from 'react';
import type { ThreeEvent } from '@react-three/fiber';
import { CanvasTexture, Quaternion, SRGBColorSpace, Vector3 } from 'three';
import type { Camera, Layout } from '../../types';
import type { Selection } from '../canvas/shared';
import { cameraProjection } from '../../core/camera';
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

export const CameraModel3D = memo(function CameraModel3D({ camera, layout, selected, onSelect, onCameraView }: {
  camera: Camera; layout: Layout; selected: boolean;
  onSelect: (selection: Selection) => void; onCameraView: (id: string) => void;
}) {
  const pose = cameraAssemblyPose(camera, layout);
  const armEnd = pose.bodyPosition.clone().add(new Vector3(0, 0.06 * pose.bodyScale, 0));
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
      <group scale={pose.bodyScale} rotation={[0, -camera.pan * Math.PI / 180, 0]}>
        <group rotation={[0, 0, -cameraProjection(camera).tilt * Math.PI / 180]}>
          <Block size={[0.3, 0.16, 0.18]} color={selected ? '#d5b98f' : '#eeeee3'} roughness={0.38} metalness={0.12} />
          <Block size={[0.29, 0.014, 0.194]} at={[0.015, 0.087, 0]} color="#faf9ef" roughness={0.35} metalness={0.15} />
          <mesh position={[0.173, 0, 0]} rotation={[0, 0, Math.PI / 2]} castShadow>
            <cylinderGeometry args={[0.077, 0.077, 0.074, 24]} /><meshStandardMaterial color="#2c3f3b" roughness={0.3} metalness={0.45} />
          </mesh>
          <mesh position={[0.212, 0, 0]} rotation={[0, 0, Math.PI / 2]}>
            <cylinderGeometry args={[0.043, 0.043, 0.007, 24]} /><meshStandardMaterial color="#0d2428" roughness={0.05} metalness={0.88} />
          </mesh>
          {Array.from({ length: 6 }, (_, index) => {
            const angle = index * Math.PI / 3;
            return <mesh key={index} position={[0.212, Math.cos(angle) * 0.059, Math.sin(angle) * 0.059]}>
              <sphereGeometry args={[0.006, 8, 6]} /><meshStandardMaterial color="#c4d0bf" roughness={0.22} metalness={0.55} />
            </mesh>;
          })}
          <Block size={[0.025, 0.009, 0.004]} at={[0.08, 0.043, 0.093]} color="#4fc975" emissive="#45c86d" emissiveIntensity={0.9} roughness={0.25} />
          {selected && <mesh raycast={() => {}}><boxGeometry args={[0.34, 0.205, 0.215]} /><meshBasicMaterial color="#bc8355" wireframe transparent opacity={0.45} /></mesh>}
        </group>
      </group>
      <CameraLabel id={camera.id} selected={selected} />
    </group>
  </group>;
});
