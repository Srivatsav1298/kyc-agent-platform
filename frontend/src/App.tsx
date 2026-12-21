import { useCallback, useEffect, useState } from 'react';
import { API_BASE, DEMO_API_KEY_PLACEHOLDER, api, asArray, getStoredApiKey, storeApiKey } from './api';
import CaseDetail from './components/CaseDetail';
import { ApprovalsView, CasesView, EvaluationsView, ObservabilityView } from './components/Views';
import { looksLocalExtractive } from './format';
import type { CaseSummary, Health } from './types';

type View = 'cases' | 'approvals' | 'evaluations' | 'observability';

const NAV: { id: View; label: string; icon: JSX.Element }[] = [
  {
    id: 'cases',
    label: 'Cases',
    icon: (
      <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
      </svg>
    ),
  },
  {
    id: 'approvals',
    label: 'Approvals',
    icon: (
      <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M12 3l7 3v5c0 4.5-3 8.5-7 10-4-1.5-7-5.5-7-10V6z" />
        <path d="m9 12 2 2 4-4" />
      </svg>
    ),
  },
  {
    id: 'evaluations',
    label: 'Evaluations',
    icon: (
      <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M4 20V10M10 20V4M16 20v-8M22 20H2" />
      </svg>
    ),
  },
  {
    id: 'observability',
    label: 'Observability',
    icon: (
      <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M3 12h4l2.5-6 4 12L16 12h5" />
      </svg>
    ),
  },
];

export default function App() {
  const [view, setView] = useState<View>('cases');
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);
  const [apiKey, setApiKey] = useState<string>(() => getStoredApiKey());
  const [apiKeyDraft, setApiKeyDraft] = useState<string>(() => getStoredApiKey());
  const [showKey, setShowKey] = useState(false);
  const [keySaved, setKeySaved] = useState(false);
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [approvalCount, setApprovalCount] = useState<number | null>(null);
  const [refreshSignal, setRefreshSignal] = useState(0);

  const loadHealth = useCallback(async () => {
    try {
      setHealth(await api.health(apiKey));
      setHealthError(null);
    } catch (err) {
      setHealth(null);
      setHealthError(err instanceof Error ? err.message : 'API unreachable.');
    }
  }, [apiKey]);

  const loadApprovalCount = useCallback(async () => {
    try {
      setApprovalCount(asArray<CaseSummary>(await api.approvals(apiKey), ['cases', 'approvals']).length);
    } catch {
      setApprovalCount(null);
    }
  }, [apiKey]);

  useEffect(() => {
    void loadHealth();
    void loadApprovalCount();
  }, [loadHealth, loadApprovalCount, refreshSignal]);

  const localMode = health ? looksLocalExtractive(health.provider, health.model_label) : false;

  function openCase(id: string) {
    setSelectedCaseId(id);
    setView('cases');
  }

  function navigate(next: View) {
    setView(next);
    if (next === 'cases') setSelectedCaseId(null);
  }

  function applyApiKey() {
    const next = apiKeyDraft.trim() || DEMO_API_KEY_PLACEHOLDER;
    setApiKeyDraft(next);
    setApiKey(next);
    storeApiKey(next);
    setKeySaved(true);
    setRefreshSignal((n) => n + 1);
    window.setTimeout(() => setKeySaved(false), 2500);
  }

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 3l7 3v5c0 4.5-3 8.5-7 10-4-1.5-7-5.5-7-10V6z" />
              <path d="m9 12 2 2 4-4" />
            </svg>
          </span>
          <div>
            <p className="brand-name">KYC Agent Platform</p>
            <p className="brand-sub">Document checks with a human decision</p>
          </div>
        </div>

        <nav className="nav" aria-label="Primary">
          {NAV.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`nav-item${view === item.id ? ' active' : ''}`}
              aria-current={view === item.id ? 'page' : undefined}
              onClick={() => navigate(item.id)}
            >
              {item.icon}
              <span>{item.label}</span>
              {item.id === 'approvals' && approvalCount !== null && approvalCount > 0 && (
                <span className="nav-count" aria-label={`${approvalCount} awaiting review`}>{approvalCount}</span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-card">
          <p className="sidebar-card-title">
            <span className={`status-dot${health ? ' dot-ok' : ' dot-down'}`} aria-hidden="true" />
            API status
          </p>
          {health ? (
            <dl className="health-list">
              <div><dt>Status</dt><dd>{health.status}</dd></div>
              <div><dt>Provider</dt><dd>{health.provider}</dd></div>
              <div><dt>Model</dt><dd>{health.model_label}</dd></div>
              <div><dt>Version</dt><dd>{health.version}</dd></div>
            </dl>
          ) : (
            <p className="sidebar-note">{healthError ?? 'Checking API…'}</p>
          )}
          {health && localMode && (
            <p className="mode-note">
              Local extractive mode: deterministic extraction with no live LLM calls. Results are labelled as
              such wherever they appear.
            </p>
          )}
          <p className="sidebar-note">API base: {API_BASE}</p>
          <button type="button" className="btn btn-sidebar" onClick={() => void loadHealth()}>
            Recheck connection
          </button>
        </div>

        <div className="sidebar-card">
          <label className="sidebar-card-title" htmlFor="api-key">API key</label>
          <div className="key-row">
            <input
              id="api-key"
              type={showKey ? 'text' : 'password'}
              value={apiKeyDraft}
              onChange={(e) => setApiKeyDraft(e.target.value)}
              placeholder={`${DEMO_API_KEY_PLACEHOLDER} (demo placeholder)`}
              autoComplete="off"
              spellCheck={false}
            />
            <button type="button" className="btn btn-sidebar" onClick={() => setShowKey((s) => !s)}>
              {showKey ? 'Hide' : 'Show'}
            </button>
          </div>
          <p className="sidebar-note">
            Sent as the X-API-Key header. The prefilled value is a labelled demo placeholder
            ({DEMO_API_KEY_PLACEHOLDER}), not a real credential — replace it if your backend uses a real key.
          </p>
          <button type="button" className="btn btn-sidebar btn-sidebar-primary" onClick={applyApiKey}>
            {keySaved ? 'API key applied' : 'Apply API key'}
          </button>
        </div>
      </aside>

      <main className="main">
        <div className="main-inner">
          {view === 'cases' &&
            (selectedCaseId ? (
              <CaseDetail
                key={selectedCaseId}
                apiKey={apiKey}
                caseId={selectedCaseId}
                onBack={() => {
                  setSelectedCaseId(null);
                  setRefreshSignal((n) => n + 1);
                }}
                onChanged={() => setRefreshSignal((n) => n + 1)}
              />
            ) : (
              <CasesView apiKey={apiKey} onOpenCase={openCase} refreshSignal={refreshSignal} />
            ))}
          {view === 'approvals' && (
            <ApprovalsView apiKey={apiKey} onOpenCase={openCase} refreshSignal={refreshSignal} />
          )}
          {view === 'evaluations' && <EvaluationsView apiKey={apiKey} />}
          {view === 'observability' && <ObservabilityView apiKey={apiKey} />}

          <footer className="disclaimer">
            <p>
              <strong>Demonstration only.</strong> All companies, people and documents in this system are fictional
              demonstration data. A human decision is always required — the platform extracts, verifies and scores,
              but never approves or rejects a case on its own. This is not a production KYC system and must not be
              used for real onboarding decisions.
            </p>
          </footer>
        </div>
      </main>
    </div>
  );
}
