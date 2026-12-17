import { describe, expect, it, vi } from 'vitest';
import type { Layout } from '../types';
import {
  exportBlackWhiteFloorplanPng,
  resolveCameraModelLabel,
  sanitizeExportFilename,
} from './floorplanExport';

describe('floorplanExport (B&W CAD)', () => {
  it('resolves explicit camera models and falls back cleanly by resolution & mount', () => {
    expect(
      resolveCameraModelLabel({
        id: 'CAM-01', x: 1, y: 1, pan: 0, fov: 90, res: 2560, range: 8, height: 3,
        model: 'Hikvision DS-2CD2143G2-I',
      }),
    ).toBe('Hikvision DS-2CD2143G2-I');

    expect(
      resolveCameraModelLabel({
        id: 'CAM-02', x: 5, y: 5, pan: 0, fov: 95, res: 2560, range: 7, height: 3.2,
        mount: 'ceiling',
      }),
    ).toBe('Dome IP 4MP (Trần)');

    expect(
      resolveCameraModelLabel({
        id: 'CAM-03', x: 2, y: 0, pan: 90, fov: 90, res: 3840, range: 10, height: 3,
        mount: 'wall',
      }),
    ).toBe('Dome IP 8MP');
  });

  it('sanitizes Vietnamese store names into clean export filenames', () => {
    expect(sanitizeExportFilename('Cửa hàng tiện lợi 24/7')).toBe('cua_hang_tien_loi_24_7_floorplan_bw.png');
    expect(sanitizeExportFilename('')).toBe('opticam_floorplan_bw.png');
  });

  it('renders B&W architectural plan with walls, windows, fixtures, and camera models', async () => {
    const drawnTexts: string[] = [];
    const fakeCtx = {
      scale: vi.fn(),
      save: vi.fn(),
      restore: vi.fn(),
      translate: vi.fn(),
      rotate: vi.fn(),
      beginPath: vi.fn(),
      closePath: vi.fn(),
      moveTo: vi.fn(),
      lineTo: vi.fn(),
      arc: vi.fn(),
      rect: vi.fn(),
      clip: vi.fn(),
      fill: vi.fn(),
      stroke: vi.fn(),
      fillRect: vi.fn(),
      strokeRect: vi.fn(),
      setLineDash: vi.fn(),
      measureText: (t: string) => ({ width: t.length * 6 }),
      fillText: (t: string) => { drawnTexts.push(String(t)); },
      fillStyle: '',
      strokeStyle: '',
      lineWidth: 1,
      lineJoin: 'miter',
      lineCap: 'butt',
      font: '',
      textAlign: 'left',
      textBaseline: 'top',
    } as unknown as CanvasRenderingContext2D;

    const fakeBlob = new Blob(['png-bytes'], { type: 'image/png' });
    vi.stubGlobal('document', {
      createElement: (tag: string) => {
        if (tag === 'canvas') {
          return {
            width: 0,
            height: 0,
            getContext: () => fakeCtx,
            toBlob: (cb: (b: Blob | null) => void) => cb(fakeBlob),
          };
        }
        return {};
      },
    });

    const layout: Layout = {
      version: '1.0',
      name: 'Mini Mart L-Shape',
      widthM: 12,
      heightM: 10,
      gridM: 0.5,
      pixelsPerMeter: 50,
      targetHeight: 1.6,
      risk: {},
      riskStrokes: [],
      floorPolygon: [[0, 0], [8, 0], [8, 4], [12, 4], [12, 10], [0, 10]],
      rooms: [
        { id: 'R1', name: 'Main Sales Area', polygon: [[0, 0], [8, 0], [8, 10], [0, 10]], monitor: true },
      ],
      windows: [
        { id: 'W1', x1: 2, y1: 10, x2: 6, y2: 10, sillM: 0.5, heightM: 2.0 },
      ],
      obstacles: [
        { id: 'O1', type: 'shelf', label: 'Instant Noodles', x: 3, y: 3, w: 3, h: 0.9, elev: 1.5, angle: 0, fixture: 'gondola' },
        { id: 'O2', type: 'pos', label: 'Cashier Counter', x: 1, y: 7.5, w: 2.4, h: 0.8, elev: 1.0, angle: 0 },
        { id: 'O3', type: 'entrance', label: 'Main Door', x: 6.5, y: 9.9, w: 1.8, h: 0.2, elev: 2.2, angle: 0 },
        { id: 'O4', type: 'shelf', label: 'Wall', x: 2.5, y: 0, w: 0.16, h: 2.5, elev: 3.0, angle: 0, fixture: 'partition' },
      ],
      cameras: [
        { id: 'CAM-01', x: 0.2, y: 9.8, pan: 330, fov: 90, res: 2560, range: 10, height: 3, mount: 'wall', model: 'OptiCam Bullet 4MP', target: 'Quầy thu ngân' },
        { id: 'CAM-02', x: 5.5, y: 5.0, pan: 0, fov: 95, res: 3840, range: 8, height: 3.4, mount: 'ceiling', model: 'OptiCam Dome 8MP' },
      ],
    };

    try {
      const blob = await exportBlackWhiteFloorplanPng(layout);
      expect(blob).toBe(fakeBlob);
      expect(drawnTexts.some((t) => t.includes('OptiCam Bullet 4MP'))).toBe(true);
      expect(drawnTexts.some((t) => t.includes('OptiCam Dome 8MP'))).toBe(true);
      expect(drawnTexts.some((t) => t.includes('12.00 m'))).toBe(true);
      expect(drawnTexts.some((t) => t.includes('10.00 m'))).toBe(true);
      expect(drawnTexts.some((t) => t.includes('Main Sales Area'))).toBe(true);
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
