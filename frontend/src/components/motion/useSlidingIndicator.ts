import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';

interface BoxMetrics {
  left: number;
  top: number;
  width: number;
  height: number;
}

const isTestEnv = () => import.meta.env.MODE === 'test';

export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState<boolean>(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
    try {
      return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    } catch {
      return false;
    }
  });

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    let mql: MediaQueryList;
    try {
      mql = window.matchMedia('(prefers-reduced-motion: reduce)');
    } catch {
      return;
    }
    setReduced(mql.matches);
    const onChange = (event: MediaQueryListEvent) => setReduced(event.matches);
    if (typeof mql.addEventListener === 'function') {
      mql.addEventListener('change', onChange);
      return () => mql.removeEventListener('change', onChange);
    }
    return undefined;
  }, []);

  return reduced;
}

/**
 * Animates numeric KPI displays smoothly using cubic ease-out in real browsers,
 * while returning the exact value immediately in tests and under reduced motion.
 */
export function useRollingValue(target: number, durationMs = 460): number {
  const reducedMotion = useReducedMotion();
  const [display, setDisplay] = useState<number>(target);
  const currentRef = useRef<number>(target);

  useEffect(() => {
    if (
      !Number.isFinite(target) ||
      isTestEnv() ||
      reducedMotion ||
      typeof window === 'undefined' ||
      typeof window.requestAnimationFrame !== 'function'
    ) {
      currentRef.current = target;
      setDisplay(target);
      return;
    }

    const from = Number.isFinite(currentRef.current) ? currentRef.current : target;
    if (Math.abs(target - from) < 0.05) {
      currentRef.current = target;
      setDisplay(target);
      return;
    }

    const start = performance.now();
    let rafId = 0;
    const tick = (now: number) => {
      const elapsed = now - start;
      const t = Math.min(1, elapsed / durationMs);
      const eased = 1 - Math.pow(1 - t, 3);
      const next = from + (target - from) * eased;
      currentRef.current = next;
      setDisplay(next);
      if (t < 1) {
        rafId = window.requestAnimationFrame(tick);
      } else {
        currentRef.current = target;
        setDisplay(target);
      }
    };
    rafId = window.requestAnimationFrame(tick);
    return () => {
      if (typeof window.cancelAnimationFrame === 'function') {
        window.cancelAnimationFrame(rafId);
      }
    };
  }, [target, durationMs, reducedMotion]);

  return display;
}

/**
 * Pure FLIP transform-only sliding indicator for segmented tabs and switches.
 * Takes target size immediately and animates purely via transform (no width/height CSS transitions).
 */
export function useSlidingIndicator<T extends HTMLElement = HTMLDivElement>(
  activeKey: string | number | null | undefined,
) {
  const containerRef = useRef<T>(null);
  const pillRef = useRef<HTMLSpanElement>(null);
  const prevBoxRef = useRef<BoxMetrics | null>(null);
  const prevKeyRef = useRef<string | number | null | undefined>(activeKey);
  const reducedMotion = useReducedMotion();
  const [box, setBox] = useState<BoxMetrics | null>(null);

  useLayoutEffect(() => {
    const container = containerRef.current;
    if (
      !container ||
      isTestEnv() ||
      typeof container.querySelector !== 'function' ||
      typeof window === 'undefined'
    ) {
      return;
    }

    let rafId = 0;

    const measure = (animateFlip: boolean) => {
      const activeEl = container.querySelector<HTMLElement>('[data-slide-active="true"]');
      if (!activeEl) {
        setBox(null);
        prevBoxRef.current = null;
        return;
      }
      const next: BoxMetrics = {
        left: activeEl.offsetLeft,
        top: activeEl.offsetTop,
        width: activeEl.offsetWidth,
        height: activeEl.offsetHeight,
      };
      if (next.width <= 0 || next.height <= 0) {
        setBox(null);
        return;
      }

      const prev = prevBoxRef.current;
      const keyChanged = prevKeyRef.current !== activeKey;
      prevKeyRef.current = activeKey;
      prevBoxRef.current = next;
      setBox(next);

      const pill = pillRef.current;
      if (
        pill &&
        animateFlip &&
        keyChanged &&
        prev &&
        !reducedMotion &&
        typeof window.requestAnimationFrame === 'function'
      ) {
        const sx = prev.width / next.width;
        const sy = prev.height / next.height;
        pill.style.transition = 'none';
        pill.style.width = `${next.width}px`;
        pill.style.height = `${next.height}px`;
        pill.style.transformOrigin = '0 0';
        pill.style.transform = `translate3d(${prev.left}px, ${prev.top}px, 0) scale(${sx.toFixed(4)}, ${sy.toFixed(4)})`;
        void pill.offsetWidth;
        rafId = window.requestAnimationFrame(() => {
          if (!pillRef.current) return;
          pillRef.current.style.transition = 'transform var(--m-slide, 240ms) var(--m-ease, cubic-bezier(0.2, 0.8, 0.2, 1))';
          pillRef.current.style.transform = `translate3d(${next.left}px, ${next.top}px, 0) scale(1, 1)`;
        });
      }
    };

    measure(true);

    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(() => measure(false));
      ro.observe(container);
    }
    return () => {
      if (rafId && typeof window.cancelAnimationFrame === 'function') {
        window.cancelAnimationFrame(rafId);
      }
      ro?.disconnect();
    };
  }, [activeKey, reducedMotion]);

  const indicatorStyle: CSSProperties | undefined = box
    ? {
        width: `${box.width}px`,
        height: `${box.height}px`,
        transform: `translate3d(${box.left}px, ${box.top}px, 0) scale(1, 1)`,
        transformOrigin: '0 0',
      }
    : undefined;

  return {
    containerRef,
    pillRef,
    indicatorStyle,
    hasIndicator: Boolean(box),
  };
}
