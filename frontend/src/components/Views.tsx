import { useCallback, useEffect, useMemo, useState } from 'react';
import { api, asArray } from '../api';
import {
  formatDate,
  formatScore,
  humanize,
  isRecord,
  looksLocalExtractive,
  riskTone,
  statusTone,
} from '../format';
import type { CaseSummary, Evaluation } from '../types';
import { Badge, EmptyState, ErrorBox, GenericTable, Loading, MetricCards, Section, ValueView } from './ui';

/* ---------------------------------- Cases --------------------------------- */

export function CasesView({
  apiKey,
  onOpenCase,
  refreshSignal,
}: {
  apiKey: string;
  onOpenCase: (id: string) => void;
  refreshSignal: number;
}) {
  const [cases, setCases] = useState<CaseSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [companyName, setCompanyName] = useState('');
  const [contactEmail, setContactEmail] = useState('');
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setCases(asArray<CaseSummary>(await api.listCases(apiKey), ['cases']));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load cases.');
    } finally {
      setLoading(false);
    }
  }, [apiKey]);

  useEffect(() => {
    void load();
  }, [load, refreshSignal]);

  const statuses = useMemo(() => [...new Set(cases.map((c) => c.status))].sort(), [cases]);
  const visible = cases.filter((c) => {
    const matchesQuery =
      !query.trim() ||
      `${c.company_name} ${c.contact_email} ${c.id}`.toLowerCase().includes(query.trim().toLowerCase());
    return matchesQuery && (statusFilter === 'all' || c.status === statusFilter);
  });
  const pending = cases.filter((c) => c.status.toLowerCase().includes('pending')).length;
  const highRisk = cases.filter((c) => ['high', 'critical'].includes((c.risk_band || '').toLowerCase())).length;
  const decided = cases.filter((c) =>
    ['approved', 'rejected'].includes(c.status.toLowerCase()),
  ).length;

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h2>Cases</h2>
          <p className="muted">Company onboarding cases, from document upload to human decision.</p>
        </div>
        <button type="button" className="btn btn-secondary" onClick={() => void load()} disabled={loading}>
          Refresh
        </button>
      </div>

      <div className="stat-row">
        <div className="stat-card"><span className="metric-label">Total cases</span><span className="stat-value">{cases.length}</span></div>
        <div className="stat-card"><span className="metric-label">Pending review</span><span className="stat-value">{pending}</span></div>
        <div className="stat-card"><span className="metric-label">High or critical risk</span><span className="stat-value">{highRisk}</span></div>
        <div className="stat-card"><span className="metric-label">Decided</span><span className="stat-value">{decided}</span></div>
      </div>

      <Section title="New case" description="Create a case, then open it to upload documents and run processing.">
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            setCreating(true);
            setCreateError(null);
            void (async () => {
              try {
                const created = await api.createCase(apiKey, companyName.trim(), contactEmail.trim());
                setCompanyName('');
                setContactEmail('');
                if (created?.id) onOpenCase(created.id);
                else await load();
              } catch (err) {
                setCreateError(err instanceof Error ? err.message : 'Could not create the case.');
              } finally {
                setCreating(false);
              }
            })();
          }}
        >
          <div className="field grow">
            <label htmlFor="company-name">Company name</label>
            <input
              id="company-name"
              value={companyName}
              onChange={(e) => setCompanyName(e.target.value)}
              placeholder="e.g. Fjord Analytics AS (fictional)"
              required
            />
          </div>
          <div className="field grow">
            <label htmlFor="contact-email">Contact email</label>
            <input
              id="contact-email"
              type="email"
              value={contactEmail}
              onChange={(e) => setContactEmail(e.target.value)}
              placeholder="compliance@example.com"
              required
            />
          </div>
          <button type="submit" className="btn btn-primary align-end" disabled={creating || !companyName.trim() || !contactEmail.trim()}>
            {creating ? 'Creating…' : 'Create case'}
          </button>
        </form>
        {createError && <div className="banner banner-error" role="alert">{createError}</div>}
      </Section>

      <Section title="All cases">
        <div className="toolbar">
          <div className="field grow">
            <label htmlFor="case-search">Search</label>
            <input
              id="case-search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Company, email or case ID"
            />
          </div>
          <div className="field">
            <label htmlFor="status-filter">Status</label>
            <select id="status-filter" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="all">All statuses</option>
              {statuses.map((s) => (
                <option key={s} value={s}>{humanize(s)}</option>
              ))}
            </select>
          </div>
        </div>

        {loading ? (
          <Loading label="Loading cases…" />
        ) : error ? (
          <ErrorBox message={error} onRetry={() => void load()} />
        ) : visible.length === 0 ? (
          <EmptyState title={cases.length === 0 ? 'No cases yet' : 'No cases match'}>
            {cases.length === 0
              ? 'Create the first case above to see the pipeline in action.'
              : 'Try a different search or status filter.'}
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table table-clickable">
              <thead>
                <tr><th>Company</th><th>Status</th><th>Risk</th><th>Created</th><th>Updated</th><th aria-label="Open" /></tr>
              </thead>
              <tbody>
                {visible.map((c) => (
                  <tr key={c.id} onClick={() => onOpenCase(c.id)} tabIndex={0}
                    onKeyDown={(e) => { if (e.key === 'Enter') onOpenCase(c.id); }}>
                    <td>
                      <span className="cell-strong">{c.company_name}</span>
                      <span className="muted small block">{c.contact_email}</span>
                    </td>
                    <td><Badge tone={statusTone(c.status)}>{humanize(c.status)}</Badge></td>
                    <td>
                      {c.risk_band ? (
                        <span className="badge-row">
                          <Badge tone={riskTone(c.risk_band)}>{humanize(c.risk_band)}</Badge>
                          {c.risk_score !== null && <span className="muted small">{formatScore(c.risk_score)}/100</span>}
                        </span>
                      ) : (
                        <span className="muted">Not assessed</span>
                      )}
                    </td>
                    <td className="muted small">{formatDate(c.created_at)}</td>
                    <td className="muted small">{formatDate(c.updated_at)}</td>
                    <td className="chevron" aria-hidden="true">›</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
    </div>
  );
}

/* -------------------------------- Approvals -------------------------------- */

export function ApprovalsView({
  apiKey,
  onOpenCase,
  refreshSignal,
}: {
  apiKey: string;
  onOpenCase: (id: string) => void;
  refreshSignal: number;
}) {
  const [queue, setQueue] = useState<CaseSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setQueue(asArray<CaseSummary>(await api.approvals(apiKey), ['cases', 'approvals']));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load the approval queue.');
    } finally {
      setLoading(false);
    }
  }, [apiKey]);

  useEffect(() => {
    void load();
  }, [load, refreshSignal]);

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h2>Approvals</h2>
          <p className="muted">
            Cases that finished processing and are waiting for a human decision. Nothing here is approved automatically.
          </p>
        </div>
        <button type="button" className="btn btn-secondary" onClick={() => void load()} disabled={loading}>
          Refresh
        </button>
      </div>

      <Section title={`Review queue${loading ? '' : ` (${queue.length})`}`}>
        {loading ? (
          <Loading label="Loading approval queue…" />
        ) : error ? (
          <ErrorBox message={error} onRetry={() => void load()} />
        ) : queue.length === 0 ? (
          <EmptyState title="Queue is empty">
            No cases are waiting for review. Process a case and it will appear here once it reaches pending review.
          </EmptyState>
        ) : (
          <ul className="queue-list">
            {queue.map((c) => (
              <li key={c.id} className="queue-item">
                <div className="queue-main">
                  <span className="cell-strong">{c.company_name}</span>
                  <span className="muted small">
                    {c.contact_email} · Waiting since {formatDate(c.updated_at)}
                  </span>
                </div>
                <div className="badge-row">
                  {c.risk_band ? (
                    <Badge tone={riskTone(c.risk_band)}>
                      {humanize(c.risk_band)} risk{c.risk_score !== null ? ` · ${formatScore(c.risk_score)}/100` : ''}
                    </Badge>
                  ) : (
                    <Badge>No risk band</Badge>
                  )}
                  <Badge tone={statusTone(c.status)}>{humanize(c.status)}</Badge>
                  <button type="button" className="btn btn-primary" onClick={() => onOpenCase(c.id)}>
                    Review case
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}

/* ------------------------------- Evaluations ------------------------------- */

function JudgePanel({ judge }: { judge: unknown }) {
  if (judge === null || judge === undefined) {
    return <EmptyState title="No judge output recorded for this run" />;
  }
  const serialized = typeof judge === 'string' ? judge : JSON.stringify(judge);
  const local = looksLocalExtractive(serialized);
  return (
    <div className="stack-sm">
      {local ? (
        <div className="banner banner-warning" role="note">
          Honest label: this judge output comes from local extractive / heuristic mode. It is not a live LLM
          judgement and should be read as a deterministic placeholder until a real model provider is configured.
        </div>
      ) : (
        <div className="banner banner-info" role="note">
          Judge output as reported by the backend. Treat scores as model judgement, not ground truth.
        </div>
      )}
      {typeof judge === 'string' ? <p>{judge}</p> : <ValueView value={judge} />}
    </div>
  );
}

export function EvaluationsView({ apiKey }: { apiKey: string }) {
  const [evaluations, setEvaluations] = useState<Evaluation[]>([]);
  const [selected, setSelected] = useState<Evaluation | null>(null);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [runName, setRunName] = useState('baseline');
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setEvaluations(asArray<Evaluation>(await api.listEvaluations(apiKey), ['evaluations']));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load evaluations.');
    } finally {
      setLoading(false);
    }
  }, [apiKey]);

  useEffect(() => {
    void load();
  }, [load]);

  async function openEvaluation(id: string) {
    setDetailLoading(true);
    setRunError(null);
    try {
      setSelected(await api.getEvaluation(apiKey, id));
    } catch (err) {
      setRunError(err instanceof Error ? err.message : 'Could not load that evaluation.');
    } finally {
      setDetailLoading(false);
    }
  }

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h2>Evaluations</h2>
          <p className="muted">Offline quality runs over fictional labelled cases, with judge output labelled honestly.</p>
        </div>
        <button type="button" className="btn btn-secondary" onClick={() => void load()} disabled={loading}>
          Refresh
        </button>
      </div>

      <Section title="Run evaluation" description="Runs the labelled evaluation set on the backend and records metrics plus judge output.">
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            setRunning(true);
            setRunError(null);
            void (async () => {
              try {
                const run = await api.runEvaluation(apiKey, runName.trim() || 'baseline');
                await load();
                if (run?.id) setSelected(run.metrics || run.llm_judge ? run : await api.getEvaluation(apiKey, run.id));
              } catch (err) {
                setRunError(err instanceof Error ? err.message : 'The evaluation run failed.');
              } finally {
                setRunning(false);
              }
            })();
          }}
        >
          <div className="field grow">
            <label htmlFor="eval-name">Run name</label>
            <input id="eval-name" value={runName} onChange={(e) => setRunName(e.target.value)} placeholder="baseline" />
          </div>
          <button type="submit" className="btn btn-primary align-end" disabled={running}>
            {running ? 'Running evaluation…' : 'Run evaluation'}
          </button>
        </form>
        {running && <p className="muted small" role="status">Scoring labelled cases on the backend…</p>}
        {runError && <div className="banner banner-error" role="alert">{runError}</div>}
      </Section>

      <div className="grid-2 grid-2-wide">
        <Section title="Past runs">
          {loading ? (
            <Loading label="Loading evaluations…" />
          ) : error ? (
            <ErrorBox message={error} onRetry={() => void load()} />
          ) : evaluations.length === 0 ? (
            <EmptyState title="No evaluation runs yet">Run the first evaluation above.</EmptyState>
          ) : (
            <ul className="queue-list">
              {evaluations.map((ev) => (
                <li key={ev.id} className={`queue-item${selected?.id === ev.id ? ' selected' : ''}`}>
                  <div className="queue-main">
                    <span className="cell-strong">{ev.name}</span>
                    <span className="muted small">{formatDate(ev.created_at)} · {ev.id}</span>
                  </div>
                  <button type="button" className="btn btn-secondary" onClick={() => void openEvaluation(ev.id)} disabled={detailLoading}>
                    View
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title={selected ? `Run: ${selected.name}` : 'Run detail'}>
          {detailLoading ? (
            <Loading label="Loading run detail…" />
          ) : !selected ? (
            <EmptyState title="No run selected">Pick a past run, or start a new evaluation.</EmptyState>
          ) : (
            <div className="stack">
              <p className="muted small">Created {formatDate(selected.created_at)} · {selected.id}</p>
              <div>
                <h4 className="subhead">Metrics</h4>
                <MetricCards payload={selected.metrics ?? {}} emptyText="No metrics recorded for this run" />
              </div>
              <div>
                <h4 className="subhead">LLM judge</h4>
                <JudgePanel judge={selected.llm_judge} />
              </div>
            </div>
          )}
        </Section>
      </div>
    </div>
  );
}

/* ------------------------------ Observability ------------------------------ */

interface ObsState {
  summary: unknown;
  traces: unknown;
  drift: unknown;
  errors: Record<string, string>;
}

export function ObservabilityView({ apiKey }: { apiKey: string }) {
  const [state, setState] = useState<ObsState | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    const [summary, traces, drift] = await Promise.allSettled([
      api.observabilitySummary(apiKey),
      api.observabilityTraces(apiKey),
      api.observabilityDrift(apiKey),
    ]);
    const errors: Record<string, string> = {};
    const unwrap = (result: PromiseSettledResult<unknown>, key: string) => {
      if (result.status === 'fulfilled') return result.value;
      errors[key] = result.reason instanceof Error ? result.reason.message : 'Request failed.';
      return null;
    };
    setState({
      summary: unwrap(summary, 'summary'),
      traces: unwrap(traces, 'traces'),
      drift: unwrap(drift, 'drift'),
      errors,
    });
    setLoading(false);
  }, [apiKey]);

  useEffect(() => {
    void load();
  }, [load]);

  const traceRows = asArray<Record<string, unknown>>(state?.traces, ['traces']).filter(isRecord);
  const driftRows = asArray<Record<string, unknown>>(state?.drift, ['checks', 'metrics', 'drift']).filter(isRecord);
  const driftIsObject = isRecord(state?.drift) && driftRows.length === 0;

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h2>Observability</h2>
          <p className="muted">Pipeline volume, latency, quality signals and drift against configured thresholds.</p>
        </div>
        <button type="button" className="btn btn-secondary" onClick={() => void load()} disabled={loading}>
          Refresh
        </button>
      </div>

      {loading && !state ? (
        <Loading label="Loading observability data…" />
      ) : (
        <>
          <Section title="Summary">
            {state?.errors.summary ? (
              <ErrorBox message={state.errors.summary} onRetry={() => void load()} />
            ) : (
              <MetricCards payload={state?.summary ?? {}} emptyText="No summary data yet — process a case first" />
            )}
          </Section>

          <Section title="Drift and quality thresholds" description="Current quality signals compared with the thresholds the backend enforces.">
            {state?.errors.drift ? (
              <ErrorBox message={state.errors.drift} onRetry={() => void load()} />
            ) : driftRows.length > 0 ? (
              <GenericTable
                rows={driftRows}
                preferredKeys={['metric', 'name', 'signal', 'current', 'value', 'threshold', 'limit', 'status', 'state', 'detail']}
                emptyText="No drift checks reported"
              />
            ) : driftIsObject ? (
              <div className="stack-sm">
                <MetricCards payload={state?.drift} emptyText="No drift data reported" />
                <ValueView value={state?.drift} compact />
              </div>
            ) : (
              <EmptyState title="No drift data yet">Drift signals appear once cases have been processed.</EmptyState>
            )}
          </Section>

          <Section title="Traces" description="Recent pipeline traces recorded by the backend.">
            {state?.errors.traces ? (
              <ErrorBox message={state.errors.traces} onRetry={() => void load()} />
            ) : (
              <GenericTable
                rows={traceRows}
                preferredKeys={['trace_id', 'id', 'operation', 'name', 'action', 'status', 'duration_ms', 'latency_ms', 'case_id', 'provider', 'model', 'created_at', 'timestamp']}
                emptyText="No traces yet — process a case to generate one"
              />
            )}
          </Section>
        </>
      )}
    </div>
  );
}
