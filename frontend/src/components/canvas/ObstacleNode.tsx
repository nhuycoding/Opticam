import { FixtureArt, ShelfItemGlyph } from './FixtureArt';
import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type Konva from 'konva';
import { Circle, Group, Line, Rect, Shape, Text } from 'react-konva';
import type { Obstacle } from '../../types';
import { clamp, obsPoly, snap } from '../../core/geometry';
import { placeMovedObstacle, resizeObstacle } from '../../core/editor';
import { analyzeObstacleCraved } from '../../core/craved';
import { OBS_FILL, type Selection } from './shared';

interface Props {
  floorPolygon?: [number, number][];
  labelScale?: number;
  stairDirection?: 'up' | 'down' | 'both';
  obs: Obstacle; all: Obstacle[]; ppm: number; roomW: number; roomH: number; grid: number; selected: boolean;
  onSelect: (s: Selection) => void; onObstacle: (o: Obstacle) => void;
  onRotate?: (dir: 1 | -1) => void;
}

/** Shared floor placement keeps plan dragging consistent with 3D dragging. */
export const ObstacleNode = memo(function ObstacleNode({ floorPolygon, labelScale = 1, stairDirection = 'up', obs: o, all, ppm, roomW, roomH, grid, selected, onSelect, onObstacle, onRotate }: Props) {
  const [conflict, setConflict] = useState(false);
  const conflictRef = useRef(false);
  const dragRafRef = useRef<number>(0);
  const artRef = useRef<Konva.Group>(null);
  const origin = useRef({ x: 0, y: 0 });
  const test = (cx: number, cy: number) => {
    const n = placeMovedObstacle({ widthM: roomW, heightM: roomH, gridM: grid, floorPolygon, obstacles: all }, o, cx, cy);
    return { n, hit: n === null };
  };
  const setConflictSafe = (next: boolean) => {
    if (conflictRef.current !== next) {
      conflictRef.current = next;
      setConflict(next);
    }
  };
  useEffect(() => () => {
    if (dragRafRef.current && typeof window !== 'undefined' && typeof window.cancelAnimationFrame === 'function') {
      window.cancelAnimationFrame(dragRafRef.current);
    }
  }, []);
  const wPx = o.w * ppm, hPx = o.h * ppm;
  const isShelf = o.type === 'shelf' && (!o.fixture || o.fixture === 'gondola'), isPos = o.type === 'pos' && !o.fixture, isEntrance = o.type === 'entrance';
  const border = conflict ? '#c74747' : selected ? '#92704b' : '#8b937d';
  const shelfAlongY = hPx >= wPx;
  const shelfLength = shelfAlongY ? hPx : wPx;
  const shelfSections = Math.max(1, Math.min(8, Math.floor(shelfLength / Math.max(1, ppm * 0.7))));
  const entranceInside = o.angle % 180 === 0
    ? (o.y < roomH / 2 ? 1 : -1)
    : (o.x < roomW / 2 ? -1 : 1);
  const doorHingeX = Math.min(5, wPx / 3), doorHingeY = hPx / 2;
  const doorLeafLength = Math.max(0, wPx - doorHingeX - 4);
  const isPoly = Boolean(o.polygon && o.polygon.length >= 3);
  const labelY = isPoly ? Math.max(4, hPx / 2 - 9) : isPos ? hPx * .55 : Math.max(0, hPx / 2 - 15);
  const labelHeight = isPoly ? 18 : isPos ? Math.max(12, hPx * .42) : Math.min(30, hPx);
  const labelFontSize = isPoly ? 9 : Math.min(10, Math.max(7, Math.min(wPx / 5.4, labelHeight / 2.4)));
  const verticalLabel = !isPoly && hPx > wPx * 1.7 && wPx >= 18 && hPx >= 64;
  const showLabel = !isEntrance && o.fixture !== 'partition' && !verticalLabel && wPx >= 54 && labelHeight >= (isPos && !isPoly ? 16 : 18);
  const normAngle = ((o.angle % 360) + 360) % 360;
  const flipText = normAngle > 90 && normAngle <= 270;
  const labelW = wPx - (isPos ? 4 : 0);
  const labelX = isPos ? 2 : 0;
  const polygon = useMemo(() => obsPoly(o), [o]);
  const rotateX = Math.max(...polygon.map(point => point[0])) * ppm + 18 * labelScale;
  const rotateY = Math.min(...polygon.map(point => point[1])) * ppm + 13 * labelScale;
  const cravedGoods = useMemo(
    () => (isShelf ? analyzeObstacleCraved(o).tierAnalyses.flatMap(t => t.goods) : []),
    [isShelf, o]
  );
  const shelfStockColors = cravedGoods.length ? cravedGoods.map(g => g.colors[0]) : ['#c6cdb8', '#d5cbb4', '#b9c2a5'];
  const shelfStockAccents = cravedGoods.length ? cravedGoods.map(g => g.colors[1]) : ['#e2e5d4', '#ede4cb', '#d8e0c9'];
  const shelfStockShapes = cravedGoods.length ? cravedGoods.map(g => g.shape) : (['pouch'] as const);
  const resizeStep = Math.max(0.05, Math.min(0.1, grid));
  const testResize = (rawW: number, rawH: number): Obstacle | null => {
    const nextW = Math.max(0.2, Math.round(clamp(rawW, 0.2, roomW) / resizeStep) * resizeStep);
    const nextH = Math.max(0.2, Math.round(clamp(rawH, 0.2, roomH) / resizeStep) * resizeStep);
    const dummyLayout = { widthM: roomW, heightM: roomH, gridM: grid, floorPolygon, obstacles: all, version: '1.0', name: '', pixelsPerMeter: ppm, targetHeight: 1.6 as const, risk: {}, riskStrokes: [], cameras: [] };
    const resized = resizeObstacle(dummyLayout, o.id, snap(nextW, 0.05), snap(nextH, 0.05), { anchorTopLeft: true });
    const found = resized.obstacles.find(item => item.id === o.id);
    return found && (Math.abs(found.w - o.w) > 1e-4 || Math.abs(found.h - o.h) > 1e-4) ? found : null;
  };
  useLayoutEffect(() => {
    const node = artRef.current;
    if (!node || typeof node.cache !== 'function') return;
    try {
      node.clearCache();
      if (isPoly || wPx <= 0 || hPx <= 0) return;
      node.cache({ x: -12, y: -14, width: wPx + 24, height: hPx + 28, pixelRatio: 1 });
    } catch {
      // Ignore headless/JSDOM canvas cache errors in tests.
    }
  }, [isPoly, wPx, hPx, o.type, o.fixture, o.label, o.angle, o.tiers, border, selected, ppm, roomW, roomH]);

  return (
    <>
    <Group x={(o.x + o.w / 2) * ppm} y={(o.y + o.h / 2) * ppm} offsetX={wPx / 2} offsetY={hPx / 2} rotation={o.angle} draggable
      onPointerDown={() => onSelect({ kind: 'obs', id: o.id })}
      onDragStart={(e) => { origin.current = { x: e.target.x(), y: e.target.y() }; }}
      onDragMove={(e) => {
        const target = e.target;
        if (typeof window !== 'undefined' && typeof window.requestAnimationFrame === 'function') {
          if (dragRafRef.current) return;
          dragRafRef.current = window.requestAnimationFrame(() => {
            dragRafRef.current = 0;
            setConflictSafe(test(target.x() / ppm, target.y() / ppm).hit);
          });
        } else {
          setConflictSafe(test(target.x() / ppm, target.y() / ppm).hit);
        }
      }}
      onDragEnd={(e) => {
        if (dragRafRef.current && typeof window !== 'undefined' && typeof window.cancelAnimationFrame === 'function') {
          window.cancelAnimationFrame(dragRafRef.current);
          dragRafRef.current = 0;
        }
        const { n } = test(e.target.x() / ppm, e.target.y() / ppm);
        setConflictSafe(false);
        if (!n) { e.target.position(origin.current); return; }
        onObstacle(n); e.target.position({ x: (n.x + n.w / 2) * ppm, y: (n.y + n.h / 2) * ppm }); e.target.rotation(n.angle);
      }}>
      <Group ref={artRef} listening={!isPoly}>
      {isEntrance && <Rect x={0} y={-11} width={wPx} height={hPx+22} fill="#fafbf6" listening={false} />}
      {o.polygon && o.polygon.length >= 3 ? (
        <>
          <Line
            points={o.polygon.flatMap(([px, py]) => [px * ppm, py * ppm])}
            closed
            fill={o.fixture === 'partition' ? '#c3c6b7' : OBS_FILL[o.type]}
            stroke={o.fixture === 'partition' ? (selected ? '#92704b' : '#647156') : border}
            strokeWidth={selected ? 2 : (o.fixture === 'partition' ? 1.4 : 1)}
            shadowColor="#38412c"
            shadowBlur={3}
            shadowOffsetX={2}
            shadowOffsetY={3}
            shadowOpacity={0.09}
          />
          {o.fixture === 'partition' && (
            <Shape
              listening={false}
              sceneFunc={(ctx) => {
                const pts = o.polygon!;
                ctx.save();
                ctx.beginPath();
                pts.forEach(([px, py], i) => {
                  if (i === 0) ctx.moveTo(px * ppm, py * ppm);
                  else ctx.lineTo(px * ppm, py * ppm);
                });
                ctx.closePath();
                ctx.clip();
                ctx.beginPath();
                for (let d = -hPx; d < wPx + hPx; d += 10) {
                  ctx.moveTo(d, 0);
                  ctx.lineTo(d + hPx, hPx);
                }
                ctx.setAttr('strokeStyle', 'rgba(100,113,86,0.35)');
                ctx.setAttr('lineWidth', 0.8);
                ctx.stroke();
                ctx.restore();
              }}
            />
          )}
        </>
      ) : (
        <>
          <Rect width={wPx} height={hPx} fill={OBS_FILL[o.type]} cornerRadius={2} shadowColor="#38412c" shadowBlur={3} shadowOffsetX={2} shadowOffsetY={3} shadowOpacity={.09} stroke={border} strokeWidth={selected ? 2 : 1} />
          {o.fixture && o.fixture !== 'gondola' && o.type !== 'pos' && <FixtureArt obstacle={o} width={wPx} height={hPx} ppm={ppm} roomW={roomW} roomH={roomH} floorPolygon={floorPolygon} obstacles={all} stairDirection={stairDirection} />}
        </>
      )}
      {!o.polygon?.length && isShelf && wPx > 12 && hPx > 12 && <>
        <Rect x={4} y={4} width={wPx - 8} height={hPx - 8} fill="#f3f2e9" cornerRadius={2} stroke="#bec4ad" strokeWidth={0.7} />
        {Array.from({ length: shelfSections }, (_, i) => {
          const start = i * shelfLength / shelfSections + 8;
          const span = Math.max(0, shelfLength / shelfSections - 16);
          const across = Math.max(0, (shelfAlongY ? wPx : hPx) / 2 - 11);
          return <Group key={`stock-${i}`} listening={false}>
            {[0,1].map(side => <Group key={side}>
              {[0,1,2].map(slot => {
                const idx = (i + side + slot) % shelfStockColors.length;
                return <ShelfItemGlyph key={slot}
                  x={shelfAlongY ? 7 + side * (wPx/2-1) : start + slot * span/3}
                  y={shelfAlongY ? start + slot * span/3 : 7 + side * (hPx/2-1)}
                  width={shelfAlongY ? across : Math.max(0, span/3-3)}
                  height={shelfAlongY ? Math.max(0, span/3-3) : across}
                  shape={shelfStockShapes[idx % shelfStockShapes.length]}
                  color={shelfStockColors[idx]}
                  accent={shelfStockAccents[idx % shelfStockAccents.length]}
                />;
              })}
            </Group>)}
          </Group>;
        })}
        {shelfAlongY
          ? <>
            <Rect x={5} y={5} width={wPx - 10} height={4} fill="#aab49a" cornerRadius={2} listening={false} />
            <Rect x={5} y={hPx - 9} width={wPx - 10} height={4} fill="#aab49a" cornerRadius={2} listening={false} />
          </>
          : <>
            <Rect x={5} y={5} width={4} height={hPx - 10} fill="#aab49a" cornerRadius={2} listening={false} />
            <Rect x={wPx - 9} y={5} width={4} height={hPx - 10} fill="#aab49a" cornerRadius={2} listening={false} />
          </>}
        {Array.from({ length: shelfSections - 1 }, (_, index) => {
          const position = ((index + 1) * shelfLength) / shelfSections;
          return <Group key={index} listening={false}>
            <Line points={shelfAlongY ? [5, position, wPx - 5, position] : [position, 5, position, hPx - 5]}
              stroke="#9ca78c" strokeWidth={1} />
            <Circle x={shelfAlongY ? wPx / 2 : position} y={shelfAlongY ? position : hPx / 2} radius={1.6} fill="#7e8b6f" />
          </Group>;
        })}
        {shelfAlongY
          ? <>
            <Line points={[wPx * 0.28, 5, wPx * 0.28, hPx - 5]} stroke="#bdc4ad" strokeWidth={0.7} listening={false} />
            <Line points={[wPx * 0.5, 5, wPx * 0.5, hPx - 5]} stroke="#8c977d" strokeWidth={1.1} listening={false} />
            <Line points={[wPx * 0.72, 5, wPx * 0.72, hPx - 5]} stroke="#bdc4ad" strokeWidth={0.7} listening={false} />
          </>
          : <>
            <Line points={[5, hPx * 0.28, wPx - 5, hPx * 0.28]} stroke="#bdc4ad" strokeWidth={0.7} listening={false} />
            <Line points={[5, hPx * 0.5, wPx - 5, hPx * 0.5]} stroke="#8c977d" strokeWidth={1.1} listening={false} />
            <Line points={[5, hPx * 0.72, wPx - 5, hPx * 0.72]} stroke="#bdc4ad" strokeWidth={0.7} listening={false} />
          </>}
      </>}
      {!o.polygon?.length && isPos && <>
        <Rect x={4} y={hPx * 0.7} width={Math.max(0, wPx - 8)} height={Math.max(0, hPx * 0.25 - 4)} fill="#b99b70" cornerRadius={2} listening={false} />
        <Line points={[4, hPx * 0.7, wPx - 4, hPx * 0.7]} stroke="#987b56" strokeWidth={1.2} listening={false} />
        {wPx >= 70 && hPx >= 35 && <>
          <Rect x={wPx - 30} y={6} width={21} height={16} fill="#44523d" cornerRadius={2} listening={false} />
          <Rect x={wPx - 27} y={9} width={15} height={9} fill="#b8d4c5" cornerRadius={1} listening={false} />
          <Line points={[wPx-19.5,22,wPx-19.5,28,wPx-27,28,wPx-12,28]} stroke="#6c725b" strokeWidth={2} listening={false} />
          <Rect x={wPx - 40} y={8} width={7} height={11} cornerRadius={1.5} fill="#313d37" listening={false} />
          <Rect x={wPx - 38.5} y={9.5} width={4} height={4.5} fill="#88b4b8" listening={false} />
          <Rect x={7} y={7} width={20} height={13} fill="#e5dcc9" stroke="#ab946f" strokeWidth={.7} cornerRadius={1} listening={false} />
          <Line points={[11,11,23,11,11,15,23,15]} stroke="#bdac8c" strokeWidth={1} listening={false} />
          <Circle x={32} y={13} radius={2.2} fill="#4d6752" listening={false} />
        </>}
      </>}
      {isEntrance && <>
        <Rect x={2} y={2} width={Math.max(0, wPx - 4)} height={Math.max(0, hPx - 4)} fill="#e1e7d7" stroke="#9aa78a" strokeWidth={1} listening={false} />
        <Line points={[2, doorHingeY, wPx - 2, doorHingeY]} stroke="#f6faf4" strokeWidth={2.4} listening={false} />
        <Line points={[doorHingeX, doorHingeY, doorHingeX, doorHingeY + entranceInside * doorLeafLength]}
          stroke="#5c754d" strokeWidth={2.2} listening={false} />
        <Circle x={doorHingeX} y={doorHingeY} radius={2.2} fill="#5c754d" listening={false} />
        <Circle x={doorHingeX} y={doorHingeY + entranceInside * (doorLeafLength * 0.78)} radius={1.6} fill="#8c9d92" listening={false} />
        <Shape listening={false} sceneFunc={(ctx) => {
          ctx.beginPath();
          ctx.arc(doorHingeX, doorHingeY, doorLeafLength, 0, entranceInside * Math.PI / 2, entranceInside < 0);
          ctx.setAttr('strokeStyle', 'rgba(107,129,85,.5)');
          ctx.setAttr('lineWidth', 1);
          ctx.stroke();
        }} />
      </>}
      {verticalLabel && !isEntrance && <Group x={wPx/2} y={hPx/2} rotation={-90} listening={false}>
        <Rect x={-Math.min(150,hPx-8)/2} y={-11} width={Math.min(150,hPx-8)} height={22} fill="#f7f6ee" opacity={.94} cornerRadius={2}/>
        <Text x={-Math.min(150,hPx-8)/2} y={-8} width={Math.min(150,hPx-8)} height={18} text={o.label} fontSize={9} fill="#536047" align="center" verticalAlign="middle"/>
      </Group>}
      {showLabel && <Rect x={Math.max(1,wPx*.08)} y={labelY} width={wPx*.84} height={labelHeight} fill={isPos ? '#d6c4a5' : '#f7f6ed'} opacity={.96} cornerRadius={2} listening={false} />}
      {showLabel && <Text x={labelX + (flipText ? labelW / 2 : 0)} y={labelY + (flipText ? labelHeight / 2 : 0)} offsetX={flipText ? labelW / 2 : 0} offsetY={flipText ? labelHeight / 2 : 0} rotation={flipText ? 180 : 0} width={labelW} height={labelHeight}
        text={o.label} align="center" verticalAlign="middle" fill="#536047" fontSize={labelFontSize} fontStyle="bold" listening={false} />}
      </Group>
      {selected && (isPoly ? (
        <Line points={o.polygon!.flatMap(([px, py]) => [px * ppm, py * ppm])} closed stroke="#92704b" strokeWidth={1.2} dash={[4, 3]} listening={false} />
      ) : <>
        <Rect x={-5} y={-5} width={wPx+10} height={hPx+10} stroke="#92704b" strokeWidth={.7} dash={[3,3]} listening={false} />
        {[[0,0],[wPx,0],[0,hPx]].map(([x,y],i) => <Rect key={i} x={x-2} y={y-2} width={4} height={4} fill="#fffef8" stroke="#92704b" strokeWidth={.8} listening={false} />)}
        <Circle
          name="obstacle-resize-handle"
          x={wPx}
          y={hPx}
          radius={5.5 * labelScale}
          fill="#fffef8"
          stroke={conflict ? '#c74747' : '#765d42'}
          strokeWidth={1.6}
          draggable
          onPointerDown={(e) => { e.cancelBubble = true; }}
          onDragStart={(e) => { e.cancelBubble = true; }}
          onDragMove={(e) => {
            e.cancelBubble = true;
            const rawW = e.target.x() / ppm;
            const rawH = e.target.y() / ppm;
            const updated = testResize(rawW, rawH);
            if (updated) {
              setConflict(false);
              onObstacle(updated);
              e.target.position({ x: updated.w * ppm, y: updated.h * ppm });
              return;
            }
            const snappedW = Math.round(clamp(rawW, 0.2, roomW) / resizeStep) * resizeStep;
            const snappedH = Math.round(clamp(rawH, 0.2, roomH) / resizeStep) * resizeStep;
            setConflict(Math.abs(snappedW - o.w) > 1e-4 || Math.abs(snappedH - o.h) > 1e-4);
            e.target.position({ x: wPx, y: hPx });
          }}
          onDragEnd={(e) => {
            e.cancelBubble = true;
            setConflict(false);
            e.target.position({ x: wPx, y: hPx });
          }}
        />
      </>)}
    </Group>
    {selected && !isEntrance && onRotate && <Group name="obstacle-rotate-control" x={rotateX} y={rotateY} scaleX={labelScale} scaleY={labelScale}
      onPointerDown={event => { event.cancelBubble = true; }}
      onPointerClick={event => { event.cancelBubble = true; onRotate(1); }}>
      <Circle radius={13} fill="#fffef8" stroke="#92704b" strokeWidth={1} shadowColor="#38412c" shadowBlur={3} shadowOpacity={0.12} />
      <Text x={-13} y={-13} width={26} height={26} text="↻" fontFamily="Arial" fontSize={21} align="center" verticalAlign="middle" fill="#765d42" listening={false} />
    </Group>}
    </>
  );
});
