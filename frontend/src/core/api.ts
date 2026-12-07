import { pointInFloor } from './footprint';
import type { Camera, Layout, Zone } from '../types';
import { normalizeCameras } from './io';
import { solveLocally } from './localSolver';
import type { OptimizationDiagnostics, OptTraceStep } from './optimizer';

/**
 * ĐIỂM DUY NHẤT cần sửa khi chốt schema với Gia Bảo (xem docs/API_CONTRACT.md):
 *   toApiPayload()     — Canvas → Backend (toạ độ vật cản + ma trận rủi ro)
 *   fromApiResponse()  — Backend → Canvas (danh sách camera gợi ý)
 */
export function toApiPayload(l: Layout, zones: Zone[], cameraBudgetK: number, cameraProfiles?: Camera[]) {
  const cols = Math.round(l.widthM / l.gridM), rows = Math.round(l.heightM / l.gridM);
  const riskMatrix = Array.from({ length: rows }, (_, r) => zones.slice(r * cols, (r + 1) * cols).map((z) => z.w));
  const blockedMatrix = Array.from({ length: rows }, (_, r) => zones.slice(r * cols, (r + 1) * cols).map((z) => (z.solid ? 1 : 0)));
  return {
    cameraBudgetK,
    cameraProfiles: cameraProfiles?.map(({ fov, res, range, height, model, tilt, vfov, ceilingDrop }) => ({ fov, res, range, height, model, tilt, vfov, ceilingDrop })),
    layout: { version: l.version, name: l.name, widthM: l.widthM, heightM: l.heightM, gridM: l.gridM, targetHeight: l.targetHeight, ceilingHeight: l.ceilingHeight, optimization: l.optimization, floorPolygon: l.floorPolygon, ...(l.rooms?.length ? { rooms: l.rooms } : {}), obstacles: l.obstacles },
    grid: { rows, cols, cellSizeM: l.gridM },
    riskMatrix,      // [row][col] ∈ [1, 5], continuous weights including manual strokes
    blockedMatrix    // [row][col] ∈ {0, 1}     (1 = ô bị kệ/POS chiếm)
  };
}

export function fromApiResponse(json: any, l: Layout): Camera[] {
  const list = json?.cameras ?? json?.data?.cameras;
  const cams = normalizeCameras(list, l.widthM, l.heightM, l);
  if (l.floorPolygon && cams.some(camera => !pointInFloor([camera.x, camera.y], l.floorPolygon!))) throw new Error('Camera nằm ngoài đường bao.');
  if (!cams.length) throw new Error('Backend không trả về camera nào.');
  return cams;
}

function readDiagnostics(value: any): OptimizationDiagnostics | undefined {
  if (!value || !['greedy', 'hybrid', 'kpi_hybrid'].includes(value.algorithm)) return;
  const keys = ['greedyScore', 'finalScore', 'iterations', 'candidateCount', 'ms'] as const;
  if (!keys.every(key => typeof value[key] === 'number' && Number.isFinite(value[key]) && value[key] >= 0)) return;
  if (!Number.isInteger(value.iterations) || !Number.isInteger(value.candidateCount)) return;
  if (value.greedyScore > 0 && value.finalScore <= 0) return;
  if (value.algorithm !== 'kpi_hybrid' && value.finalScore < value.greedyScore - 1e-6) return;
  if (value.algorithm === 'greedy' && Math.abs(value.finalScore - value.greedyScore) > 1e-6) return;
  return { algorithm: value.algorithm, greedyScore: value.greedyScore, finalScore: value.finalScore,
    iterations: value.iterations, candidateCount: value.candidateCount, ms: value.ms };
}

/** POST /api/v1/optimize; timeout/error falls back to the same bounded solver in a Worker. */
export async function requestOptimize(
  l: Layout,
  zones: Zone[],
  K = 3,
  cameraProfiles?: Camera[],
  signal?: AbortSignal,
  options?: { recordTrace?: boolean; onStep?: (step: OptTraceStep) => void }
): Promise<{ cameras: Camera[]; source: 'api' | 'client'; diagnostics?: OptimizationDiagnostics; trace?: OptTraceStep[] }> {
  if (signal?.aborted) throw new DOMException('Đã hủy tối ưu.', 'AbortError');
  const isLargeSolve = K >= 16 || l.widthM * l.heightM >= 400 || zones.length > 1600;
  if (!isLargeSolve && !options?.recordTrace) {
    const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 15000);
    const abort = () => ctl.abort();
    signal?.addEventListener('abort', abort, { once: true });
    try {
      const res = await fetch('/api/v1/optimize', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: ctl.signal,
        body: JSON.stringify(toApiPayload(l, zones, K, cameraProfiles))
      });
      if (res.ok) {
        const json = await res.json();
        const cameras = fromApiResponse(json, l);
        if (cameras.length > K) throw new Error('Backend trả quá ngân sách camera.');
        const diagnostics = readDiagnostics(json.diagnostics);
        if (!diagnostics || diagnostics.algorithm !== (l.optimization?.algorithm ?? 'kpi_hybrid') || diagnostics.candidateCount < cameras.length) throw new Error('Backend cần cập nhật bộ tối ưu camera trần.');
        const mounts = l.optimization?.mounts ?? 'mixed';
        if (mounts !== 'mixed' && cameras.some(camera => (camera.mount ?? 'wall') !== mounts)) throw new Error('Backend trả sai kiểu lắp camera.');
        return { cameras, source: 'api', diagnostics };
      }
    } catch { /* Backend unavailable or invalid response. */ } finally {
      clearTimeout(timer);
      signal?.removeEventListener('abort', abort);
    }
  }
  const result = await solveLocally(
    { layout: l, zones, count: K, profiles: cameraProfiles ?? [], mode: 'positions', recordTrace: options?.recordTrace },
    signal,
    undefined,
    options?.onStep
  );
  return { cameras: result.cameras, source: 'client', diagnostics: result.diagnostics, ...(result.trace ? { trace: result.trace } : {}) };
}

export interface ImportedLayoutResponse {
  layout: Layout;
  meta: {
    mode: string;
    confidence: number;
    warnings: string[];
    underlayDataUrl?: string;
  };
}

export interface ImportProgressEvent {
  stage: string;
  pct: number;
  message: string;
}

export interface BlueprintPreviewResponse {
  pageCount: number;
  recommendedPage: number;
  pageIndex: number;
  widthPx: number;
  heightPx: number;
  previewDataUrl: string;
  format: 'pdf' | 'raster' | 'svg' | 'dxf';
}

async function postImportForm(endpoint: string, formData: FormData, timeoutMs: number, signal?: AbortSignal): Promise<ImportedLayoutResponse> {
  if (signal?.aborted) throw new DOMException('Đã hủy nhập dữ liệu.', 'AbortError');
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(new Error(`Quá thời gian xử lý (${Math.round(timeoutMs / 1000)} giây). Vui lòng thử lại.`)), timeoutMs);
  const abort = () => ctl.abort(signal?.reason ?? new DOMException('Đã hủy nhập dữ liệu.', 'AbortError'));
  signal?.addEventListener('abort', abort, { once: true });
  try {
    const res = await fetch(endpoint, { method: 'POST', body: formData, signal: ctl.signal });
    const body = await res.json().catch(() => null);
    if (!res.ok) {
      throw new Error(body?.detail || `Lỗi máy chủ (${res.status}).`);
    }
    if (!body?.layout) throw new Error('Phản hồi máy chủ không chứa layout hợp lệ.');
    return body as ImportedLayoutResponse;
  } catch (err: any) {
    if (err instanceof Error && err.message && !err.message.includes('aborted')) throw err;
    throw new Error(ctl.signal.reason instanceof Error ? ctl.signal.reason.message : 'Kết nối tới máy chủ bị ngắt hoặc quá thời gian.');
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', abort);
  }
}

export async function importBlueprintStream(
  formData: FormData,
  onProgress?: (ev: ImportProgressEvent) => void,
  signal?: AbortSignal
): Promise<ImportedLayoutResponse> {
  if (signal?.aborted) throw new DOMException('Đã hủy nhập dữ liệu.', 'AbortError');
  const timeoutMs = 240000;
  const ctl = new AbortController();
  let timer = setTimeout(() => ctl.abort(new Error('Quá thời gian phân tích bản vẽ (240 giây). Vui lòng thử lại.')), timeoutMs);
  const resetTimer = () => {
    clearTimeout(timer);
    timer = setTimeout(() => ctl.abort(new Error('Mất phản hồi từ máy chủ phân tích bản vẽ.')), timeoutMs);
  };
  const abort = () => ctl.abort(signal?.reason ?? new DOMException('Đã hủy nhập dữ liệu.', 'AbortError'));
  signal?.addEventListener('abort', abort, { once: true });

  const parseLine = (line: string): ImportedLayoutResponse | null => {
    const trimmed = line.trim();
    if (!trimmed) return null;
    const ev = JSON.parse(trimmed);
    if (ev?.type === 'progress') {
      onProgress?.({
        stage: String(ev.stage ?? ''),
        pct: Math.max(0, Math.min(100, Number(ev.pct ?? 0))),
        message: String(ev.message ?? ''),
      });
      return null;
    }
    if (ev?.type === 'error') {
      throw new Error(String(ev.detail || 'Lỗi phân tích bản vẽ.'));
    }
    if (ev?.type === 'result' && ev.data?.layout) {
      return ev.data as ImportedLayoutResponse;
    }
    return null;
  };

  try {
    const res = await fetch('/api/v1/import/blueprint/stream', { method: 'POST', body: formData, signal: ctl.signal });
    if (!res.ok) {
      const body = await res.json().catch(() => null);
      throw new Error(body?.detail || `Lỗi máy chủ (${res.status}).`);
    }

    let finalResult: ImportedLayoutResponse | null = null;
    if (!res.body) {
      const text = await res.text();
      for (const line of text.split(/\r?\n/)) {
        const parsed = parseLine(line);
        if (parsed) finalResult = parsed;
      }
    } else {
      const reader = res.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buffer = '';
      while (true) {
        const { value, done } = await reader.read();
        resetTimer();
        if (value) buffer += decoder.decode(value, { stream: true });
        let newlineIdx = buffer.indexOf('\n');
        while (newlineIdx !== -1) {
          const line = buffer.slice(0, newlineIdx);
          buffer = buffer.slice(newlineIdx + 1);
          const parsed = parseLine(line);
          if (parsed) finalResult = parsed;
          newlineIdx = buffer.indexOf('\n');
        }
        if (done) break;
      }
      buffer += decoder.decode();
      if (buffer.trim()) {
        const parsed = parseLine(buffer);
        if (parsed) finalResult = parsed;
      }
    }
    if (!finalResult) throw new Error('Luồng phân tích kết thúc nhưng không trả về layout hợp lệ.');
    return finalResult;
  } catch (err: any) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err;
    if (signal?.aborted) throw new DOMException('Đã hủy nhập dữ liệu.', 'AbortError');
    if (err instanceof Error && err.message && !err.message.includes('aborted')) throw err;
    throw new Error(ctl.signal.reason instanceof Error ? ctl.signal.reason.message : 'Kết nối tới máy chủ bị ngắt.');
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', abort);
  }
}

export async function previewBlueprintFile(
  file: File,
  pageIndex?: number,
  signal?: AbortSignal,
): Promise<BlueprintPreviewResponse> {
  if (signal?.aborted) throw new DOMException('Đã hủy xem trước bản vẽ.', 'AbortError');
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(new Error('Quá thời gian tạo bản xem trước bản vẽ.')), 35000);
  const abort = () => ctl.abort(signal?.reason ?? new DOMException('Đã hủy xem trước bản vẽ.', 'AbortError'));
  signal?.addEventListener('abort', abort, { once: true });
  try {
    const fd = new FormData();
    fd.append('file', file);
    if (pageIndex !== undefined && Number.isInteger(pageIndex) && pageIndex >= 0) {
      fd.append('pageIndex', String(pageIndex));
    }
    const res = await fetch('/api/v1/import/blueprint/preview', { method: 'POST', body: fd, signal: ctl.signal });
    const body = await res.json().catch(() => null);
    if (!res.ok) throw new Error(body?.detail || `Lỗi xem trước bản vẽ (${res.status}).`);
    if (!body?.previewDataUrl) throw new Error('Máy chủ không trả về ảnh xem trước hợp lệ.');
    return body as BlueprintPreviewResponse;
  } catch (err: any) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err;
    if (err instanceof Error && err.message && !err.message.includes('aborted')) throw err;
    throw new Error(ctl.signal.reason instanceof Error ? ctl.signal.reason.message : 'Không thể tải bản xem trước bản vẽ.');
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', abort);
  }
}

export function importBlueprintLayout(formData: FormData, signal?: AbortSignal): Promise<ImportedLayoutResponse> {
  return postImportForm('/api/v1/import/blueprint', formData, 90000, signal);
}

export function importPhotosLayout(formData: FormData, signal?: AbortSignal): Promise<ImportedLayoutResponse> {
  return postImportForm('/api/v1/import/photos', formData, 120000, signal);
}
