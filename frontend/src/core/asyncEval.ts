import type { Cell, Layout, Score, Zone } from '../types';
import type { EvalWorkerResponse } from './eval.worker';

let workerInstance: Worker | null = null;
let nextId = 1;

function getWorker(): Worker {
  if (!workerInstance) {
    workerInstance = new Worker(new URL('./eval.worker.ts', import.meta.url), { type: 'module' });
  }
  return workerInstance;
}

export function evaluateInWorker(layout: Layout): Promise<{ zones: Zone[]; cells: Cell[]; score: Score; manual: Score; id: number }> {
  const id = nextId++;
  return new Promise((resolve, reject) => {
    const worker = getWorker();
    const onMessage = ({ data }: MessageEvent<EvalWorkerResponse>) => {
      if (data.id !== id) return;
      cleanup();
      if (data.error) reject(new Error(data.error));
      else resolve({ id: data.id, zones: data.zones, cells: data.cells, score: data.score, manual: data.manual });
    };
    const onError = () => {
      cleanup();
      reject(new Error('Không thể chạy bộ tính toán nền.'));
    };
    const cleanup = () => {
      worker.removeEventListener('message', onMessage);
      worker.removeEventListener('error', onError);
    };
    worker.addEventListener('message', onMessage);
    worker.addEventListener('error', onError);
    worker.postMessage({ id, layout });
  });
}
