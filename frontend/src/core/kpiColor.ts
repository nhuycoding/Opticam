const LIGHT_GREEN: [number, number, number] = [0x7c, 0xb8, 0x8a]; // #7cb88a at 90%
const PASS_GREEN: [number, number, number] = [0x2e, 0x64, 0x48];  // #2e6448 (--pass) at >= 95%

function toHex(channel: number): string {
  return Math.round(channel).toString(16).padStart(2, '0');
}

/**
 * Smoothly transitions Red KPI color from light green (#7cb88a) at 90%
 * to full pass green (#2e6448) at 95%+, returning null below 90% so callers use --fail.
 */
export function redKpiColor(pct: number): string | null {
  if (!Number.isFinite(pct) || pct < 90) return null;
  if (pct >= 95) return '#2e6448';
  const t = Math.max(0, Math.min(1, (pct - 90) / 5));
  const r = LIGHT_GREEN[0] + (PASS_GREEN[0] - LIGHT_GREEN[0]) * t;
  const g = LIGHT_GREEN[1] + (PASS_GREEN[1] - LIGHT_GREEN[1]) * t;
  const b = LIGHT_GREEN[2] + (PASS_GREEN[2] - LIGHT_GREEN[2]) * t;
  return `#${toHex(r)}${toHex(g)}${toHex(b)}`;
}

/** Returns localized status label matching the Red KPI 90%→95%+ smooth threshold. */
export function redKpiLabel(pct: number): string {
  if (pct >= 95) return 'ĐẠT';
  if (pct >= 90) return 'GẦN ĐẠT';
  return 'CẦN CẢI THIỆN';
}
