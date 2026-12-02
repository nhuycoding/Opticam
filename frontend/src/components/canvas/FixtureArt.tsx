import { Circle, Ellipse, Group, Line, Rect } from 'react-konva';
import type { Obstacle } from '../../types';
import { analyzeObstacleCraved, type ItemShape } from '../../core/craved';
import { localFrontSide } from '../../core/footprint';
import type { Pt } from '../../core/geometry';

/** Simple crisp top-down motif for a single shelf item slot based on its CRAVED merchandise shape. */
export function ShelfItemGlyph({
  x, y, width, height, shape, color, accent,
}: {
  x: number; y: number; width: number; height: number; shape: ItemShape; color: string; accent: string;
}) {
  const cx = x + width / 2;
  const cy = y + height / 2;
  const r = Math.max(1.2, Math.min(width, height) * 0.36);

  if (shape === 'bottle') {
    return (
      <Group listening={false}>
        <Circle x={cx} y={cy} radius={r} fill={color} stroke="#636b5e" strokeWidth={0.5} />
        <Circle x={cx} y={cy} radius={Math.max(0.8, r * 0.42)} fill={accent} />
      </Group>
    );
  }
  if (shape === 'cosmetic') {
    return (
      <Group listening={false}>
        <Circle x={cx - width * 0.16} y={cy} radius={Math.max(1, r * 0.72)} fill={color} stroke="#7c5660" strokeWidth={0.45} />
        <Circle x={cx + width * 0.18} y={cy} radius={Math.max(0.9, r * 0.56)} fill={accent} stroke="#b69356" strokeWidth={0.45} />
      </Group>
    );
  }
  if (shape === 'can') {
    return (
      <Group listening={false}>
        <Circle x={cx} y={cy} radius={Math.max(1.4, r * 1.05)} fill={color} stroke="#6b7467" strokeWidth={0.6} />
        <Circle x={cx} y={cy} radius={Math.max(0.8, r * 0.65)} stroke="#f5f1e3" strokeWidth={0.6} />
      </Group>
    );
  }
  if (shape === 'card') {
    return (
      <Group listening={false}>
        <Rect x={x + 0.5} y={y + 0.5} width={Math.max(1, width - 1)} height={Math.max(1, height - 1)} cornerRadius={1} fill={color} stroke="#68787f" strokeWidth={0.45} />
        <Circle x={cx} y={y + Math.max(2, height * 0.25)} radius={Math.max(0.7, Math.min(width, height) * 0.12)} fill="#f8f6ee" />
      </Group>
    );
  }
  if (shape === 'pouch') {
    return (
      <Group listening={false}>
        <Rect x={x} y={y} width={Math.max(1, width)} height={Math.max(1, height)} cornerRadius={3} fill={color} stroke="#9c8b6d" strokeWidth={0.45} />
        <Line points={[x + 1.5, cy, x + width - 1.5, cy]} stroke={accent} strokeWidth={0.8} />
      </Group>
    );
  }
  // 'bulk' sacks / cartons / multi-packs
  return (
    <Group listening={false}>
      <Rect x={x} y={y} width={Math.max(1, width)} height={Math.max(1, height)} cornerRadius={2} fill={color} stroke="#848d7e" strokeWidth={0.55} />
      <Line points={[x + 2, y + 2, x + width - 2, y + height - 2]} stroke={accent} strokeWidth={0.7} opacity={0.75} />
      <Line points={[x + width - 2, y + 2, x + 2, y + height - 2]} stroke={accent} strokeWidth={0.7} opacity={0.75} />
    </Group>
  );
}

/** Top-view furniture details remain inside the obstacle's collision footprint. */
export function FixtureArt({ obstacle: o, width: w, height: h, ppm, roomW, roomH, floorPolygon, obstacles, stairDirection = 'up' }: {
  obstacle: Obstacle; width: number; height: number; ppm: number; roomW: number; roomH: number;
  floorPolygon?: Pt[]; obstacles?: Obstacle[]; stairDirection?: 'up' | 'down' | 'both';
}) {
  const vertical = h > w;
  const length = Math.max(w, h);
  const sections = Math.max(1, Math.min(12, Math.round(length / (ppm * .65))));
  const kind = o.fixture;
  const outline: Pt[] = floorPolygon ?? [[0, 0], [roomW, 0], [roomW, roomH], [0, roomH]];
  const front = localFrontSide(o, outline, obstacles);
  const cravedAnalysis = analyzeObstacleCraved(o);
  const goods = cravedAnalysis.tierAnalyses.flatMap((t) => t.goods);
  const stockColors = goods.length ? goods.map((g) => g.colors[0]) : ['#c8cdb3', '#dbccaa', '#b9c5a5'];
  const stockAccents = goods.length ? goods.map((g) => g.colors[1]) : ['#e2e5d4', '#ede4cb', '#d8e0c9'];
  const stockShapes: ItemShape[] = goods.length ? goods.map((g) => g.shape) : ['pouch'];

  if (kind === 'fridge' || kind === 'freezer') {
    const labelText = (o.label ?? '').toLowerCase();
    const isSlush = kind === 'freezer' && /frozen beverages|slush/.test(labelText);
    const isOpenChiller = kind === 'fridge' && /tủ mở|open|trái cây|salad|sushi|cơm nắm|dairy|hải sản/.test(labelText);
    const handleX = front === 'left' ? 8 : w - 8;
    const handleY = front === 'top' ? 8 : h - 8;

    if (isSlush) {
      const bowlColors = ['#d15555', '#4c99b8', '#e09a42'];
      const hoppers = Math.max(2, Math.min(3, Math.round(length / (ppm * 0.42))));
      return <Group listening={false}>
        <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#dde7e5" stroke="#5c7672" strokeWidth={1.1} cornerRadius={2} />
        {Array.from({ length: hoppers }, (_, i) => {
          const cx = vertical ? w / 2 : (i + 0.5) * w / hoppers;
          const cy = vertical ? (i + 0.5) * h / hoppers : h / 2;
          return <Circle key={i} x={cx} y={cy} radius={Math.max(3, Math.min(w, h) * 0.25)} fill={bowlColors[i % bowlColors.length]} stroke="#3b4844" strokeWidth={0.9} />;
        })}
      </Group>;
    }

    if (kind === 'freezer') {
      const brandTint = /walls/.test(labelText) ? '#c95c58' : /aice/.test(labelText) ? '#558ec0' : '#7a9c99';
      const iceColors = ['#e08976', '#f2cf78', '#78b8a8', '#d97fa2', '#f4efe2'];
      return <Group listening={false}>
        <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#e4eff0" stroke={brandTint} strokeWidth={1.6} cornerRadius={3} />
        <Rect x={4} y={4} width={Math.max(0, w - 8)} height={Math.max(0, h - 8)} fill="#eff7f8" stroke="#9db9bb" strokeWidth={0.7} cornerRadius={2} />
        {Array.from({ length: Math.max(2, sections * 2) }, (_, i) => {
          const span = (length - 8) / Math.max(2, sections * 2);
          const rx = vertical ? 6 : 5 + i * span;
          const ry = vertical ? 5 + i * span : 6;
          const rw = vertical ? Math.max(2, w - 12) : Math.max(2, span - 3);
          const rh = vertical ? Math.max(2, span - 3) : Math.max(2, h - 12);
          return <Rect key={i} x={rx} y={ry} width={rw} height={rh} fill={iceColors[i % iceColors.length]} cornerRadius={1.5} opacity={0.85} />;
        })}
      </Group>;
    }

    return <Group listening={false}>
      <Rect x={2} y={2} width={Math.max(0,w-4)} height={Math.max(0,h-4)} fill={isOpenChiller ? '#e2ede8' : '#dce9e5'} stroke={isOpenChiller ? '#64988d' : '#8ca9a3'} strokeWidth={isOpenChiller ? 1.2 : 0.8} cornerRadius={2} />
      {Array.from({length:sections},(_,i) => {
        const start = i * length / sections, end = (i+1) * length / sections;
        return <Group key={i}>
          <Rect x={vertical ? 5 : start+4} y={vertical ? start+4 : 5} width={vertical ? Math.max(0,w-10) : Math.max(0,end-start-8)} height={vertical ? Math.max(0,end-start-8) : Math.max(0,h-10)} fill="#edf5ee" stroke="#a4bdb2" strokeWidth={.6} cornerRadius={1}/>
          {!isOpenChiller && <Line points={vertical ? [handleX,start+9,handleX,end-9] : [start+9,handleY,end-9,handleY]} stroke="#718e82" strokeWidth={1.6}/>}
          {[0,1,2].map(j => <Circle key={j} x={vertical ? w/2 : start+(j+1)*(end-start)/4} y={vertical ? start+(j+1)*(end-start)/4 : h/2} radius={Math.min(3,Math.min(w,h)/8)} fill={stockColors[(i+j) % stockColors.length]} />)}
        </Group>;
      })}
    </Group>;
  }
  if (kind === 'locked-cabinet') {
    const lockX = (i: number, span: number) => (front === 'left' ? 5 : front === 'right' ? w - 5 : (i + 0.5) * span);
    const lockY = (i: number, span: number) => (front === 'top' ? 5 : front === 'bottom' ? h - 5 : (i + 0.5) * span);
    return <Group listening={false}>
      <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#e4eeef" stroke="#4f6e70" strokeWidth={1.3} cornerRadius={2} />
      <Rect x={4} y={4} width={Math.max(0, w - 8)} height={Math.max(0, h - 8)} fill="#f4f9f9" stroke="#8fb0b2" strokeWidth={0.7} dash={[4, 2]} cornerRadius={1} />
      {Array.from({ length: sections }, (_, i) => {
        const span = length / sections;
        const pad = 4;
        const cellW = vertical ? Math.max(2, w - 14) : Math.max(2, span - pad * 2);
        const cellH = vertical ? Math.max(2, span - pad * 2) : Math.max(2, h - 14);
        const cx = vertical ? 7 : i * span + pad;
        const cy = vertical ? i * span + pad : 7;
        const idx = i % stockColors.length;
        return <Group key={i}>
          {i > 0 && <Line points={vertical ? [4, i * span, w - 4, i * span] : [i * span, 4, i * span, h - 4]} stroke="#9db6b8" strokeWidth={0.6} />}
          <ShelfItemGlyph x={cx + 1} y={cy + 1} width={Math.max(2, cellW - 2)} height={Math.max(2, cellH - 2)} shape={stockShapes[idx % stockShapes.length]} color={stockColors[idx]} accent={stockAccents[idx % stockAccents.length]} />
          <Circle x={lockX(i, span)} y={lockY(i, span)} radius={2} fill="#b57d3b" stroke="#6c491f" strokeWidth={0.4} />
        </Group>;
      })}
    </Group>;
  }
  if (kind === 'promo-island') {
    const padX = Math.max(4, w * 0.14);
    const padY = Math.max(4, h * 0.14);
    const innerW = Math.max(4, w - padX * 2);
    const innerH = Math.max(4, h - padY * 2);
    const qW = Math.max(2, innerW / 2 - 2);
    const qH = Math.max(2, innerH / 2 - 2);
    return <Group listening={false}>
      <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#e8e1ce" stroke="#968b6f" strokeWidth={1.1} cornerRadius={5} />
      <Rect x={padX} y={padY} width={innerW} height={innerH} fill="#f8f4e8" stroke="#b3a684" strokeWidth={0.8} cornerRadius={3} />
      {qW >= 4 && qH >= 4
        ? [0, 1].flatMap((rx) => [0, 1].map((ry) => {
          const idx = (rx * 2 + ry) % stockColors.length;
          return <ShelfItemGlyph key={`${rx}_${ry}`} x={padX + 1.5 + rx * (innerW / 2)} y={padY + 1.5 + ry * (innerH / 2)} width={qW} height={qH} shape={stockShapes[idx % stockShapes.length]} color={stockColors[idx]} accent={stockAccents[idx % stockAccents.length]} />;
        }))
        : <ShelfItemGlyph x={padX + 2} y={padY + 2} width={Math.max(2, innerW - 4)} height={Math.max(2, innerH - 4)} shape={stockShapes[0]} color={stockColors[0]} accent={stockAccents[0]} />}
    </Group>;
  }
  if (kind === 'locker') {
    const cubbies = Math.max(2, Math.min(8, Math.round(length / (ppm * 0.35))));
    const latchX = (i: number, span: number) => (front === 'left' ? 6 : front === 'right' ? w - 6 : (i + 0.5) * span);
    const latchY = (i: number, span: number) => (front === 'top' ? 6 : front === 'bottom' ? h - 6 : (i + 0.5) * span);
    return <Group listening={false}>
      <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#d6dcd9" stroke="#6c7973" strokeWidth={1.1} cornerRadius={2} />
      {Array.from({ length: cubbies }, (_, i) => {
        const span = length / cubbies;
        const ventX = vertical ? 6 : i * span + span * 0.25;
        const ventY = vertical ? i * span + span * 0.35 : 6;
        return <Group key={i}>
          {i > 0 && <Line points={vertical ? [3, i * span, w - 3, i * span] : [i * span, 3, i * span, h - 3]} stroke="#83918b" strokeWidth={0.9} />}
          <Line points={vertical ? [ventX, ventY, Math.max(ventX + 2, w - 10), ventY] : [ventX, ventY, ventX + Math.max(2, span * 0.45), ventY]} stroke="#9aa7a1" strokeWidth={0.9} />
          <Circle x={latchX(i, span)} y={latchY(i, span)} radius={1.6} fill="#535e59" />
        </Group>;
      })}
    </Group>;
  }
  if (kind === 'chair') {
    const minS = Math.min(w, h);
    const isRound = Math.abs(w - h) <= 3 && w <= ppm * 0.44;
    if (isRound) {
      const r = Math.max(3, minS * 0.36);
      return <Group listening={false}>
        <Circle x={w / 2} y={h / 2} radius={r} fill="#e6dac0" stroke="#8e7b5b" strokeWidth={1.1} />
        <Circle x={w / 2} y={h / 2} radius={Math.max(1.5, r * 0.55)} fill="#efe6d2" stroke="#b5a281" strokeWidth={0.7} />
      </Group>;
    }
    const radius = Math.max(3, minS * 0.28);
    return <Group listening={false}>
      <Rect x={3} y={3} width={Math.max(0, w - 6)} height={Math.max(0, h - 6)} cornerRadius={radius} fill="#e7dcc4" stroke="#968364" strokeWidth={1.1} />
      <Rect x={4} y={3} width={Math.max(0, w - 8)} height={Math.max(3, Math.min(6, h * 0.24))} cornerRadius={2} fill="#9e8863" />
    </Group>;
  }
  if (kind === 'atm') {
    const padX = Math.max(4, w * 0.16);
    const topFront = front === 'top';
    return <Group listening={false}>
      <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#cbd7d6" stroke="#4d6765" strokeWidth={1.3} cornerRadius={3} />
      <Rect x={padX} y={topFront ? Math.max(6, h * 0.5) : Math.max(4, h * 0.15)} width={Math.max(4, w - padX * 2)} height={Math.max(4, h * 0.34)} fill="#7ec2bb" stroke="#3f6662" strokeWidth={0.9} cornerRadius={1.5} />
      <Rect x={padX + 2} y={topFront ? Math.max(4, h * 0.24) : Math.max(6, h * 0.55)} width={Math.max(4, (w - padX * 2) * 0.58)} height={Math.max(3, h * 0.2)} fill="#7d8d8b" cornerRadius={1} />
      <Rect x={Math.max(padX + 2, w - padX - 8)} y={topFront ? Math.max(4, h * 0.24) : Math.max(6, h * 0.55)} width={Math.max(3, (w - padX * 2) * 0.26)} height={Math.max(2, h * 0.12)} fill="#526966" cornerRadius={1} />
      <Line points={front === 'left' ? [5, padX, 5, h - padX] : front === 'right' ? [w - 5, padX, w - 5, h - padX] : [padX + 2, topFront ? 5 : h - 5, w - padX - 2, topFront ? 5 : h - 5]} stroke="#3b4d4a" strokeWidth={1.6} />
    </Group>;
  }
  if (kind === 'basket-stand') {
    const insetX = Math.max(4, w * 0.2);
    const insetY = Math.max(4, h * 0.2);
    return <Group listening={false}>
      <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#e3e7de" stroke="#6f7d6c" strokeWidth={1.1} cornerRadius={4} />
      <Rect x={insetX} y={insetY} width={Math.max(3, w - insetX * 2)} height={Math.max(3, h - insetY * 2)} fill="#f3f5ef" stroke="#8b9986" strokeWidth={0.9} dash={[3, 2]} cornerRadius={2} />
      <Line points={[insetX + 2, h * 0.5, w - insetX - 2, h * 0.5]} stroke="#5a6757" strokeWidth={1.5} />
      {[[4, 4], [w - 4, 4], [4, h - 4], [w - 4, h - 4]].map(([cx, cy], idx) => (
        <Circle key={idx} x={cx} y={cy} radius={1.4} fill="#5c685a" />
      ))}
    </Group>;
  }
  if (kind === 'bakery-case') {
    return <Group listening={false}>
      <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#f0e2c8" stroke="#a67c46" strokeWidth={1.2} cornerRadius={3} />
      <Rect x={3} y={3} width={Math.max(0, w - 6)} height={Math.max(0, h - 6)} fill="transparent" stroke="#dfbe88" strokeWidth={0.7} cornerRadius={2} />
      {Array.from({ length: sections }, (_, i) => {
        const span = length / sections;
        const bx = vertical ? 5 : i * span + 4;
        const by = vertical ? i * span + 4 : 5;
        const bw = vertical ? Math.max(2, w - 10) : Math.max(2, span - 8);
        const bh = vertical ? Math.max(2, span - 8) : Math.max(2, h - 10);
        const pr = Math.max(1.5, Math.min(4.2, Math.min(bw, bh) * 0.24));
        return <Group key={i}>
          <Rect x={bx} y={by} width={bw} height={bh} fill="#fcf4e1" stroke="#cfa56a" strokeWidth={0.7} cornerRadius={2} />
          <Circle x={bx + bw * 0.35} y={by + bh * 0.5} radius={pr} fill="#d79642" stroke="#9e6727" strokeWidth={0.4} />
          {Math.max(bw, bh) > pr * 4.6 && (
            <Circle x={vertical ? bx + bw * 0.68 : bx + bw * 0.7} y={vertical ? by + bh * 0.52 : by + bh * 0.48} radius={Math.max(1.2, pr * 0.85)} fill="#e4b363" stroke="#9e6727" strokeWidth={0.4} />
          )}
        </Group>;
      })}
    </Group>;
  }
  if (kind === 'snack-bar') {
    const labelText = (o.label ?? '').toLowerCase();
    const innerPad = 4;
    const span = length / sections;
    if (o.w <= 0.42 || o.h <= 0.42 || /ngồi áp tường/.test(labelText)) {
      return <Group listening={false}>
        <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#d8c6a2" stroke="#8f7854" strokeWidth={1} cornerRadius={2} />
        {[0.25, 0.5, 0.75].map((t, bi) => (
          <Circle key={bi} x={vertical ? w / 2 : w * t} y={vertical ? h * t : h / 2} radius={2} fill="#4b5752" />
        ))}
      </Group>;
    }
    if (/fountain|slush/.test(labelText)) {
      const valves = Math.max(4, Math.min(6, sections * 2));
      return <Group listening={false}>
        <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#e2d9c5" stroke="#6c7c76" strokeWidth={1} cornerRadius={2} />
        <Rect x={4} y={4} width={Math.max(0, w - 8)} height={Math.max(0, h - 8)} fill="#495753" cornerRadius={1.5} />
        {Array.from({ length: valves }, (_, vi) => (
          <Circle key={vi} x={vertical ? w / 2 : (vi + 0.5) * w / valves} y={vertical ? (vi + 0.5) * h / valves : h / 2} radius={Math.max(1.5, Math.min(3.5, Math.min(w, h) * 0.14))} fill="#86cfc6" />
        ))}
      </Group>;
    }
    if (/roller grill|hot dog|nacho/.test(labelText)) {
      return <Group listening={false}>
        <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#e5d7bd" stroke="#937d59" strokeWidth={1} cornerRadius={2} />
        <Rect x={4} y={4} width={Math.max(0, (vertical ? w : w * 0.58) - 6)} height={Math.max(0, (vertical ? h * 0.58 : h) - 6)} fill="#bcc5c0" stroke="#78847f" strokeWidth={0.8} cornerRadius={1.5} />
        {[0.3, 0.5, 0.7].map((t, ri) => (
          <Line key={ri} points={vertical ? [6, h * t * 0.56, w - 6, h * t * 0.56] : [6, h * t, w * 0.54, h * t]} stroke="#c9653c" strokeWidth={1.6} />
        ))}
        <Circle x={vertical ? w * 0.35 : w * 0.78} y={vertical ? h * 0.78 : h * 0.35} radius={Math.max(2, Math.min(w, h) * 0.12)} fill="#e3b046" />
        <Circle x={vertical ? w * 0.65 : w * 0.78} y={vertical ? h * 0.78 : h * 0.65} radius={Math.max(2, Math.min(w, h) * 0.12)} fill="#c95242" />
      </Group>;
    }
    if (/nước sôi|lò vi sóng|trạm nước/.test(labelText)) {
      return <Group listening={false}>
        <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#e5d7bd" stroke="#937d59" strokeWidth={1} cornerRadius={2} />
        <Rect x={4} y={4} width={Math.max(0, (vertical ? w - 8 : w * 0.42))} height={Math.max(0, (vertical ? h * 0.42 : h - 8))} fill="#b5c0bc" stroke="#6f7b77" strokeWidth={0.8} cornerRadius={2} />
        <Rect x={vertical ? 4 : w * 0.52} y={vertical ? h * 0.52 : 4} width={Math.max(0, (vertical ? w - 8 : w * 0.42))} height={Math.max(0, (vertical ? h * 0.42 : h - 8))} fill="#47534f" stroke="#f0c86d" strokeWidth={0.8} cornerRadius={2} />
      </Group>;
    }
    return <Group listening={false}>
      <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#e5d7bd" stroke="#937d59" strokeWidth={1} cornerRadius={2} />
      <Rect x={innerPad} y={innerPad} width={Math.max(0, w - innerPad * 2)} height={Math.max(0, h - innerPad * 2)} fill="#eee4cf" stroke="#bfad8c" strokeWidth={0.6} cornerRadius={1.5} />
      {Array.from({ length: sections }, (_, i) => {
        const bx = vertical ? innerPad + 2 : i * span + innerPad;
        const by = vertical ? i * span + innerPad : innerPad + 2;
        const bw = vertical ? Math.max(3, w - (innerPad + 2) * 2) : Math.max(3, span - innerPad * 1.4);
        const bh = vertical ? Math.max(3, span - innerPad * 1.4) : Math.max(3, h - (innerPad + 2) * 2);
        const cx = bx + bw / 2;
        const cy = by + bh / 2;
        const unitR = Math.max(1.5, Math.min(5.2, Math.min(bw, bh) * 0.32));
        if (i % 3 === 0) {
          const ew = Math.max(3, bw * 0.68);
          const eh = Math.max(3, bh * 0.68);
          return <Group key={i}>
            <Rect x={cx - ew / 2} y={cy - eh / 2} width={ew} height={eh} fill="#5c6c63" stroke="#f6f2e4" strokeWidth={0.7} cornerRadius={2} />
            <Circle x={cx} y={cy} radius={Math.max(1.2, Math.min(ew, eh) * 0.24)} fill="#d6c6a5" />
          </Group>;
        }
        if (i % 3 === 1) {
          const tw = Math.max(3, bw * 0.72);
          const th = Math.max(3, bh * 0.64);
          return <Group key={i}>
            <Rect x={cx - tw / 2} y={cy - th / 2} width={tw} height={th} fill="#d68c65" stroke="#8f5438" strokeWidth={0.7} cornerRadius={1.5} />
            <Line points={[cx - tw * 0.3, cy, cx + tw * 0.3, cy]} stroke="#f6ebd8" strokeWidth={0.8} />
          </Group>;
        }
        return <Group key={i}>
          <Circle x={cx} y={cy} radius={unitR} fill="#b96d54" stroke="#f6f2e4" strokeWidth={0.8} />
          <Circle x={cx} y={cy} radius={Math.max(0.9, unitR * 0.45)} fill="#f3dfc4" />
        </Group>;
      })}
    </Group>;
  }
  if (kind === 'seating') {
    const isBench = o.elev <= 0.56 || /ghế chờ|waiting|bench/i.test(o.label ?? '');
    const isRoundTable = !isBench && Math.min(o.w, o.h) >= 0.72 && Math.abs(o.w - o.h) <= 0.16 && /tròn|round/i.test(o.label ?? '');
    if (isBench) {
      const backSize = Math.max(3, Math.min(7, (vertical ? w : h) * 0.22));
      return <Group listening={false}>
        <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#95ab9d" stroke="#5b7265" strokeWidth={1} cornerRadius={3} />
        <Rect
          x={front === 'left' ? w - backSize - 2 : 3}
          y={front === 'top' ? h - backSize - 2 : 3}
          width={front === 'left' || front === 'right' ? backSize : Math.max(0, w - 6)}
          height={front === 'top' || front === 'bottom' ? backSize : Math.max(0, h - 6)}
          fill="#5c7265" cornerRadius={2}
        />
      </Group>;
    }
    if (isRoundTable) {
      const r = Math.min(w, h) * 0.42;
      return <Group listening={false}>
        <Circle x={w / 2} y={h / 2} radius={r} fill="#d6c49e" stroke="#968364" strokeWidth={1.1} />
      </Group>;
    }
    return <Group listening={false}>
      <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#d6c49e" stroke="#968364" strokeWidth={1} cornerRadius={2} />
    </Group>;
  }
  if (kind === 'food-counter') {
    const labelText = (o.label ?? '').toLowerCase();
    if (/toilet/.test(labelText)) {
      return <Group listening={false}>
        <Rect x={w * 0.12} y={front === 'top' ? h * 0.62 : 2} width={w * 0.76} height={Math.max(4, h * 0.34)} fill="#eef0ea" stroke="#8d9691" strokeWidth={1} cornerRadius={2} />
        <Ellipse x={w / 2} y={front === 'top' ? h * 0.34 : h * 0.64} radiusX={Math.max(3, w * 0.34)} radiusY={Math.max(3, h * 0.28)} fill="#ffffff" stroke="#7d8782" strokeWidth={1} />
        <Ellipse x={w / 2} y={front === 'top' ? h * 0.34 : h * 0.64} radiusX={Math.max(2, w * 0.2)} radiusY={Math.max(2, h * 0.16)} fill="#e2e8e6" />
      </Group>;
    }
    if (/sink|bồn rửa wc/.test(labelText)) {
      return <Group listening={false}>
        <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#eef1ec" stroke="#8b9690" strokeWidth={1} cornerRadius={3} />
        <Ellipse x={w / 2} y={h / 2} radiusX={Math.max(3, w * 0.3)} radiusY={Math.max(3, h * 0.28)} fill="#ffffff" stroke="#a4b0ab" strokeWidth={0.9} />
        <Circle x={front === 'left' ? w - 6 : front === 'right' ? 6 : w / 2} y={front === 'top' ? h - 6 : front === 'bottom' ? 6 : h / 2} radius={2} fill="#7e8c87" />
      </Group>;
    }
    if (/deli|sandwich/.test(labelText)) {
      const pans = Math.max(2, sections);
      const span = length / pans;
      const panColors = ['#9cb878', '#d99e5b', '#cf6b5a', '#e3c76b'];
      return <Group listening={false}>
        <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#ddcfb2" stroke="#899891" strokeWidth={1} cornerRadius={2} />
        {Array.from({ length: pans }, (_, i) => (
          <Rect key={i} x={vertical ? 6 : i * span + 5} y={vertical ? i * span + 5 : 6} width={vertical ? Math.max(0, w - 12) : Math.max(0, span - 10)} height={vertical ? Math.max(0, span - 10) : Math.max(0, h - 12)} fill={panColors[i % panColors.length]} stroke="#b8c4be" strokeWidth={1} cornerRadius={2} />
        ))}
      </Group>;
    }
    const span = length / sections;
    return <Group listening={false}>
      <Rect x={3} y={3} width={Math.max(0, w - 6)} height={Math.max(0, h - 6)} fill="#cfd7d2" stroke="#8d9992" strokeWidth={0.9} cornerRadius={2} />
      {Array.from({ length: sections }, (_, i) => (
        <Rect key={i} x={vertical ? 6 : i * span + 5} y={vertical ? i * span + 5 : 6} width={vertical ? Math.max(0, w - 12) : Math.max(0, span - 10)} height={vertical ? Math.max(0, span - 10) : Math.max(0, h - 12)} fill={i % 2 ? '#d4b384' : '#96aba1'} cornerRadius={2} stroke="#f4f0e2" strokeWidth={0.9} />
      ))}
    </Group>;
  }
  if (kind === 'checkout-rack') {
    const rackSections = Math.max(2, sections * 2);
    const span = length / rackSections;
    return <Group listening={false}>
      <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#f7f0df" stroke="#9b8a6c" strokeWidth={1} cornerRadius={2} />
      <Rect
        x={front === 'left' ? w - 6 : 3}
        y={front === 'top' ? h - 6 : 3}
        width={vertical ? 3 : Math.max(0, w - 6)}
        height={vertical ? Math.max(0, h - 6) : 3}
        fill="#7e6f56"
      />
      {Array.from({ length: rackSections }, (_, i) => {
        const idx = i % stockColors.length;
        const rx = vertical ? (front === 'left' ? 4 : 8) : i * span + 3;
        const ry = vertical ? i * span + 3 : (front === 'top' ? 4 : 8);
        const rw = vertical ? Math.max(2, w - 12) : Math.max(2, span - 6);
        const rh = vertical ? Math.max(2, span - 6) : Math.max(2, h - 13);
        return <ShelfItemGlyph key={i} x={rx} y={ry} width={rw} height={rh} shape={stockShapes[idx % stockShapes.length]} color={stockColors[idx]} accent={stockAccents[idx % stockAccents.length]} />;
      })}
    </Group>;
  }
  if (kind === 'endcap') {
    const capSlots = Math.max(1, Math.min(4, sections + 1));
    const span = length / capSlots;
    return <Group listening={false}>
      <Rect x={2} y={2} width={Math.max(0, w - 4)} height={Math.max(0, h - 4)} fill="#ece9d7" stroke="#7c8b6d" strokeWidth={1.1} cornerRadius={3} />
      <Rect
        x={front === 'left' ? w - 6 : 2}
        y={front === 'top' ? h - 6 : 2}
        width={vertical ? 4 : Math.max(0, w - 4)}
        height={vertical ? Math.max(0, h - 4) : 4}
        fill="#6e7f5f" cornerRadius={1}
      />
      {Array.from({ length: capSlots }, (_, i) => {
        const idx = i % stockColors.length;
        return <ShelfItemGlyph key={i}
          x={vertical ? (front === 'left' ? 5 : 8) : i * span + 3}
          y={vertical ? i * span + 3 : (front === 'top' ? 5 : 7)}
          width={vertical ? Math.max(2, w - 14) : Math.max(2, span - 6)}
          height={vertical ? Math.max(2, span - 6) : Math.max(2, h - 14)}
          shape={stockShapes[idx % stockShapes.length]}
          color={stockColors[idx]}
          accent={stockAccents[idx % stockAccents.length]}
        />;
      })}
    </Group>;
  }
  if (kind === 'stairs') {
    const steps = Math.max(5, Math.min(12, Math.round(length / (ppm * 0.25))));
    const pad = 2;
    const innerW = Math.max(2, w - pad * 2);
    const innerH = Math.max(2, h - pad * 2);
    const makeArrow = (cx: number, cy: number, span: number, flip: boolean) => {
      if (vertical) {
        const half = Math.max(4, span * 0.42);
        const y0 = flip ? cy - half : cy + half;
        const y1 = flip ? cy + half : cy - half;
        const dy = flip ? -6 : 6;
        return {
          pts: [cx, y0, cx, y1],
          head: [cx - 4, y1 + dy, cx, y1, cx + 4, y1 + dy],
        };
      }
      const half = Math.max(4, span * 0.42);
      const x0 = flip ? cx + half : cx - half;
      const x1 = flip ? cx - half : cx + half;
      const dx = flip ? 6 : -6;
      return {
        pts: [x0, cy, x1, cy],
        head: [x1 + dx, cy - 4, x1, cy, x1 + dx, cy + 4],
      };
    };
    const isDown = stairDirection === 'down';
    const isBoth = stairDirection === 'both';
    const arrows = isBoth
      ? vertical
        ? [makeArrow(w * 0.3, h / 2, innerH, true), makeArrow(w * 0.7, h / 2, innerH, false)]
        : [makeArrow(w / 2, h * 0.3, innerW, true), makeArrow(w / 2, h * 0.7, innerW, false)]
      : [makeArrow(w / 2, h / 2, vertical ? innerH : innerW, isDown)];
    return (
      <Group listening={false}>
        <Rect x={pad} y={pad} width={innerW} height={innerH} fill={isDown ? '#dad4c3' : '#e6e1d3'} stroke="#6d7263" strokeWidth={1.2} cornerRadius={2} />
        {Array.from({ length: steps - 1 }, (_, i) => {
          const t = (i + 1) / steps;
          return vertical
            ? <Line key={i} points={[pad + 1, pad + t * innerH, w - pad - 1, pad + t * innerH]} stroke="#8c9082" strokeWidth={0.9} />
            : <Line key={i} points={[pad + t * innerW, pad + 1, pad + t * innerW, h - pad - 1]} stroke="#8c9082" strokeWidth={0.9} />;
        })}
        {isBoth && (vertical
          ? <Line points={[w / 2, pad + 1, w / 2, h - pad - 1]} stroke="#6b6859" strokeWidth={1.4} />
          : <Line points={[pad + 1, h / 2, w - pad - 1, h / 2]} stroke="#6b6859" strokeWidth={1.4} />
        )}
        {arrows.map((a, idx) => (
          <Group key={idx}>
            <Line points={a.pts} stroke="#5e4b35" strokeWidth={1.3} opacity={0.82} />
            <Line points={a.head} stroke="#5e4b35" strokeWidth={1.3} lineCap="round" lineJoin="round" opacity={0.88} />
          </Group>
        ))}
      </Group>
    );
  }
  if (kind === 'partition' || kind === 'column') {
    const isWall = kind === 'partition' && length > Math.min(w, h) * 2;
    return (
      <Group listening={false}>
        <Rect x={1} y={1} width={Math.max(0, w - 2)} height={Math.max(0, h - 2)} fill="#bfc4b4" stroke="#647156" strokeWidth={1.1} />
        {isWall && Array.from({ length: Math.max(2, Math.floor(length / 10)) }, (_, i) => {
          const offset = i * 10 + 3;
          return vertical
            ? <Line key={i} points={[2, offset, Math.max(2, w - 2), offset + 5]} stroke="#7a856d" strokeWidth={0.6} opacity={0.55} />
            : <Line key={i} points={[offset, 2, offset + 5, Math.max(2, h - 2)]} stroke="#7a856d" strokeWidth={0.6} opacity={0.55} />;
        })}
      </Group>
    );
  }
  // Remaining one-sided shelves (wall-shelf, fallback) have a rear panel on the wall side and a front bank of products.
  return <Group listening={false}>
    <Rect x={3} y={3} width={Math.max(0,w-6)} height={Math.max(0,h-6)} fill="#f0eedf" stroke="#b4bca4" strokeWidth={.6}/>
    <Rect x={front === 'left' ? w - 6 : 2} y={front === 'top' ? h - 6 : 2} width={vertical ? 4 : Math.max(0,w-4)} height={vertical ? Math.max(0,h-4) : 4} fill="#899678"/>
    {Array.from({length:sections},(_,i) => <Group key={i}>
      {[0,1,2].map(j => {
        const idx = (i + j) % stockColors.length;
        return <ShelfItemGlyph key={j}
          x={vertical ? (front === 'left' ? 5 : 8) : (i+j/3)*w/sections+4}
          y={vertical ? (i+j/3)*h/sections+4 : (front === 'top' ? 5 : 8)}
          width={vertical ? Math.max(0,w-14) : Math.max(0,w/sections/3-5)}
          height={vertical ? Math.max(0,h/sections/3-5) : Math.max(0,h-14)}
          shape={stockShapes[idx % stockShapes.length]}
          color={stockColors[idx]}
          accent={stockAccents[idx % stockAccents.length]}
        />;
      })}
      <Line points={vertical ? [4,(i+1)*h/sections,w-4,(i+1)*h/sections] : [(i+1)*w/sections,4,(i+1)*w/sections,h-4]} stroke="#a3ae91" strokeWidth={.8}/>
    </Group>)}
  </Group>;
}
