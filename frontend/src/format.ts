/** Small display helpers shared across views. */

export function humanize(value: string | null | undefined): string {
  if (!value) return '—';
  const text = value.replace(/[_-]+/g, ' ').trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || Number.isNaN(bytes)) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

/** Confidence / similarity values may arrive as 0–1 fractions or 0–100. */
export function asPercent(value: number | null | undefined): number | null {
  if (value === null || value === undefined || Number.isNaN(value)) return null;
  const percent = value <= 1 ? value * 100 : value;
  return Math.max(0, Math.min(100, percent));
}

export function formatScore(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  const percent = asPercent(value);
  return percent === null ? '—' : `${Math.round(percent)}`;
}

export function formatNumber(value: number): string {
  if (Number.isInteger(value)) return value.toLocaleString('en-GB');
  return value.toLocaleString('en-GB', { maximumFractionDigits: 3 });
}

/** Metric values: rates stored as fractions read better as percentages. */
export function formatMetric(key: string, value: number): string {
  const rateLike = /(rate|accuracy|precision|recall|f1|coverage|ratio|share|percent)/i.test(key);
  if (rateLike && value >= 0 && value <= 1) return `${(value * 100).toFixed(1)}%`;
  return formatNumber(value);
}

export type Tone = 'neutral' | 'info' | 'success' | 'warning' | 'danger';

export function statusTone(status: string | null | undefined): Tone {
  const s = (status || '').toLowerCase();
  if (['approved', 'pass', 'passed', 'allow', 'allowed', 'ok', 'healthy', 'completed', 'complete', 'success', 'matched', 'match'].includes(s)) return 'success';
  if (['rejected', 'fail', 'failed', 'block', 'blocked', 'error', 'critical', 'denied'].includes(s)) return 'danger';
  if (['warn', 'warning', 'pending_review', 'pending review', 'more_information_requested', 'in_review', 'high'].includes(s)) return 'warning';
  if (['extracting', 'verifying', 'processing', 'running', 'risk_assessed'].includes(s)) return 'info';
  return 'neutral';
}

export function riskTone(band: string | null | undefined): Tone {
  const b = (band || '').toLowerCase();
  if (b === 'low') return 'success';
  if (b === 'medium' || b === 'moderate') return 'warning';
  if (b === 'high' || b === 'critical' || b === 'severe') return 'danger';
  return 'neutral';
}

export function severityTone(severity: string | null | undefined): Tone {
  const s = (severity || '').toLowerCase();
  if (s === 'low' || s === 'info') return 'info';
  if (s === 'medium' || s === 'moderate' || s === 'warn' || s === 'warning') return 'warning';
  if (s === 'high' || s === 'critical' || s === 'severe') return 'danger';
  return 'neutral';
}

/** True when a provider/model/judge label describes local, non-LLM operation. */
export function looksLocalExtractive(...labels: (string | null | undefined)[]): boolean {
  const joined = labels.filter(Boolean).join(' ').toLowerCase();
  return /(local|extractive|heuristic|rule[- ]based|mock|stub|offline|no[- ]llm|deterministic)/.test(joined);
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * Flatten a metrics/summary object into labelled scalar entries, descending
 * one or two levels into nested objects so grouped metrics still surface.
 */
export function flattenScalars(
  payload: unknown,
  prefix = '',
  depth = 0,
): { key: string; label: string; value: string | number | boolean }[] {
  if (!isRecord(payload)) return [];
  const out: { key: string; label: string; value: string | number | boolean }[] = [];
  for (const [key, value] of Object.entries(payload)) {
    const fullKey = prefix ? `${prefix}.${key}` : key;
    const label = prefix ? `${humanize(prefix)} · ${humanize(key)}` : humanize(key);
    if (typeof value === 'number' || typeof value === 'boolean' || typeof value === 'string') {
      out.push({ key: fullKey, label, value });
    } else if (isRecord(value) && depth < 2) {
      out.push(...flattenScalars(value, fullKey, depth + 1));
    } else if (Array.isArray(value)) {
      out.push({ key: fullKey, label, value: `${value.length} item${value.length === 1 ? '' : 's'}` });
    }
  }
  return out;
}
