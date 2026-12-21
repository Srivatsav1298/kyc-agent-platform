import type { ReactNode } from 'react';
import { flattenScalars, formatMetric, humanize, isRecord, type Tone } from '../format';

export function Badge({ tone = 'neutral', children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="state-box" role="status">
      <span className="spinner" aria-hidden="true" />
      <p>{label}</p>
    </div>
  );
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="state-box state-error" role="alert">
      <p className="state-title">Something went wrong</p>
      <p>{message}</p>
      {onRetry && (
        <button type="button" className="btn btn-secondary" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="state-box">
      <p className="state-title">{title}</p>
      {children && <p>{children}</p>}
    </div>
  );
}

export function Section({
  title,
  description,
  actions,
  children,
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="card section">
      <div className="section-head">
        <div>
          <h3>{title}</h3>
          {description && <p className="muted">{description}</p>}
        </div>
        {actions}
      </div>
      {children}
    </section>
  );
}

/**
 * Render an open-ended API value readably: scalars inline, arrays of owners
 * (or similar) as a small list of labelled entries, objects as key/value rows.
 */
export function ValueView({ value, compact = false }: { value: unknown; compact?: boolean }) {
  if (value === null || value === undefined || value === '') {
    return <span className="muted">—</span>;
  }
  if (typeof value === 'boolean') {
    return <Badge tone={value ? 'success' : 'warning'}>{value ? 'Yes' : 'No'}</Badge>;
  }
  if (typeof value === 'number' || typeof value === 'string') {
    return <span>{String(value)}</span>;
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="muted">None</span>;
    if (value.every((item) => typeof item !== 'object' || item === null)) {
      return (
        <span className="chip-row">
          {value.map((item, i) => (
            <span className="chip" key={i}>
              {String(item)}
            </span>
          ))}
        </span>
      );
    }
    return (
      <ul className="value-list">
        {value.map((item, i) => (
          <li key={i}>
            <ValueView value={item} compact={compact} />
          </li>
        ))}
      </ul>
    );
  }
  if (isRecord(value)) {
    const entries = Object.entries(value).filter(([, v]) => v !== null && v !== undefined && v !== '');
    if (entries.length === 0) return <span className="muted">—</span>;
    return (
      <dl className={`kv-list${compact ? ' kv-compact' : ''}`}>
        {entries.map(([key, v]) => (
          <div className="kv-row" key={key}>
            <dt>{humanize(key)}</dt>
            <dd>
              <ValueView value={v} compact={compact} />
            </dd>
          </div>
        ))}
      </dl>
    );
  }
  return <span>{String(value)}</span>;
}

/** Grid of labelled scalar cards, used for metrics and observability summary. */
export function MetricCards({ payload, emptyText }: { payload: unknown; emptyText: string }) {
  const entries = flattenScalars(payload);
  if (entries.length === 0) return <EmptyState title={emptyText} />;
  return (
    <div className="metric-grid">
      {entries.map(({ key, label, value }) => (
        <div className="metric-card" key={key}>
          <span className="metric-label">{label}</span>
          <span className="metric-value">
            {typeof value === 'number' ? formatMetric(key, value) : String(value)}
          </span>
        </div>
      ))}
    </div>
  );
}

/**
 * Generic table for open-ended row payloads (traces, drift checks).
 * Preferred columns come first; remaining keys fill up to six columns.
 */
export function GenericTable({
  rows,
  preferredKeys,
  emptyText,
}: {
  rows: Record<string, unknown>[];
  preferredKeys: string[];
  emptyText: string;
}) {
  if (rows.length === 0) return <EmptyState title={emptyText} />;
  const seen: string[] = [];
  for (const row of rows) {
    for (const key of Object.keys(row)) {
      if (!seen.includes(key)) seen.push(key);
    }
  }
  const columns = [
    ...preferredKeys.filter((key) => seen.includes(key)),
    ...seen.filter((key) => !preferredKeys.includes(key)),
  ].slice(0, 6);
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            {columns.map((col) => (
              <th key={col}>{humanize(col)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {columns.map((col) => (
                <td key={col}>
                  <ValueView value={row[col]} compact />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ConfidenceBar({ percent }: { percent: number | null }) {
  if (percent === null) return <span className="muted">—</span>;
  const tone = percent >= 80 ? 'success' : percent >= 55 ? 'warning' : 'danger';
  return (
    <span className="confidence">
      <span className="confidence-track" aria-hidden="true">
        <span className={`confidence-fill fill-${tone}`} style={{ width: `${percent}%` }} />
      </span>
      <span className="confidence-label">{Math.round(percent)}%</span>
    </span>
  );
}
