/**
 * Types mirroring the API contract the backend is built to.
 * Fields the contract leaves open-ended (evaluation metrics, the LLM judge
 * payload, observability payloads, extracted values such as owner lists)
 * are typed as unknown / Record and rendered defensively.
 */

export interface Health {
  status: string;
  provider: string;
  model_label: string;
  version: string;
}

export type DocType =
  | 'registration_certificate'
  | 'articles_of_association'
  | 'ownership_declaration'
  | 'id_document'
  | 'bank_statement'
  | 'other';

export const DOC_TYPES: { value: DocType; label: string }[] = [
  { value: 'registration_certificate', label: 'Registration certificate' },
  { value: 'articles_of_association', label: 'Articles of association' },
  { value: 'ownership_declaration', label: 'Ownership declaration' },
  { value: 'id_document', label: 'ID document' },
  { value: 'bank_statement', label: 'Bank statement' },
  { value: 'other', label: 'Other' },
];

export type DecisionKind = 'approved' | 'rejected' | 'more_information_requested';

export interface CaseSummary {
  id: string;
  company_name: string;
  contact_email: string;
  status: string;
  risk_band: string | null;
  risk_score: number | null;
  created_at: string;
  updated_at: string;
}

export interface CaseDocument {
  id: string;
  filename: string;
  doc_type: string;
  size_bytes: number;
  uploaded_at: string;
  injection_detected: boolean;
}

export interface ExtractedField {
  field: string;
  /** May be a scalar, an array (e.g. owners) or a nested object. */
  value: unknown;
  confidence: number;
  source_document: string | null;
  source_ref: string | null;
}

export interface VerificationCheck {
  name: string;
  status: string; // pass | warn | fail (variants tolerated)
  detail: string | null;
  evidence: unknown;
}

export interface Verification {
  registry_match: unknown;
  checks: VerificationCheck[];
}

export interface PolicyCitation {
  document: string;
  chunk_id: string;
  score: number;
  text: string;
}

export interface RiskFactor {
  name: string;
  points: number;
  severity: string;
  evidence: unknown;
}

export interface Risk {
  score: number;
  band: string;
  factors: RiskFactor[];
}

export interface GuardianDecision {
  id: string;
  action: string;
  decision: string; // allow | block (variants tolerated)
  reason: string | null;
  actor: string | null;
  created_at: string;
}

export interface CaseDecision {
  decision: string;
  reviewer: string;
  rationale: string;
  decided_at: string;
}

export interface CaseDetail extends CaseSummary {
  documents: CaseDocument[];
  extracted_fields: ExtractedField[];
  verification: Verification | null;
  policy_citations: PolicyCitation[];
  risk: Risk | null;
  guardian_decisions: GuardianDecision[];
  decision: CaseDecision | null;
}

export interface AuditEntry {
  id: string;
  actor: string;
  action: string;
  detail: unknown;
  created_at: string;
}

export interface Evaluation {
  id: string;
  name: string;
  created_at: string;
  metrics?: Record<string, unknown> | null;
  llm_judge?: unknown;
}

/** Observability payloads are intentionally open-ended in the contract. */
export type ObservabilityPayload = Record<string, unknown> | unknown[];
