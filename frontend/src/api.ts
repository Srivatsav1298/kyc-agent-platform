import type {
  AuditEntry,
  CaseDetail,
  CaseSummary,
  DecisionKind,
  DocType,
  Evaluation,
  Health,
  ObservabilityPayload,
} from './types';

/** Configurable via VITE_API_BASE; defaults to the local backend. */
export const API_BASE = (import.meta.env.VITE_API_BASE || 'http://localhost:8000').replace(/\/$/, '');

/**
 * Demo placeholder only. It is shown, labelled as a demo placeholder, in the
 * API key setting so a reviewer can run the stack locally; it is not a real
 * credential and must be replaced wherever the backend uses a real key.
 */
export const DEMO_API_KEY_PLACEHOLDER = 'demo-operator-key';

const API_KEY_STORAGE = 'kyc-agent-platform-api-key';

export function getStoredApiKey(): string {
  try {
    return localStorage.getItem(API_KEY_STORAGE) || DEMO_API_KEY_PLACEHOLDER;
  } catch {
    return DEMO_API_KEY_PLACEHOLDER;
  }
}

export function storeApiKey(key: string): void {
  try {
    localStorage.setItem(API_KEY_STORAGE, key);
  } catch {
    /* storage unavailable; the key still applies for this session */
  }
}

export class ApiError extends Error {
  status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.status = status;
  }
}

async function parseError(res: Response): Promise<ApiError> {
  let detail = '';
  try {
    const text = await res.text();
    try {
      const parsed = JSON.parse(text) as Record<string, unknown>;
      const raw = parsed.detail ?? parsed.message ?? parsed.error ?? text;
      detail = typeof raw === 'string' ? raw : JSON.stringify(raw);
    } catch {
      detail = text;
    }
  } catch {
    /* body unreadable; the status code alone will have to do */
  }
  if (res.status === 401 || res.status === 403) {
    return new ApiError(
      `The API rejected the API key (${res.status}). Check the API key setting in the sidebar.${detail ? ` ${detail}` : ''}`,
      res.status,
    );
  }
  return new ApiError(`Request failed (${res.status})${detail ? `: ${detail}` : ''}`, res.status);
}

export async function apiFetch<T>(path: string, apiKey: string, init: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        'X-API-Key': apiKey,
        ...(init.body instanceof FormData || init.body === undefined
          ? {}
          : { 'Content-Type': 'application/json' }),
        ...(init.headers || {}),
      },
    });
  } catch {
    throw new ApiError(`Cannot reach the API at ${API_BASE}. Is the backend running?`);
  }
  if (!res.ok) throw await parseError(res);
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  if (!text) return undefined as T;
  try {
    return JSON.parse(text) as T;
  } catch {
    return text as unknown as T;
  }
}

const enc = encodeURIComponent;

export const api = {
  health: (k: string) => apiFetch<Health>('/health', k),

  listCases: (k: string) => apiFetch<CaseSummary[]>('/api/cases', k),
  createCase: (k: string, companyName: string, contactEmail: string) =>
    apiFetch<CaseSummary>('/api/cases', k, {
      method: 'POST',
      body: JSON.stringify({ company_name: companyName, contact_email: contactEmail }),
    }),
  getCase: (k: string, id: string) => apiFetch<CaseDetail>(`/api/cases/${enc(id)}`, k),
  uploadDocument: (k: string, id: string, file: File, docType: DocType) => {
    const form = new FormData();
    form.append('file', file);
    form.append('doc_type', docType);
    return apiFetch<unknown>(`/api/cases/${enc(id)}/documents`, k, { method: 'POST', body: form });
  },
  processCase: (k: string, id: string) =>
    apiFetch<CaseDetail>(`/api/cases/${enc(id)}/process`, k, { method: 'POST' }),
  decideCase: (k: string, id: string, decision: DecisionKind, reviewer: string, rationale: string) =>
    apiFetch<unknown>(`/api/cases/${enc(id)}/decision`, k, {
      method: 'POST',
      body: JSON.stringify({ decision, reviewer, rationale }),
    }),
  caseAudit: (k: string, id: string) => apiFetch<AuditEntry[]>(`/api/cases/${enc(id)}/audit`, k),

  approvals: (k: string) => apiFetch<CaseSummary[]>('/api/approvals', k),

  listEvaluations: (k: string) => apiFetch<Evaluation[]>('/api/evaluations', k),
  getEvaluation: (k: string, id: string) => apiFetch<Evaluation>(`/api/evaluations/${enc(id)}`, k),
  runEvaluation: (k: string, name: string) =>
    apiFetch<Evaluation>('/api/evaluations/run', k, {
      method: 'POST',
      body: JSON.stringify({ name }),
    }),

  observabilitySummary: (k: string) =>
    apiFetch<ObservabilityPayload>('/api/observability/summary', k),
  observabilityTraces: (k: string) => apiFetch<ObservabilityPayload>('/api/observability/traces', k),
  observabilityDrift: (k: string) => apiFetch<ObservabilityPayload>('/api/observability/drift', k),
};

/** Some list endpoints may wrap rows; accept a bare array or a known wrapper. */
export function asArray<T>(payload: unknown, wrapperKeys: string[] = []): T[] {
  if (Array.isArray(payload)) return payload as T[];
  if (payload && typeof payload === 'object') {
    const record = payload as Record<string, unknown>;
    for (const key of [...wrapperKeys, 'items', 'results', 'data']) {
      if (Array.isArray(record[key])) return record[key] as T[];
    }
  }
  return [];
}
