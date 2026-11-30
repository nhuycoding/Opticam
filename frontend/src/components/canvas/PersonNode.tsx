import { memo, useRef } from 'react';
import { Circle, Ellipse, Group, Line, Rect, Text } from 'react-konva';
import type { Obstacle, Person } from '../../types';
import { distToObs, round2 } from '../../core/geometry';
import { canPlacePerson } from '../../core/person';
import { type Selection } from './shared';

const TOP_SHIRTS = ['#567a6b', '#6d7792', '#a87f58', '#587e8d', '#8c6662'];
const TOP_SKINS = ['#d6b697', '#cfa884', '#ddbda0'];
const TOP_HAIRS = ['#3b362f', '#4e4237', '#2b2926'];

interface Props {
  person: Person;
  ppm: number;
  selected: boolean;
  onSelect: (selection: Selection) => void;
  roomW: number;
  roomH: number;
  obstacles: Obstacle[];
  floorPolygon?: [number, number][];
  onMove: (person: Person) => void;
}

export const PersonNode = memo(function PersonNode({ person, ppm, selected, roomW, roomH, obstacles, floorPolygon, onSelect, onMove }: Props) {
  const x = person.x * ppm, y = person.y * ppm;
  const lastValid = useRef({ x, y });
  const variation = Array.from(person.id).reduce((sum, ch, idx) => sum + ch.charCodeAt(0) * (idx + 1), 0);
  const isStaff = obstacles.some((o) => o.type === 'pos' && distToObs(person.x, person.y, o) <= 1.15);
  const shirt = selected ? '#b68552' : isStaff ? '#4b6c61' : TOP_SHIRTS[variation % TOP_SHIRTS.length];
  const skin = TOP_SKINS[variation % TOP_SKINS.length];
  const hair = TOP_HAIRS[variation % TOP_HAIRS.length];
  const pose = isStaff ? 0 : variation % 4;
  const facingDeg = ((variation % 7) - 3) * 14;
  const hasBackpack = !isStaff && variation % 4 === 0;
  const hasToteBag = !isStaff && !hasBackpack && variation % 4 === 2;
  const hasCasualCap = !isStaff && variation % 6 === 1;

  return (
    <Group
      name="person-node"
      x={x}
      y={y}
      draggable
      onPointerDown={() => onSelect({ kind: 'person', id: person.id })}
      onDragStart={(event) => { lastValid.current = event.target.getAbsolutePosition(); }}
      dragBoundFunc={function (pos) {
        const transform = this.getParent()!.getAbsoluteTransform();
        const local = transform.copy().invert().point(pos);
        const nextX = local.x / ppm, nextY = local.y / ppm;
        if (canPlacePerson(nextX, nextY, roomW, roomH, obstacles, floorPolygon)) {
          lastValid.current = pos;
          return pos;
        }
        return lastValid.current;
      }}
      onDragEnd={(event) => {
        const next = {
          ...person,
          x: floorPolygon ? event.target.x() / ppm : round2(Math.max(0, Math.min(event.target.x() / ppm, roomW))),
          y: floorPolygon ? event.target.y() / ppm : round2(Math.max(0, Math.min(event.target.y() / ppm, roomH)))
        };
        onMove(next);
      }}
    >
      <Circle radius={19} fill="rgba(255,255,255,.01)" />
      <Circle radius={18} fill={selected ? 'rgba(182,133,82,.10)' : 'transparent'} stroke={selected ? '#92704b' : '#8d9c7c'} strokeWidth={selected ? 1.4 : 0.65} dash={[3, 3]} listening={false} />
      <Group rotation={facingDeg} listening={false}>
        {/* Backpack behind shoulders */}
        {hasBackpack && (
          <Rect x={-8.5} y={-8.5} width={17} height={7} cornerRadius={2.5} fill="#43525b" stroke="#fffef4" strokeWidth={0.8} />
        )}
        {/* Arms with gentle elbow curve / browsing posture */}
        <Line points={pose === 1 ? [-12, 1, -14, 7, -11, 11] : [-12, 1, -13, 6, -11, 10]} stroke={shirt} strokeWidth={3.6} lineCap="round" lineJoin="round" />
        <Line points={pose === 0 || pose === 3 ? [12, 1, 14, 7, 10, 12] : [12, 1, 13, 6, 11, 10]} stroke={shirt} strokeWidth={3.6} lineCap="round" lineJoin="round" />
        <Circle x={-11} y={pose === 1 ? 11 : 10} radius={2.2} fill={skin} />
        <Circle x={pose === 0 || pose === 3 ? 10 : 11} y={pose === 0 || pose === 3 ? 12 : 10} radius={2.2} fill={skin} />
        {pose === 1 && !isStaff && (
          <Group>
            <Rect x={-17} y={9} width={8} height={10} cornerRadius={2} fill="#6e867c" stroke="#455850" strokeWidth={0.8} />
            <Line points={[-15, 11, -11, 11]} stroke="#3c4b45" strokeWidth={1.1} lineCap="round" />
            <Circle x={-14} y={14} radius={1.6} fill="#d98a4e" />
            <Circle x={-11.5} y={16} radius={1.4} fill="#89b8a1" />
          </Group>
        )}
        {pose === 2 && !isStaff && (
          <Rect x={8.5} y={10} width={3.6} height={5.2} cornerRadius={0.8} fill="#a8d8f0" stroke="#252c2c" strokeWidth={0.6} />
        )}
        {pose === 3 && !isStaff && (
          <Group>
            <Rect x={-16} y={9} width={7} height={9} cornerRadius={1.5} fill="#cfb284" stroke="#9e7f52" strokeWidth={0.7} />
            <Circle x={10.5} y={13} radius={2.6} fill="#efeae0" stroke="#9e7f52" strokeWidth={0.7} />
            <Circle x={10.5} y={13} radius={1.1} fill="#3c4540" />
          </Group>
        )}
        {hasToteBag && (
          <Rect x={10.5} y={-2} width={5} height={9} cornerRadius={1.5} fill="#dfd3b6" stroke="#9c7e54" strokeWidth={0.7} />
        )}
        {/* Shoulders & Torso */}
        <Ellipse y={1.5} radiusX={13} radiusY={7.5} fill={shirt} stroke="#fffef4" strokeWidth={1.3} />
        {isStaff && (
          <>
            <Line points={[-8, 5, 8, 5]} stroke="#274038" strokeWidth={2.4} lineCap="round" />
            <Circle x={5.5} y={3.8} radius={1.3} fill="#efe8d5" />
          </>
        )}
        {/* Head & directional hair / staff visor / cap */}
        <Circle y={-1.5} radius={6.8} fill={skin} stroke="#fffef4" strokeWidth={1.1} />
        <Ellipse y={-3.4} radiusX={6.4} radiusY={4.6} fill={isStaff ? '#2e4840' : hasCasualCap ? '#4a5568' : hair} />
        {(isStaff || hasCasualCap) && (
          <Rect x={-4.8} y={2.5} width={9.6} height={3} cornerRadius={1.4} fill={isStaff ? '#243a33' : '#3a4454'} stroke="#fffef4" strokeWidth={0.5} />
        )}
        {!isStaff && !hasCasualCap && variation % 2 === 1 && <Circle y={-7.5} radius={2.6} fill={hair} stroke="#fffef4" strokeWidth={0.6} />}
      </Group>
      {selected && (
        <Group y={21} listening={false}>
          <Rect x={-22} y={0} width={44} height={14} fill="#fffef8" stroke="#92704b" strokeWidth={0.8} cornerRadius={3} />
          <Text x={-22} y={1} width={44} height={12} text={person.id.replace('PERSON-', 'P')} fontSize={8.5} fontStyle="bold" fill="#765d42" align="center" verticalAlign="middle" />
        </Group>
      )}
    </Group>
  );
});
