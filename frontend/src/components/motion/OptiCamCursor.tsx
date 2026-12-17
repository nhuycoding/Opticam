import { useEffect, useRef, useState } from 'react';

export type CursorKind =
  | 'default'
  | 'pointer'
  | 'text'
  | 'crosshair'
  | 'grab'
  | 'grabbing'
  | 'move'
  | 'ew-resize'
  | 'ns-resize'
  | 'nwse-resize'
  | 'nesw-resize'
  | 'not-allowed'
  | 'wait'
  | 'progress'
  | 'zoom-in'
  | 'zoom-out';

const CURSOR_ALIASES: Record<string, CursorKind> = {
  default: 'default',
  pointer: 'pointer',
  text: 'text',
  'vertical-text': 'text',
  crosshair: 'crosshair',
  cell: 'crosshair',
  grab: 'grab',
  grabbing: 'grabbing',
  move: 'move',
  'all-scroll': 'move',
  'ew-resize': 'ew-resize',
  'col-resize': 'ew-resize',
  'e-resize': 'ew-resize',
  'w-resize': 'ew-resize',
  'ns-resize': 'ns-resize',
  'row-resize': 'ns-resize',
  'n-resize': 'ns-resize',
  's-resize': 'ns-resize',
  'nwse-resize': 'nwse-resize',
  'nw-resize': 'nwse-resize',
  'se-resize': 'nwse-resize',
  'nesw-resize': 'nesw-resize',
  'ne-resize': 'nesw-resize',
  'sw-resize': 'nesw-resize',
  'not-allowed': 'not-allowed',
  'no-drop': 'not-allowed',
  wait: 'wait',
  progress: 'progress',
  'zoom-in': 'zoom-in',
  'zoom-out': 'zoom-out',
};

const TEXT_INPUT_TYPES = new Set([
  '',
  'text',
  'search',
  'email',
  'url',
  'tel',
  'password',
  'number',
]);

const INTERACTIVE_SELECTOR = [
  'a[href]',
  'button',
  'select',
  'summary',
  'label',
  '[role="button"]',
  '[role="tab"]',
  '[role="link"]',
  '[role="menuitem"]',
  '[role="option"]',
  '[role="switch"]',
  '.btn',
  '.toggle-card',
  '.import-room-pill',
  '.tier-multi-toggle',
  '.studio-select-trigger',
].join(',');

/**
 * Normalize a CSS cursor string (e.g. from inline `style.cursor` or `data-cursor`)
 * into one of our supported OptiCam cursor kinds.
 */
export function normalizeCursorValue(raw: string | null | undefined): CursorKind | null {
  if (!raw) return null;
  const cleaned = raw.trim().toLowerCase();
  if (!cleaned || cleaned === 'auto' || cleaned === 'none' || cleaned === 'inherit' || cleaned === 'initial') {
    return null;
  }
  return CURSOR_ALIASES[cleaned] ?? null;
}

/**
 * Determine the intended OptiCam cursor kind for an element under the pointer.
 * Checks explicit `data-cursor` and inline `style.cursor` walking up the DOM tree
 * (capturing dynamic Konva, Three.js, and SVG handle cursors even when native
 * cursor is hidden via `cursor: none !important`), then falls back to semantic
 * interactive, disabled, text-input, and canvas selectors.
 */
export function resolveCursorKind(target: EventTarget | null): CursorKind {
  if (!(target instanceof Element)) return 'default';

  // 1. Walk ancestors for explicit data-cursor or inline style.cursor (Konva / Three / SVG handles)
  let node: Element | null = target;
  while (node) {
    const dataCursor = normalizeCursorValue(node.getAttribute('data-cursor'));
    if (dataCursor) return dataCursor;

    if (node instanceof HTMLElement || node instanceof SVGElement) {
      const inlineCursor = normalizeCursorValue(node.style.cursor);
      if (inlineCursor) return inlineCursor;
    }

    // Stop walking once we reach documentElement
    if (node === document.documentElement) break;
    node = node.parentElement;
  }

  // 2. Disabled controls
  const disabledEl = target.closest(
    'button:disabled, input:disabled, select:disabled, textarea:disabled, [aria-disabled="true"], .disabled'
  );
  if (disabledEl) {
    if (disabledEl.matches('.kpi-hero-btn, .import-pro-rerun-btn')) {
      return 'not-allowed';
    }
    return 'default';
  }

  // 3. Text inputs & editable regions
  if (target instanceof HTMLTextAreaElement) return 'text';
  if (target instanceof HTMLInputElement) {
    const inputType = (target.getAttribute('type') ?? 'text').toLowerCase();
    if (TEXT_INPUT_TYPES.has(inputType)) return 'text';
    if (inputType === 'checkbox' || inputType === 'radio' || inputType === 'range' || inputType === 'color' || inputType === 'file') {
      return 'pointer';
    }
  }
  if (target.closest('[contenteditable="true"], [contenteditable=""]')) {
    return 'text';
  }

  // 4. Canvas calibration / drawing tools via class
  if (target.closest('.import-cal-canvas, .custom-preview-svg.tool-draw')) {
    return 'crosshair';
  }

  // 5. Interactive controls
  if (target.closest(INTERACTIVE_SELECTOR)) {
    return 'pointer';
  }

  return 'default';
}

/** Hotspot offset (x, y) inside each SVG so the exact pointer tip aligns with OS events. */
export const CURSOR_HOTSPOTS: Record<CursorKind, readonly [number, number]> = {
  default: [4, 3],
  pointer: [12, 3],
  text: [16, 16],
  crosshair: [18, 18],
  grab: [16, 15],
  grabbing: [16, 15],
  move: [18, 18],
  'ew-resize': [18, 18],
  'ns-resize': [18, 18],
  'nwse-resize': [18, 18],
  'nesw-resize': [18, 18],
  'not-allowed': [16, 16],
  wait: [18, 18],
  progress: [4, 3],
  'zoom-in': [15, 15],
  'zoom-out': [15, 15],
};

/** Shared sculpted bronze-and-ivory SVG defs used across cursor glyphs. */
function CursorDefs({ prefix }: { prefix: string }) {
  return (
    <defs>
      <linearGradient id={`${prefix}-body`} x1="12%" y1="6%" x2="88%" y2="94%">
        <stop offset="0%" stopColor="#a4815c" />
        <stop offset="52%" stopColor="#765d42" />
        <stop offset="100%" stopColor="#523e29" />
      </linearGradient>
      <linearGradient id={`${prefix}-highlight`} x1="0%" y1="0%" x2="100%" y2="100%">
        <stop offset="0%" stopColor="#fffdf8" stopOpacity="0.62" />
        <stop offset="100%" stopColor="#efe8dc" stopOpacity="0.06" />
      </linearGradient>
      <linearGradient id={`${prefix}-fail`} x1="10%" y1="8%" x2="90%" y2="92%">
        <stop offset="0%" stopColor="#c7685d" />
        <stop offset="100%" stopColor="#8d3d34" />
      </linearGradient>
    </defs>
  );
}

/**
 * Miniature OptiCam Optical Aperture symbol (segmented shutter arcs + crosshair + core)
 * embedded inside the sculpted cursors.
 */
function MiniOptiCamEmblem({
  cx,
  cy,
  r = 5.4,
  spinClass = 'oc-spin-slow',
}: {
  cx: number;
  cy: number;
  r?: number;
  spinClass?: string;
}) {
  const ir = r * 0.56;
  return (
    <g className="oc-emblem" transform={`translate(${cx} ${cy})`}>
      <circle r={r} fill="#251c12" fillOpacity="0.46" stroke="#fffdf8" strokeWidth="0.95" strokeOpacity="0.4" />
      <g className={spinClass}>
        <path
          d={`M 0 ${-r} A ${r} ${r} 0 0 1 ${(r * 0.82).toFixed(2)} ${(-r * 0.57).toFixed(2)} M ${r} 0 A ${r} ${r} 0 0 1 ${(r * 0.57).toFixed(2)} ${(r * 0.82).toFixed(2)} M 0 ${r} A ${r} ${r} 0 0 1 ${(-r * 0.82).toFixed(2)} ${(r * 0.57).toFixed(2)} M ${-r} 0 A ${r} ${r} 0 0 1 ${(-r * 0.57).toFixed(2)} ${(-r * 0.82).toFixed(2)}`}
          fill="none"
          stroke="#fffdf8"
          strokeWidth="1.25"
          strokeLinecap="round"
        />
      </g>
      <path
        d={`M ${-ir.toFixed(2)} 0 H ${ir.toFixed(2)} M 0 ${-ir.toFixed(2)} V ${ir.toFixed(2)}`}
        stroke="#fffdf8"
        strokeWidth="0.9"
        strokeOpacity="0.72"
        strokeLinecap="round"
      />
      <circle r={(r * 0.28).toFixed(2)} fill="#fffdf8" className="oc-core-pulse" />
    </g>
  );
}

export function CursorGlyph({ kind }: { kind: CursorKind }) {
  switch (kind) {
    case 'default':
      return (
        <svg className="oc-svg" width="34" height="36" viewBox="0 0 34 36" fill="none" aria-hidden="true">
          <CursorDefs prefix="oc-def" />
          {/* Sculpted beveled arrow inspired by reference silhouette, in OptiCam bronze */}
          <path
            d="M4.2 3.2C3.6 3.5 3.4 4.2 3.6 4.9L10.4 31.1C10.7 32.1 12.0 32.3 12.6 31.4C15.1 27.6 19.6 24.4 28.4 21.8C29.4 21.5 29.5 20.1 28.6 19.5L5.7 3.3C5.2 3.0 4.6 3.0 4.2 3.2Z"
            fill="url(#oc-def-body)"
            stroke="#2a1f14"
            strokeWidth="2.1"
            strokeLinejoin="round"
          />
          {/* Deep left bevel shadow */}
          <path
            d="M5.1 6.2L11.2 29.2L13.1 27.3L7.4 7.6Z"
            fill="#3b2b1b"
            fillOpacity="0.45"
          />
          {/* Warm ivory specular highlight along upper-right edge */}
          <path
            d="M6.4 5.3L26.2 19.4C24.4 20.1 22.8 20.8 21.4 21.4L24.2 19.5L7.1 7.2Z"
            fill="url(#oc-def-highlight)"
          />
          {/* Embedded OptiCam Aperture Symbol */}
          <MiniOptiCamEmblem cx={13.5} cy={17.2} r={5.1} spinClass="oc-spin-slow" />
        </svg>
      );

    case 'pointer':
      return (
        <svg className="oc-svg" width="32" height="36" viewBox="0 0 32 36" fill="none" aria-hidden="true">
          <CursorDefs prefix="oc-ptr" />
          {/* Sculpted beveled pointing hand inspired by reference silhouette */}
          <path
            d="M12 3.2C10.5 3.2 9.4 4.4 9.4 5.9V17.4L7.9 14.9C7.1 13.7 5.5 13.4 4.4 14.3C3.4 15.1 3.3 16.6 4.0 17.8L8.4 26.9C10.1 30.3 13.5 32.5 17.3 32.5H19.4C24.4 32.5 28.2 28.5 28.2 23.5V16.6C28.2 15.1 27.0 13.9 25.5 13.9C24.7 13.9 24.0 14.2 23.5 14.8V14.2C23.5 12.7 22.3 11.5 20.8 11.5C20.0 11.5 19.3 11.9 18.8 12.5V12.2C18.8 10.7 17.6 9.5 16.1 9.5C15.5 9.5 15.0 9.7 14.6 10.0V5.9C14.6 4.4 13.5 3.2 12 3.2Z"
            fill="url(#oc-ptr-body)"
            stroke="#2a1f14"
            strokeWidth="2.1"
            strokeLinejoin="round"
          />
          {/* Finger crease dividers */}
          <path
            d="M14.6 10.0V16.2M18.8 12.4V16.8M23.5 14.6V18.0"
            stroke="#2a1f14"
            strokeWidth="1.45"
            strokeLinecap="round"
          />
          {/* Specular highlights on fingertip & knuckles */}
          <path
            d="M12.3 4.8C13.0 4.8 13.4 5.4 13.4 6.2V11.0C12.7 9.4 12.3 7.4 11.7 5.4C11.8 5.0 12.0 4.8 12.3 4.8Z"
            fill="url(#oc-ptr-highlight)"
          />
          <path
            d="M16.1 10.8C16.9 10.8 17.5 11.4 17.5 12.4V13.8C16.9 12.7 16.2 11.9 15.5 11.4C15.7 11.0 15.9 10.8 16.1 10.8Z"
            fill="url(#oc-ptr-highlight)"
          />
          <path
            d="M25.6 15.1C26.4 15.1 26.9 15.8 26.9 16.8V19.0C26.2 17.5 25.6 16.5 24.8 15.8C25.1 15.3 25.3 15.1 25.6 15.1Z"
            fill="url(#oc-ptr-highlight)"
          />
          {/* Embedded OptiCam Aperture Symbol on the palm */}
          <MiniOptiCamEmblem cx={18.2} cy={23.6} r={5.4} spinClass="oc-spin-active" />
        </svg>
      );

    case 'text':
      return (
        <svg className="oc-svg" width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
          <CursorDefs prefix="oc-txt" />
          <path
            d="M11 6.5C13.5 6.5 15.2 7.5 16 9.2C16.8 7.5 18.5 6.5 21 6.5M11 25.5C13.5 25.5 15.2 24.5 16 22.8C16.8 24.5 18.5 25.5 21 25.5M16 8.5V23.5"
            stroke="#fffdf8"
            strokeWidth="4.2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <path
            d="M11 6.5C13.5 6.5 15.2 7.5 16 9.2C16.8 7.5 18.5 6.5 21 6.5M11 25.5C13.5 25.5 15.2 24.5 16 22.8C16.8 24.5 18.5 25.5 21 25.5M16 8.5V23.5"
            stroke="#5e4830"
            strokeWidth="2.1"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          {/* Optical center reticle pip */}
          <circle cx="16" cy="16" r="2.6" fill="#765d42" stroke="#fffdf8" strokeWidth="1.2" className="oc-core-pulse" />
        </svg>
      );

    case 'crosshair':
      return (
        <svg className="oc-svg" width="36" height="36" viewBox="0 0 36 36" fill="none" aria-hidden="true">
          <CursorDefs prefix="oc-xh" />
          {/* Breathing optical corner brackets */}
          <g className="oc-reticle-breathe">
            <path
              d="M7 13V9.5C7 8.1 8.1 7 9.5 7H13M23 7H26.5C27.9 7 29 8.1 29 9.5V13M29 23V26.5C29 27.9 27.9 29 26.5 29H23M13 29H9.5C8.1 29 7 27.9 7 26.5V23"
              stroke="#fffdf8"
              strokeWidth="3.8"
              strokeLinecap="round"
            />
            <path
              d="M7 13V9.5C7 8.1 8.1 7 9.5 7H13M23 7H26.5C27.9 7 29 8.1 29 9.5V13M29 23V26.5C29 27.9 27.9 29 26.5 29H23M13 29H9.5C8.1 29 7 27.9 7 26.5V23"
              stroke="#5e4830"
              strokeWidth="1.9"
              strokeLinecap="round"
            />
          </g>
          {/* Rotating segmented aperture ring */}
          <g className="oc-spin-slow" style={{ transformOrigin: '18px 18px' }}>
            <circle cx="18" cy="18" r="7.2" stroke="#765d42" strokeWidth="1.4" strokeDasharray="6 5.3" />
          </g>
          {/* Fine crosshair ticks */}
          <path d="M18 4.5V11M18 25V31.5M4.5 18H11M25 18H31.5" stroke="#fffdf8" strokeWidth="3.2" strokeLinecap="round" />
          <path d="M18 4.5V11M18 25V31.5M4.5 18H11M25 18H31.5" stroke="#2a1f14" strokeWidth="1.4" strokeLinecap="round" />
          {/* Exact center dot */}
          <circle cx="18" cy="18" r="2.2" fill="#765d42" stroke="#fffdf8" strokeWidth="1.1" className="oc-core-pulse" />
        </svg>
      );

    case 'grab':
      return (
        <svg className="oc-svg" width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
          <CursorDefs prefix="oc-grb" />
          <path
            d="M11.5 6.2C10.4 6.2 9.5 7.1 9.5 8.2V14.2L8.2 12.6C7.5 11.7 6.1 11.6 5.2 12.4C4.4 13.1 4.4 14.5 5.1 15.4L9.2 23.2C10.7 26.2 13.6 28.0 16.9 28.0H18.5C23.1 28.0 26.5 24.4 26.5 19.8V11.2C26.5 10.1 25.6 9.2 24.5 9.2C23.4 9.2 22.5 10.1 22.5 11.2V7.8C22.5 6.7 21.6 5.8 20.5 5.8C19.4 5.8 18.5 6.7 18.5 7.8V6.2C18.5 5.1 17.6 4.2 16.5 4.2C15.4 4.2 14.5 5.1 14.5 6.2V8.2C14.5 7.1 13.6 6.2 12.5 6.2H11.5Z"
            fill="url(#oc-grb-body)"
            stroke="#2a1f14"
            strokeWidth="2"
            strokeLinejoin="round"
          />
          <path d="M14.5 8.5V14.5M18.5 8.0V14.5M22.5 11.2V15.5" stroke="#2a1f14" strokeWidth="1.35" strokeLinecap="round" />
          <MiniOptiCamEmblem cx={17.5} cy={20.8} r={4.5} spinClass="oc-spin-slow" />
        </svg>
      );

    case 'grabbing':
      return (
        <svg className="oc-svg oc-grabbing-tight" width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
          <CursorDefs prefix="oc-grg" />
          <path
            d="M9.5 11.2C9.5 10.0 10.4 9.1 11.6 9.1C12.3 9.1 12.9 9.4 13.3 9.9C13.7 9.1 14.5 8.6 15.4 8.6C16.3 8.6 17.1 9.1 17.5 9.8C17.9 9.2 18.6 8.8 19.4 8.8C20.5 8.8 21.4 9.5 21.7 10.5C22.1 10.2 22.6 10.0 23.2 10.0C24.5 10.0 25.5 11.0 25.5 12.3V19.6C25.5 24.0 22.1 27.4 17.7 27.4H16.2C12.8 27.4 9.8 25.4 8.4 22.3L6.2 17.2C5.7 16.0 6.2 14.6 7.4 14.1C8.3 13.7 9.1 14.0 9.5 14.7V11.2Z"
            fill="url(#oc-grg-body)"
            stroke="#2a1f14"
            strokeWidth="2.1"
            strokeLinejoin="round"
          />
          <path d="M13.4 10.4V15.0M17.5 10.2V15.0M21.6 10.8V15.4" stroke="#2a1f14" strokeWidth="1.4" strokeLinecap="round" />
          <MiniOptiCamEmblem cx={17.2} cy={20.6} r={4.4} spinClass="oc-spin-active" />
        </svg>
      );

    case 'move':
      return (
        <svg className="oc-svg" width="36" height="36" viewBox="0 0 36 36" fill="none" aria-hidden="true">
          <CursorDefs prefix="oc-mv" />
          <g className="oc-nudge-all">
            <path
              d="M18 3.5L22.5 9H19.6V13.5H16.4V9H13.5L18 3.5ZM18 32.5L13.5 27H16.4V22.5H19.6V27H22.5L18 32.5ZM3.5 18L9 13.5V16.4H13.5V19.6H9V22.5L3.5 18ZM32.5 18L27 22.5V19.6H22.5V16.4H27V13.5L32.5 18Z"
              fill="url(#oc-mv-body)"
              stroke="#2a1f14"
              strokeWidth="1.7"
              strokeLinejoin="round"
            />
          </g>
          <MiniOptiCamEmblem cx={18} cy={18} r={4.6} spinClass="oc-spin-slow" />
        </svg>
      );

    case 'ew-resize':
    case 'ns-resize':
    case 'nwse-resize':
    case 'nesw-resize': {
      const deg =
        kind === 'ew-resize'
          ? 0
          : kind === 'ns-resize'
            ? 90
            : kind === 'nwse-resize'
              ? 45
              : -45;
      return (
        <svg className="oc-svg" width="36" height="36" viewBox="0 0 36 36" fill="none" aria-hidden="true">
          <CursorDefs prefix={`oc-rs-${deg}`} />
          <g transform={`rotate(${deg} 18 18)`}>
            <g className="oc-nudge-x">
              <path
                d="M3.2 18L10.2 12.2V15.8H25.8V12.2L32.8 18L25.8 23.8V20.2H10.2V23.8L3.2 18Z"
                fill={`url(#oc-rs-${deg}-body)`}
                stroke="#2a1f14"
                strokeWidth="1.9"
                strokeLinejoin="round"
              />
              <path
                d="M6.2 17.5L9.5 14.8V16.8H26.5V14.8L29.8 17.5"
                stroke={`url(#oc-rs-${deg}-highlight)`}
                strokeWidth="1.2"
                strokeLinecap="round"
              />
            </g>
          </g>
          <MiniOptiCamEmblem cx={18} cy={18} r={4.2} spinClass="oc-spin-slow" />
        </svg>
      );
    }

    case 'not-allowed':
      return (
        <svg className="oc-svg" width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
          <CursorDefs prefix="oc-na" />
          <circle cx="16" cy="16" r="11.5" fill="url(#oc-na-fail)" stroke="#2a1f14" strokeWidth="2.1" />
          <MiniOptiCamEmblem cx={16} cy={16} r={5.4} spinClass="oc-spin-slow" />
          <line x1="8.6" y1="8.6" x2="23.4" y2="23.4" stroke="#fffdf8" strokeWidth="2.6" strokeLinecap="round" />
        </svg>
      );

    case 'wait':
      return (
        <svg className="oc-svg" width="36" height="36" viewBox="0 0 36 36" fill="none" aria-hidden="true">
          <CursorDefs prefix="oc-wt" />
          <circle cx="18" cy="18" r="12.5" fill="url(#oc-wt-body)" stroke="#2a1f14" strokeWidth="2" />
          <MiniOptiCamEmblem cx={18} cy={18} r={7.6} spinClass="oc-spin-fast" />
        </svg>
      );

    case 'progress':
      return (
        <svg className="oc-svg" width="38" height="38" viewBox="0 0 38 38" fill="none" aria-hidden="true">
          <CursorDefs prefix="oc-prg" />
          <path
            d="M4.2 3.2C3.6 3.5 3.4 4.2 3.6 4.9L9.6 27.6C9.9 28.5 11.1 28.7 11.6 27.9C13.8 24.6 17.7 21.8 25.3 19.6C26.2 19.3 26.3 18.1 25.5 17.6L5.6 3.3C5.1 3.0 4.6 3.0 4.2 3.2Z"
            fill="url(#oc-prg-body)"
            stroke="#2a1f14"
            strokeWidth="2"
            strokeLinejoin="round"
          />
          <circle cx="26.5" cy="27.5" r="7.5" fill="url(#oc-prg-body)" stroke="#2a1f14" strokeWidth="1.7" />
          <MiniOptiCamEmblem cx={26.5} cy={27.5} r={4.8} spinClass="oc-spin-fast" />
        </svg>
      );

    case 'zoom-in':
    case 'zoom-out':
      return (
        <svg className="oc-svg" width="34" height="34" viewBox="0 0 34 34" fill="none" aria-hidden="true">
          <CursorDefs prefix={`oc-${kind}`} />
          <path d="M22.2 22.2L29.5 29.5" stroke="#2a1f14" strokeWidth="4.6" strokeLinecap="round" />
          <path d="M22.2 22.2L29.5 29.5" stroke="#765d42" strokeWidth="2.4" strokeLinecap="round" />
          <circle cx="15" cy="15" r="10.2" fill={`url(#oc-${kind}-body)`} stroke="#2a1f14" strokeWidth="2.1" />
          <g className="oc-spin-slow" style={{ transformOrigin: '15px 15px' }}>
            <circle cx="15" cy="15" r="6.8" stroke="#fffdf8" strokeWidth="1.15" strokeDasharray="5 4.8" strokeOpacity="0.8" />
          </g>
          <path
            d={kind === 'zoom-in' ? 'M11.6 15H18.4M15 11.6V18.4' : 'M11.6 15H18.4'}
            stroke="#fffdf8"
            strokeWidth="2.1"
            strokeLinecap="round"
          />
        </svg>
      );
  }
}

interface Ripple {
  id: number;
  x: number;
  y: number;
}

/**
 * Global custom OptiCam Studio mouse cursor overlay.
 * - Active only on fine-pointer desktop devices (`(hover: hover) and (pointer: fine)`).
 * - Zero-rerender pointer tracking via `translate3d` on a DOM ref.
 * - Covers all 16 web/CAD cursor states with sculpted bronze/ivory glyphs and the
 *   animated OptiCam optical aperture symbol.
 */
export function OptiCamCursor() {
  const [enabled, setEnabled] = useState(false);
  const [visible, setVisible] = useState(false);
  const [kind, setKind] = useState<CursorKind>('default');
  const [pressed, setPressed] = useState(false);
  const [ripples, setRipples] = useState<Ripple[]>([]);

  const hostRef = useRef<HTMLDivElement | null>(null);
  const posRef = useRef({ x: -100, y: -100 });
  const visibleRef = useRef(false);
  const kindRef = useRef<CursorKind>('default');
  const rippleIdRef = useRef(0);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(hover: hover) and (pointer: fine)');
    const sync = () => setEnabled(mq.matches);
    sync();
    mq.addEventListener?.('change', sync);
    return () => mq.removeEventListener?.('change', sync);
  }, []);

  useEffect(() => {
    if (typeof document === 'undefined') return;
    if (!enabled) {
      document.documentElement.classList.remove('opticam-cursor-active');
      return;
    }

    document.documentElement.classList.add('opticam-cursor-active');

    const updateKindFromTarget = (target: EventTarget | null) => {
      const next = resolveCursorKind(target);
      if (next !== kindRef.current) {
        kindRef.current = next;
        setKind(next);
      }
    };

    const moveHost = (x: number, y: number) => {
      posRef.current.x = x;
      posRef.current.y = y;
      if (hostRef.current) {
        hostRef.current.style.transform = `translate3d(${x}px, ${y}px, 0)`;
      }
      if (!visibleRef.current) {
        visibleRef.current = true;
        setVisible(true);
      }
    };

    const onPointerMove = (e: PointerEvent) => {
      if (e.pointerType && e.pointerType !== 'mouse') return;
      moveHost(e.clientX, e.clientY);
      updateKindFromTarget(e.target);
    };

    const onPointerDown = (e: PointerEvent) => {
      if (e.pointerType && e.pointerType !== 'mouse') return;
      moveHost(e.clientX, e.clientY);
      setPressed(true);
      // Re-resolve on next microtask to catch state changes like grab -> grabbing
      queueMicrotask(() => {
        const el = document.elementFromPoint(posRef.current.x, posRef.current.y);
        updateKindFromTarget(el ?? e.target);
      });
      const id = ++rippleIdRef.current;
      setRipples((prev) => [...prev.slice(-3), { id, x: e.clientX, y: e.clientY }]);
      window.setTimeout(() => {
        setRipples((prev) => prev.filter((r) => r.id !== id));
      }, 340);
    };

    const onPointerUp = (e: PointerEvent) => {
      if (e.pointerType && e.pointerType !== 'mouse') return;
      setPressed(false);
      queueMicrotask(() => {
        const el = document.elementFromPoint(posRef.current.x, posRef.current.y);
        updateKindFromTarget(el ?? e.target);
      });
    };

    const hide = () => {
      if (visibleRef.current) {
        visibleRef.current = false;
        setVisible(false);
      }
      setPressed(false);
    };

    const onMouseOut = (e: MouseEvent) => {
      if (!e.relatedTarget) hide();
    };

    window.addEventListener('pointermove', onPointerMove, { passive: true, capture: true });
    window.addEventListener('pointerdown', onPointerDown, { passive: true, capture: true });
    window.addEventListener('pointerup', onPointerUp, { passive: true, capture: true });
    window.addEventListener('blur', hide);
    document.addEventListener('mouseout', onMouseOut);

    return () => {
      document.documentElement.classList.remove('opticam-cursor-active');
      window.removeEventListener('pointermove', onPointerMove, { capture: true });
      window.removeEventListener('pointerdown', onPointerDown, { capture: true });
      window.removeEventListener('pointerup', onPointerUp, { capture: true });
      window.removeEventListener('blur', hide);
      document.removeEventListener('mouseout', onMouseOut);
    };
  }, [enabled]);

  if (!enabled) return null;

  const [hotX, hotY] = CURSOR_HOTSPOTS[kind];

  return (
    <>
      <div
        ref={hostRef}
        className={`opticam-cursor-layer${visible ? ' is-visible' : ''}${pressed ? ' is-pressed' : ''}`}
        data-cursor-kind={kind}
        aria-hidden="true"
      >
        <div
          className="opticam-cursor-anchor"
          style={{ transform: `translate3d(${-hotX}px, ${-hotY}px, 0)` }}
        >
          <div
            className="opticam-cursor-motion"
            style={{ transformOrigin: `${hotX}px ${hotY}px` }}
          >
            <CursorGlyph kind={kind} />
          </div>
        </div>
      </div>

      {ripples.map((r) => (
        <span
          key={r.id}
          className="opticam-cursor-ripple"
          style={{ left: r.x, top: r.y }}
          aria-hidden="true"
        />
      ))}
    </>
  );
}
