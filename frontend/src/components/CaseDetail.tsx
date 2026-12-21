import { useCallback, useEffect, useRef, useState } from 'react';
import { api, asArray } from '../api';
import {
  asPercent,
  formatBytes,
  formatDate,
  formatScore,
  humanize,
  riskTone,
  severityTone,
  statusTone,
} from '../format';
import { DOC_TYPES, type AuditEntry, type CaseDetail as CaseDetailType, type DecisionKind, type DocType } from '../types';
import { Badge, ConfidenceBar, EmptyState, ErrorBox, Loading, Section, ValueView } from './ui';

const STEPS = ['Submitted', 'Extracting', 'Verifying', 'Risk assessed', 'Pending review', 'Decision'];

function stepIndex(status: string, hasDecision: boolean): number {
  const s = status.toLowerCase();
  if (hasDecision || ['approved', 'rejected', 'more_information_requested', 'decided', 'completed'].includes(s)) return 5;
  if (['pending_review', 'pending review', 'in_review', 'awaiting_review'].includes(s)) return 4;
  if (['risk_assessed', 'risk assessed', 'assessed'].includes(s)) return 3;
  if (['verifying', 'verification'].includes(s)) return 2;
  if (['extracting', 'extraction', 'processing'].includes(s)) return 1;
  return 0;
}

function Stepper({ status, hasDecision }: { status: string; hasDecision: boolean }) {
  const current = stepIndex(status, hasDecision);
  const failed = /fail|error/.test(status.toLowerCase());
  return (
    <ol className="stepper" aria-label={`Case progress: ${humanize(status)}`}>
      {STEPS.map((step, i) => {
        const state = failed && i === current ? 'failed' : i < current || (i === current && hasDecision) ? 'done' : i === current ? 'current' : 'todo';
        return (
          <li key={step} className={`step step-${state}`} aria-current={i === current ? 'step' : undefined}>
            <span className="step-dot" aria-hidden="true">
              {state === 'done' ? (
                <svg viewBox="0 0 12 12" width="12" height="12"><path d="M2 6.5 4.8 9 10 3" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
              ) : (
                i + 1
              )}
            </span>
            <span className="step-label">{step}</span>
          </li>
        );
      })}
    </ol>
  );
}

function RiskGauge({ score, band }: { score: number; band: string }) {
  const percent = asPercent(score) ?? 0;
  const arcLength = Math.PI * 60;
  const tone = riskTone(band);
  return (
    <div className="gauge">
      <svg viewBox="0 0 140 84" role="img" aria-label={`Risk score ${formatScore(score)} out of 100, ${humanize(band)} band`}>
        <path d="M 10 74 A 60 60 0 0 1 130 74" fill="none" className="gauge-track" strokeWidth="12" strokeLinecap="round" />
        <path
          d="M 10 74 A 60 60 0 0 1 130 74"
          fill="none"
          className={`gauge-fill gauge-${tone}`}
          strokeWidth="12"
          strokeLinecap="round"
          strokeDasharray={`${(percent / 100) * arcLength} ${arcLength}`}
        />
      </svg>
      <div className="gauge-center">
        <span className="gauge-score">{formatScore(score)}</span>
        <span className="gauge-scale">/ 100</span>
      </div>
      <Badge tone={tone}>{humanize(band)} risk</Badge>
    </div>
  );
}

export default function CaseDetail({
  apiKey,
  caseId,
  onBack,
  onChanged,
}: {
  apiKey: string;
  caseId: string;
  onBack: () => void;
  onChanged?: () => void;
}) {
  const [detail, setDetail] = useState<CaseDetailType | null>(null);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [auditError, setAuditError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<'upload' | 'process' | 'decision' | null>(null);

  const [file, setFile] = useState<File | null>(null);
  const [docType, setDocType] = useState<DocType>('registration_certificate');
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [decision, setDecision] = useState<DecisionKind>('approved');
  const [reviewer, setReviewer] = useState('');
  const [rationale, setRationale] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getCase(apiKey, caseId);
      setDetail({
        ...data,
        documents: data.documents ?? [],
        extracted_fields: data.extracted_fields ?? [],
        policy_citations: data.policy_citations ?? [],
        guardian_decisions: data.guardian_decisions ?? [],
        verification: data.verification ?? null,
        risk: data.risk ?? null,
        decision: data.decision ?? null,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load this case.');
    } finally {
      setLoading(false);
    }
    try {
      const entries = await api.caseAudit(apiKey, caseId);
      setAudit(asArray<AuditEntry>(entries, ['audit', 'entries']));
      setAuditError(null);
    } catch (err) {
      setAuditError(err instanceof Error ? err.message : 'Could not load the audit trail.');
    }
  }, [apiKey, caseId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function runAction(kind: 'upload' | 'process' | 'decision', action: () => Promise<string>) {
    setBusy(kind);
    setActionError(null);
    setNotice(null);
    try {
      const message = await action();
      await load();
      onChanged?.();
      setNotice(message);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'The action failed.');
    } finally {
      setBusy(null);
    }
  }

  if (loading && !detail) return <Loading label="Loading case…" />;
  if (error && !detail) {
    return (
      <>
        <button type="button" className="btn btn-ghost back-btn" onClick={onBack}>← Back to cases</button>
        <ErrorBox message={error} onRetry={() => void load()} />
      </>
    );
  }
  if (!detail) return null;

  const status = detail.status.toLowerCase();
  const pendingReview = ['pending_review', 'pending review', 'in_review', 'awaiting_review'].includes(status);
  const finalDecision =
    detail.decision !== null && detail.decision.decision.toLowerCase() !== 'more_information_requested';
  const injectionCount = detail.documents.filter((d) => d.injection_detected).length;

  return (
    <div className="stack">
      <div>
        <button type="button" className="btn btn-ghost back-btn" onClick={onBack}>← Back to cases</button>
        <div className="page-head">
          <div>
            <h2>{detail.company_name}</h2>
            <p className="muted">
              {detail.contact_email} · Case {detail.id} · Created {formatDate(detail.created_at)} · Updated{' '}
              {formatDate(detail.updated_at)}
            </p>
          </div>
          <div className="badge-row">
            <Badge tone={statusTone(detail.status)}>{humanize(detail.status)}</Badge>
            {detail.risk_band && <Badge tone={riskTone(detail.risk_band)}>{humanize(detail.risk_band)} risk</Badge>}
            {injectionCount > 0 && (
              <Badge tone="danger">
                {injectionCount} document{injectionCount === 1 ? '' : 's'} flagged for injection
              </Badge>
            )}
          </div>
        </div>
        <div className="card stepper-card">
          <Stepper status={detail.status} hasDecision={detail.decision !== null} />
          {/fail|error/.test(status) && (
            <p className="inline-warning">
              Processing reported a failure state. Check the audit trail below, then run processing again.
            </p>
          )}
        </div>
      </div>

      {notice && <div className="banner banner-success" role="status">{notice}</div>}
      {actionError && <div className="banner banner-error" role="alert">{actionError}</div>}

      {detail.decision && (
        <Section title="Decision record" description="Recorded by a human reviewer. The platform never decides on its own.">
          <div className="decision-record">
            <Badge tone={statusTone(detail.decision.decision)}>{humanize(detail.decision.decision)}</Badge>
            <p>
              <strong>{detail.decision.reviewer}</strong> · {formatDate(detail.decision.decided_at)}
            </p>
            <p className="rationale">{detail.decision.rationale}</p>
            {detail.decision.decision.toLowerCase() === 'more_information_requested' && (
              <p className="muted">
                More information was requested, so documents can still be added and processing re-run.
              </p>
            )}
          </div>
        </Section>
      )}

      <div className="grid-2">
        <Section
          title="Documents"
          description="Source files supplied for this case. Flagged documents contained text that looked like an instruction injection and were treated as data, not instructions."
        >
          {detail.documents.length === 0 ? (
            <EmptyState title="No documents yet">Upload a registration certificate or similar document to begin.</EmptyState>
          ) : (
            <ul className="doc-list">
              {detail.documents.map((doc) => (
                <li key={doc.id} className="doc-item">
                  <div className="doc-main">
                    <span className="doc-name">{doc.filename}</span>
                    <span className="muted small">
                      {humanize(doc.doc_type)} · {formatBytes(doc.size_bytes)} · {formatDate(doc.uploaded_at)}
                    </span>
                  </div>
                  {doc.injection_detected ? (
                    <Badge tone="danger">Injection detected</Badge>
                  ) : (
                    <Badge tone="success">No injection</Badge>
                  )}
                </li>
              ))}
            </ul>
          )}

          {!finalDecision && (
            <form
              className="upload-form"
              onSubmit={(e) => {
                e.preventDefault();
                if (!file) return;
                const chosen = file;
                void runAction('upload', async () => {
                  await api.uploadDocument(apiKey, caseId, chosen, docType);
                  setFile(null);
                  if (fileInputRef.current) fileInputRef.current.value = '';
                  return `Uploaded ${chosen.name}. Run processing to extract and verify its contents.`;
                });
              }}
            >
              <div className="field">
                <label htmlFor="doc-file">Document file</label>
                <input
                  id="doc-file"
                  ref={fileInputRef}
                  type="file"
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                />
                {file && <span className="muted small">{file.name} · {formatBytes(file.size)}</span>}
              </div>
              <div className="field">
                <label htmlFor="doc-type">Document type</label>
                <select id="doc-type" value={docType} onChange={(e) => setDocType(e.target.value as DocType)}>
                  {DOC_TYPES.map((t) => (
                    <option key={t.value} value={t.value}>{t.label}</option>
                  ))}
                </select>
              </div>
              <button type="submit" className="btn btn-secondary" disabled={!file || busy !== null}>
                {busy === 'upload' ? 'Uploading…' : 'Upload document'}
              </button>
            </form>
          )}
        </Section>

        <Section
          title="Processing"
          description="Extraction, registry verification, policy retrieval and risk scoring run as one guarded pipeline. A human still makes the final decision."
        >
          <div className="stack-sm">
            <p className="muted">
              {detail.documents.length === 0
                ? 'Add at least one document before running processing.'
                : detail.extracted_fields.length > 0
                  ? 'This case has been processed. Re-running replaces extraction, verification and risk results.'
                  : 'Ready to process the uploaded documents.'}
            </p>
            {!finalDecision ? (
              <button
                type="button"
                className="btn btn-primary"
                disabled={detail.documents.length === 0 || busy !== null}
                onClick={() =>
                  void runAction('process', async () => {
                    await api.processCase(apiKey, caseId);
                    return 'Processing finished. Review the extracted fields, checks and risk breakdown below.';
                  })
                }
              >
                {busy === 'process' ? 'Processing…' : detail.extracted_fields.length > 0 ? 'Re-run processing' : 'Run processing'}
              </button>
            ) : (
              <p className="muted">This case has a final decision, so processing is locked.</p>
            )}
            {busy === 'process' && <p className="muted small" role="status">Extracting fields, verifying against the registry and scoring risk…</p>}
          </div>
        </Section>
      </div>

      <Section title="Extracted fields" description="Values read from the documents, with confidence and the source each value came from.">
        {detail.extracted_fields.length === 0 ? (
          <EmptyState title="Nothing extracted yet">Run processing after uploading documents.</EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>Field</th><th>Value</th><th>Confidence</th><th>Source</th></tr>
              </thead>
              <tbody>
                {detail.extracted_fields.map((f, i) => (
                  <tr key={`${f.field}-${i}`}>
                    <td className="cell-strong">{humanize(f.field)}</td>
                    <td><ValueView value={f.value} /></td>
                    <td><ConfidenceBar percent={asPercent(f.confidence)} /></td>
                    <td className="muted small">
                      {f.source_document ?? '—'}
                      {f.source_ref ? <><br />{f.source_ref}</> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <div className="grid-2">
        <Section title="Verification" description="Checks against the company registry and internal consistency rules.">
          {!detail.verification ? (
            <EmptyState title="Not verified yet">Verification runs as part of processing.</EmptyState>
          ) : (
            <div className="stack-sm">
              <div className="registry-row">
                <span className="cell-strong">Registry match</span>
                {typeof detail.verification.registry_match === 'boolean' ? (
                  <Badge tone={detail.verification.registry_match ? 'success' : 'danger'}>
                    {detail.verification.registry_match ? 'Matched' : 'No match'}
                  </Badge>
                ) : (
                  <ValueView value={detail.verification.registry_match} compact />
                )}
              </div>
              {detail.verification.checks.length === 0 ? (
                <EmptyState title="No checks recorded" />
              ) : (
                <ul className="check-list">
                  {detail.verification.checks.map((check, i) => (
                    <li key={`${check.name}-${i}`} className="check-item">
                      <div className="check-head">
                        <span className="cell-strong">{humanize(check.name)}</span>
                        <Badge tone={statusTone(check.status)}>{humanize(check.status)}</Badge>
                      </div>
                      {check.detail && <p className="muted">{check.detail}</p>}
                      {check.evidence !== null && check.evidence !== undefined && check.evidence !== '' && (
                        <div className="evidence"><ValueView value={check.evidence} compact /></div>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </Section>

        <Section title="Risk assessment" description="Score and the factors that contributed to it. Evidence is shown so a reviewer can challenge every point.">
          {!detail.risk ? (
            <EmptyState title="No risk score yet">Risk is assessed during processing.</EmptyState>
          ) : (
            <div className="risk-layout">
              <RiskGauge score={detail.risk.score} band={detail.risk.band} />
              <div className="risk-factors">
                {detail.risk.factors.length === 0 ? (
                  <EmptyState title="No risk factors recorded" />
                ) : (
                  <ul className="check-list">
                    {detail.risk.factors.map((factor, i) => (
                      <li key={`${factor.name}-${i}`} className="check-item">
                        <div className="check-head">
                          <span className="cell-strong">{humanize(factor.name)}</span>
                          <span className="badge-row">
                            <Badge tone={severityTone(factor.severity)}>{humanize(factor.severity)}</Badge>
                            <span className="points">{factor.points > 0 ? `+${factor.points}` : factor.points} pts</span>
                          </span>
                        </div>
                        {factor.evidence !== null && factor.evidence !== undefined && factor.evidence !== '' && (
                          <div className="evidence"><ValueView value={factor.evidence} compact /></div>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}
        </Section>
      </div>

      <Section title="Policy citations" description="Policy passages retrieved for this case, with retrieval scores.">
        {detail.policy_citations.length === 0 ? (
          <EmptyState title="No policy citations yet">Citations appear after processing retrieves relevant policy.</EmptyState>
        ) : (
          <ul className="citation-list">
            {detail.policy_citations.map((citation, i) => (
              <li key={`${citation.document}-${citation.chunk_id}-${i}`} className="citation-item">
                <div className="check-head">
                  <span className="cell-strong">{citation.document}</span>
                  <span className="badge-row">
                    <span className="muted small">Chunk {citation.chunk_id}</span>
                    <Badge tone="info">Score {citation.score.toFixed(3)}</Badge>
                  </span>
                </div>
                <ConfidenceBar percent={asPercent(citation.score)} />
                {citation.text.length > 320 ? (
                  <details>
                    <summary>Read passage</summary>
                    <p className="citation-text">{citation.text}</p>
                  </details>
                ) : (
                  <p className="citation-text">{citation.text}</p>
                )}
              </li>
            ))}
          </ul>
        )}
      </Section>

      <div className="grid-2">
        <Section title="Guardian decisions" description="Guardrail checks that allowed or blocked each pipeline action.">
          {detail.guardian_decisions.length === 0 ? (
            <EmptyState title="No guardian decisions yet">They are recorded when processing runs.</EmptyState>
          ) : (
            <ul className="check-list">
              {detail.guardian_decisions.map((g) => {
                const blocked = /block|deny|reject/.test(g.decision.toLowerCase());
                return (
                  <li key={g.id} className="check-item">
                    <div className="check-head">
                      <span className="cell-strong">{humanize(g.action)}</span>
                      <Badge tone={blocked ? 'danger' : 'success'}>{blocked ? 'Blocked' : 'Allowed'}</Badge>
                    </div>
                    {g.reason && <p className="muted">{g.reason}</p>}
                    <p className="muted small">
                      {g.actor ? `${g.actor} · ` : ''}{formatDate(g.created_at)}
                    </p>
                  </li>
                );
              })}
            </ul>
          )}
        </Section>

        <Section title="Audit timeline" description="Every recorded action on this case, oldest first.">
          {auditError ? (
            <ErrorBox message={auditError} onRetry={() => void load()} />
          ) : audit.length === 0 ? (
            <EmptyState title="No audit entries yet" />
          ) : (
            <ol className="timeline">
              {audit.map((entry) => (
                <li key={entry.id} className="timeline-item">
                  <span className="timeline-dot" aria-hidden="true" />
                  <div>
                    <p>
                      <span className="cell-strong">{humanize(entry.action)}</span>{' '}
                      <span className="muted small">by {entry.actor} · {formatDate(entry.created_at)}</span>
                    </p>
                    {entry.detail !== null && entry.detail !== undefined && entry.detail !== '' && (
                      <div className="evidence"><ValueView value={entry.detail} compact /></div>
                    )}
                  </div>
                </li>
              ))}
            </ol>
          )}
        </Section>
      </div>

      {pendingReview && (
        <Section
          title="Reviewer decision"
          description="A human decision is always required. The extracted data, checks and risk score above are evidence, not a verdict."
        >
          <form
            className="decision-form"
            onSubmit={(e) => {
              e.preventDefault();
              void runAction('decision', async () => {
                await api.decideCase(apiKey, caseId, decision, reviewer.trim(), rationale.trim());
                return `Decision recorded: ${humanize(decision)}.`;
              });
            }}
          >
            <fieldset className="decision-options">
              <legend>Decision</legend>
              {(
                [
                  { value: 'approved', label: 'Approve', hint: 'Onboard the company' },
                  { value: 'more_information_requested', label: 'Request information', hint: 'Ask for more evidence' },
                  { value: 'rejected', label: 'Reject', hint: 'Decline onboarding' },
                ] as { value: DecisionKind; label: string; hint: string }[]
              ).map((option) => (
                <label key={option.value} className={`decision-option${decision === option.value ? ' selected' : ''}`}>
                  <input
                    type="radio"
                    name="decision"
                    value={option.value}
                    checked={decision === option.value}
                    onChange={() => setDecision(option.value)}
                  />
                  <span className="cell-strong">{option.label}</span>
                  <span className="muted small">{option.hint}</span>
                </label>
              ))}
            </fieldset>
            <div className="grid-2">
              <div className="field">
                <label htmlFor="reviewer">Reviewer name</label>
                <input
                  id="reviewer"
                  value={reviewer}
                  onChange={(e) => setReviewer(e.target.value)}
                  placeholder="e.g. A. Reviewer"
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="rationale">Rationale</label>
                <textarea
                  id="rationale"
                  value={rationale}
                  onChange={(e) => setRationale(e.target.value)}
                  placeholder="Why is this the right decision, based on the evidence above?"
                  rows={3}
                  required
                />
              </div>
            </div>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={busy !== null || !reviewer.trim() || !rationale.trim()}
            >
              {busy === 'decision' ? 'Recording decision…' : 'Record decision'}
            </button>
          </form>
        </Section>
      )}
    </div>
  );
}
