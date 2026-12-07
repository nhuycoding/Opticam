import { Check, X } from 'lucide-react';
import { memo, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { OpticalScanRadar } from './motion/OpticalGraphics';

export type LoadingSlot = 'opt' | 'switch' | 'eval' | 'dori-floors' | 'export' | 'canvas25d';
export interface LoadingPayload {
  label: string;
  pct: number;
  indeterminate?: boolean;
  steps?: readonly string[];
  activeStep?: number;
  detail?: string;
}

const slots: Record<LoadingSlot, LoadingPayload | null> = {
  opt: null,
  switch: null,
  eval: null,
  'dori-floors': null,
  export: null,
  canvas25d: null,
};

const FINISH_MS = 420;
const FADE_START_MS = 260;
const FADE_SPAN_MS = FINISH_MS - FADE_START_MS;
const REVEAL_POST_DELAY_MS = 180;
const MAX_ACTIVE_PCT = 85;

function clampActivePct(pct: number): number {
  return Math.max(4, Math.min(MAX_ACTIVE_PCT, pct));
}

let snapshot: LoadingPayload | null = null;
let finishTimer: number | null = null;
let finishStartedAt = 0;
let revealDelayTimer: number | null = null;
let optPendingReveal = false;
let optRevealState = { hold: false, seq: 0 };
const listeners = new Set<() => void>();
const revealListeners = new Set<() => void>();

function notifyRevealListeners() {
  revealListeners.forEach((fn) => fn());
}

function subscribeReveal(listener: () => void): () => void {
  revealListeners.add(listener);
  return () => revealListeners.delete(listener);
}

function getRevealSnapshot() {
  return optRevealState;
}

export function useOptRevealState() {
  return useSyncExternalStore(subscribeReveal, getRevealSnapshot, getRevealSnapshot);
}

function computeSnapshot(): LoadingPayload | null {
  return slots.opt ?? slots.switch ?? slots.eval ?? slots['dori-floors'] ?? slots.export ?? slots.canvas25d ?? null;
}

/** Publish a progress update without re-rendering App or OptiCamCanvas. */
export function publishLoadingSlot(slot: LoadingSlot, value: LoadingPayload | null, immediate = false): void {
  const normalized = value ? { ...value, pct: clampActivePct(value.pct) } : null;
  const prev = slots[slot];
  if (
    prev === normalized ||
    (prev &&
      normalized &&
      prev.label === normalized.label &&
      prev.pct === normalized.pct &&
      Boolean(prev.indeterminate) === Boolean(normalized.indeterminate) &&
      prev.activeStep === normalized.activeStep &&
      prev.detail === normalized.detail &&
      prev.steps === normalized.steps)
  ) {
    return;
  }
  const hadOpt = Boolean(slots.opt);
  slots[slot] = normalized;
  const next = computeSnapshot();

  if (next) {
    if (finishTimer !== null) {
      window.clearTimeout(finishTimer);
      finishTimer = null;
      finishStartedAt = 0;
    }
    if (revealDelayTimer !== null) {
      window.clearTimeout(revealDelayTimer);
      revealDelayTimer = null;
    }
    if (slot === 'opt' && normalized) {
      optPendingReveal = true;
    }
    if (optPendingReveal && !optRevealState.hold) {
      optRevealState = { hold: true, seq: optRevealState.seq };
      notifyRevealListeners();
    }
    const prevSnap = snapshot;
    const structureChanged =
      !prevSnap ||
      prevSnap.activeStep !== next.activeStep ||
      prevSnap.detail !== next.detail ||
      prevSnap.steps !== next.steps;
    snapshot = next;
    if (structureChanged) listeners.forEach((fn) => fn());
    return;
  }

  // All slots cleared: hold FINISH_MS to glide smoothly to 100% and prevent flicker unless immediate.
  if (!snapshot) return;
  if (immediate || typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
    if (finishTimer !== null) {
      window.clearTimeout(finishTimer);
      finishTimer = null;
    }
    if (revealDelayTimer !== null) {
      window.clearTimeout(revealDelayTimer);
      revealDelayTimer = null;
    }
    const shouldBump = optPendingReveal || hadOpt;
    optPendingReveal = false;
    if (optRevealState.hold || shouldBump) {
      optRevealState = { hold: false, seq: optRevealState.seq + (shouldBump ? 1 : 0) };
      notifyRevealListeners();
    }
    finishStartedAt = 0;
    snapshot = null;
    listeners.forEach((fn) => fn());
    return;
  }

  const doneActiveStep = snapshot.steps ? snapshot.steps.length : snapshot.activeStep;
  const hadSteps = Boolean(snapshot.steps?.length);
  snapshot = {
    label: snapshot.label,
    pct: clampActivePct(snapshot.pct),
    indeterminate: false,
    steps: snapshot.steps,
    activeStep: doneActiveStep,
    detail: snapshot.detail,
  };
  finishStartedAt = performance.now();
  if (hadSteps) listeners.forEach((fn) => fn());
  if (optPendingReveal || hadOpt) {
    optPendingReveal = true;
  } else if (optRevealState.hold) {
    optRevealState = { hold: false, seq: optRevealState.seq };
    notifyRevealListeners();
  }
  if (finishTimer !== null) window.clearTimeout(finishTimer);
  finishTimer = window.setTimeout(() => {
    finishTimer = null;
    finishStartedAt = 0;
    if (!computeSnapshot()) {
      snapshot = null;
      listeners.forEach((fn) => fn());
      if (optPendingReveal) {
        if (revealDelayTimer !== null) window.clearTimeout(revealDelayTimer);
        revealDelayTimer = window.setTimeout(() => {
          revealDelayTimer = null;
          if (!computeSnapshot() && optPendingReveal) {
            optPendingReveal = false;
            optRevealState = { hold: false, seq: optRevealState.seq + 1 };
            notifyRevealListeners();
          }
        }, REVEAL_POST_DELAY_MS);
      }
    }
  }, FINISH_MS);
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function getSnapshot(): LoadingPayload | null {
  return snapshot;
}

function HudStepper({ steps, activeStep = 0 }: { steps?: readonly string[]; activeStep?: number }) {
  if (!steps?.length) return null;
  return (
    <div className="opt-hud-stepper" aria-label="Các bước xử lý">
      {steps.map((stepLabel, idx) => {
        const state = idx < activeStep ? 'done' : idx === activeStep ? 'active' : 'pending';
        return (
          <span key={stepLabel} className={`opt-hud-step ${state}`}>
            <span className="opt-hud-step-badge">
              {state === 'done' ? <Check size={10} strokeWidth={2.8} aria-hidden="true" /> : idx + 1}
            </span>
            <span>{stepLabel}</span>
          </span>
        );
      })}
    </div>
  );
}

/** Reusable 60fps GPU-composited floating step HUD (usable both standalone and via props). */
export const SmoothProgressView = memo(function SmoothProgressView({
  active = true,
  label,
  pct,
  indeterminate = false,
  steps,
  activeStep,
  detail,
  className = 'three-warmup-overlay',
  onCancel,
}: {
  active?: boolean;
  label: string;
  pct: number;
  indeterminate?: boolean;
  steps?: readonly string[];
  activeStep?: number;
  detail?: string;
  className?: string;
  onCancel?: () => void;
}) {
  const [visible, setVisible] = useState(active);
  const finishStartRef = useRef<number | null>(null);
  const finishFromRef = useRef(85);
  const rootRef = useRef<HTMLDivElement>(null);
  const textRef = useRef<HTMLSpanElement>(null);
  const barRef = useRef<HTMLSpanElement>(null);
  const targetRef = useRef({ label, pct, indeterminate });
  targetRef.current = { label, pct, indeterminate };
  const displayPctRef = useRef(0);
  const lastTextRef = useRef('');

  useEffect(() => {
    if (active) {
      finishStartRef.current = null;
      if (rootRef.current) rootRef.current.style.opacity = '1';
      setVisible(true);
      return;
    }
    if (!visible) return;
    if (typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
      finishStartRef.current = null;
      setVisible(false);
      return;
    }
    finishFromRef.current = Math.max(4, Math.min(85, displayPctRef.current || targetRef.current.pct));
    finishStartRef.current = performance.now();
    const id = window.setTimeout(() => {
      finishStartRef.current = null;
      setVisible(false);
    }, FINISH_MS);
    return () => window.clearTimeout(id);
  }, [active, visible]);

  useEffect(() => {
    if (!visible || typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
      displayPctRef.current = 0;
      lastTextRef.current = '';
      return;
    }
    let rafId = 0;
    const tick = () => {
      const curTarget = targetRef.current;
      const finishStart = finishStartRef.current;
      let snapped: number;
      if (finishStart !== null) {
        const elapsed = performance.now() - finishStart;
        const t = Math.min(1, elapsed / FINISH_MS);
        const eased = 1 - Math.pow(1 - t, 2);
        const from = finishFromRef.current;
        snapped = from + (100 - from) * eased;
        displayPctRef.current = snapped;
        if (rootRef.current) {
          rootRef.current.style.opacity = elapsed > FADE_START_MS ? String(Math.max(0, 1 - (elapsed - FADE_START_MS) / FADE_SPAN_MS)) : '1';
        }
      } else {
        const target = clampActivePct(curTarget.pct);
        const cur = displayPctRef.current <= 0 ? target : Math.min(MAX_ACTIVE_PCT, displayPctRef.current);
        const next = target < cur ? cur : cur + (target - cur) * 0.24;
        snapped = Math.abs(target - next) < 0.25 ? target : next;
        displayPctRef.current = snapped;
      }

      const shownText = curTarget.indeterminate && finishStart === null
        ? curTarget.label
        : `${curTarget.label} ${Math.round(snapped)}%`;
      if (textRef.current && shownText !== lastTextRef.current) {
        lastTextRef.current = shownText;
        textRef.current.textContent = shownText;
      }
      if (barRef.current && (!curTarget.indeterminate || finishStart !== null)) {
        barRef.current.style.transform = `scaleX(${(snapped / 100).toFixed(4)})`;
      }
      rafId = window.requestAnimationFrame(tick);
    };
    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [visible]);

  if (!visible) return null;

  const showIndeterminate = indeterminate && finishStartRef.current === null;
  const initialPct = clampActivePct(pct);
  const resolvedStep = finishStartRef.current !== null && steps ? steps.length : (activeStep ?? 0);
  return (
    <div ref={rootRef} className={className} role="status" aria-live="polite">
      {(steps?.length || onCancel) && (
        <div className="opt-hud-top">
          <HudStepper steps={steps} activeStep={resolvedStep} />
          {onCancel && (
            <div className="opt-hud-actions">
              <button type="button" className="opt-hud-btn opt-hud-cancel" onClick={onCancel}>
                <X size={12} aria-hidden="true" />
                <span>Hủy</span>
              </button>
            </div>
          )}
        </div>
      )}
      <div className="opt-hud-body">
        <div className="opt-hud-callout">
          <OpticalScanRadar active phase="load" />
          <span ref={textRef} className="opt-hud-msg">
            {showIndeterminate ? label : `${label} ${Math.round(initialPct)}%`}
          </span>
          {detail && <span className="opt-hud-detail">{detail}</span>}
        </div>
      </div>
      <div className={`three-progress-bar${showIndeterminate ? ' indeterminate' : ''}`}>
        <span
          ref={barRef}
          style={
            showIndeterminate
              ? undefined
              : { width: '100%', transformOrigin: 'left center', transform: `scaleX(${(initialPct / 100).toFixed(4)})`, transition: 'none' }
          }
        />
      </div>
    </div>
  );
});

/**
 * Isolated 60fps GPU-composited floating step HUD.
 * Decoupled from App & OptiCamCanvas so progress ticks never re-render the canvas or 3D scene.
 */
export const SmoothLoadingOverlay = memo(function SmoothLoadingOverlay({
  onCancel,
  hidden = false,
}: {
  onCancel?: () => void;
  hidden?: boolean;
}) {
  const active = useSyncExternalStore(subscribe, getSnapshot, getSnapshot);
  const rootRef = useRef<HTMLDivElement>(null);
  const textRef = useRef<HTMLSpanElement>(null);
  const barRef = useRef<HTMLSpanElement>(null);
  const displayPctRef = useRef(0);
  const finishFromRef = useRef(85);
  const wasFinishingRef = useRef(false);
  const lastTextRef = useRef('');

  useEffect(() => {
    if (!active || hidden || typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
      displayPctRef.current = 0;
      wasFinishingRef.current = false;
      lastTextRef.current = '';
      return;
    }
    let rafId = 0;
    const tick = () => {
      const latest = snapshot;
      if (!latest) return;
      const finishing = finishTimer !== null;
      let snapped: number;
      if (finishing) {
        if (!wasFinishingRef.current) {
          wasFinishingRef.current = true;
          finishFromRef.current = Math.max(4, Math.min(85, displayPctRef.current || latest.pct));
        }
        const elapsed = performance.now() - finishStartedAt;
        const t = Math.min(1, elapsed / FINISH_MS);
        const eased = 1 - Math.pow(1 - t, 2);
        const from = finishFromRef.current;
        snapped = from + (100 - from) * eased;
        displayPctRef.current = snapped;
        if (rootRef.current) {
          rootRef.current.style.opacity = elapsed > FADE_START_MS ? String(Math.max(0, 1 - (elapsed - FADE_START_MS) / FADE_SPAN_MS)) : '1';
        }
      } else {
        wasFinishingRef.current = false;
        if (rootRef.current) rootRef.current.style.opacity = '1';
        const target = clampActivePct(latest.pct);
        const cur = displayPctRef.current <= 0 ? target : Math.min(MAX_ACTIVE_PCT, displayPctRef.current);
        const next = target < cur ? cur : cur + (target - cur) * 0.24;
        snapped = Math.abs(target - next) < 0.25 ? target : next;
        displayPctRef.current = snapped;
      }

      const shownText = latest.indeterminate && !finishing ? latest.label : `${latest.label} ${Math.round(snapped)}%`;
      if (textRef.current && shownText !== lastTextRef.current) {
        lastTextRef.current = shownText;
        textRef.current.textContent = shownText;
      }
      if (barRef.current) {
        const isIndet = Boolean(latest.indeterminate && !finishing);
        barRef.current.parentElement?.classList.toggle('indeterminate', isIndet);
        if (!isIndet) {
          barRef.current.style.width = '100%';
          barRef.current.style.transformOrigin = 'left center';
          barRef.current.style.transition = 'none';
          barRef.current.style.transform = `scaleX(${(snapped / 100).toFixed(4)})`;
        }
      }
      rafId = window.requestAnimationFrame(tick);
    };
    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [active, hidden]);

  if (!active || hidden) return null;

  const initialPct = clampActivePct(active.pct);
  return (
    <div ref={rootRef} className="three-warmup-overlay" role="status" aria-live="polite">
      {(active.steps?.length || onCancel) && (
        <div className="opt-hud-top">
          <HudStepper steps={active.steps} activeStep={active.activeStep} />
          {onCancel && (
            <div className="opt-hud-actions">
              <button type="button" className="opt-hud-btn opt-hud-cancel" onClick={onCancel}>
                <X size={12} aria-hidden="true" />
                <span>Hủy</span>
              </button>
            </div>
          )}
        </div>
      )}
      <div className="opt-hud-body">
        <div className="opt-hud-callout">
          <OpticalScanRadar active phase="load" />
          <span ref={textRef} className="opt-hud-msg">
            {active.indeterminate ? active.label : `${active.label} ${Math.round(initialPct)}%`}
          </span>
          {active.detail && <span className="opt-hud-detail">{active.detail}</span>}
        </div>
      </div>
      <div className={`three-progress-bar${active.indeterminate ? ' indeterminate' : ''}`}>
        <span
          ref={barRef}
          style={
            active.indeterminate
              ? undefined
              : { width: '100%', transformOrigin: 'left center', transform: `scaleX(${(initialPct / 100).toFixed(4)})`, transition: 'none' }
          }
        />
      </div>
    </div>
  );
});
