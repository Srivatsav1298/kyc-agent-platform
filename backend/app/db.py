from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import Settings, get_settings

CASE_STATUSES = (
    "submitted",
    "extracting",
    "verifying",
    "risk_assessed",
    "pending_review",
    "approved",
    "rejected",
    "more_information_requested",
)
DECISIONS = ("approved", "rejected", "more_information_requested")
DOC_TYPES = (
    "registration_certificate",
    "articles_of_association",
    "ownership_declaration",
    "id_document",
    "bank_statement",
    "other",
)
REQUIRED_DOC_TYPES = (
    "registration_certificate",
    "articles_of_association",
    "ownership_declaration",
)


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:16]}"


class Database:
    """SQLite store for cases, documents, guardian/audit records and the
    fictional demonstration registry and sanctions list (seeded from
    sample_data/registry.json). All registry data is invented."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.path: Path = self.settings.db_path
        self._init_schema()
        self._seed_registry()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS cases(
                    id TEXT PRIMARY KEY, company_name TEXT, contact_email TEXT,
                    status TEXT, risk_score INTEGER, risk_band TEXT,
                    verification_json TEXT, policy_citations_json TEXT,
                    policy_note TEXT, risk_json TEXT, decision_json TEXT,
                    created_at TEXT, updated_at TEXT);
                CREATE TABLE IF NOT EXISTS documents(
                    id TEXT PRIMARY KEY, case_id TEXT, filename TEXT,
                    doc_type TEXT, size_bytes INTEGER, content_text TEXT,
                    injection_detected INTEGER DEFAULT 0, uploaded_at TEXT);
                CREATE TABLE IF NOT EXISTS extracted_fields(
                    id TEXT PRIMARY KEY, case_id TEXT, field TEXT, value TEXT,
                    confidence REAL, source_document TEXT, source_ref TEXT);
                CREATE TABLE IF NOT EXISTS guardian_decisions(
                    id TEXT PRIMARY KEY, case_id TEXT, action TEXT,
                    decision TEXT, reason TEXT, actor TEXT, created_at TEXT);
                CREATE TABLE IF NOT EXISTS audit_log(
                    id TEXT PRIMARY KEY, case_id TEXT, actor TEXT, action TEXT,
                    detail TEXT, created_at TEXT);
                CREATE TABLE IF NOT EXISTS approvals(
                    id TEXT PRIMARY KEY, case_id TEXT, decision TEXT,
                    reviewer TEXT, rationale TEXT, status TEXT,
                    executed INTEGER DEFAULT 0, result_json TEXT,
                    created_at TEXT);
                CREATE TABLE IF NOT EXISTS registry_companies(
                    organisation_number TEXT PRIMARY KEY, company_name TEXT,
                    address TEXT, incorporation_date TEXT, status TEXT,
                    contact_email TEXT, directors_json TEXT);
                CREATE TABLE IF NOT EXISTS registry_owners(
                    organisation_number TEXT, name TEXT, percent REAL);
                CREATE TABLE IF NOT EXISTS sanctions(
                    id TEXT PRIMARY KEY, name TEXT, list_name TEXT, reason TEXT);
                CREATE TABLE IF NOT EXISTS evaluations(
                    id TEXT PRIMARY KEY, name TEXT, metrics_json TEXT,
                    details_json TEXT, created_at TEXT);
                CREATE TABLE IF NOT EXISTS request_log(
                    id TEXT PRIMARY KEY, topic TEXT, input_length INTEGER,
                    retrieval_score REAL, latency_ms REAL, success INTEGER,
                    created_at TEXT);
                """
            )

    def _seed_registry(self) -> None:
        seed_file = self.settings.sample_data_dir / "registry.json"
        if not seed_file.exists():
            return
        with self.connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM registry_companies").fetchone()[
                0
            ]
            if count:
                return
            data = json.loads(seed_file.read_text(encoding="utf-8"))
            for company in data.get("companies", []):
                conn.execute(
                    "INSERT OR IGNORE INTO registry_companies VALUES (?,?,?,?,?,?,?)",
                    (
                        company["organisation_number"],
                        company["company_name"],
                        company.get("address", ""),
                        company.get("incorporation_date", ""),
                        company.get("status", "active"),
                        company.get("contact_email", ""),
                        json.dumps(company.get("directors", [])),
                    ),
                )
                for owner in company.get("owners", []):
                    conn.execute(
                        "INSERT INTO registry_owners VALUES (?,?,?)",
                        (
                            company["organisation_number"],
                            owner["name"],
                            float(owner["percent"]),
                        ),
                    )
            for entry in data.get("sanctions", []):
                conn.execute(
                    "INSERT OR IGNORE INTO sanctions VALUES (?,?,?,?)",
                    (
                        entry.get("id") or new_id("sanc_"),
                        entry["name"],
                        entry.get("list", "Fictional Demonstration Sanctions List"),
                        entry.get("reason", "Fictional demonstration entry"),
                    ),
                )

    # audit / guardian ---------------------------------------------------
    def audit(
        self, actor: str, action: str, detail: str, case_id: str | None = None
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO audit_log VALUES (?,?,?,?,?,?)",
                (new_id("aud_"), case_id, actor, action, detail, now_iso()),
            )

    def list_audit(
        self, case_id: str | None = None, limit: int = 500
    ) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if case_id is None:
                rows = conn.execute(
                    "SELECT id, actor, action, detail, created_at FROM audit_log "
                    "ORDER BY created_at, rowid DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, actor, action, detail, created_at FROM audit_log "
                    "WHERE case_id=? ORDER BY created_at, rowid LIMIT ?",
                    (case_id, limit),
                ).fetchall()
        return [dict(r) for r in rows]

    def record_guardian(
        self,
        case_id: str | None,
        action: str,
        decision: str,
        reason: str,
        actor: str,
    ) -> dict[str, Any]:
        gid = new_id("grd_")
        created = now_iso()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO guardian_decisions VALUES (?,?,?,?,?,?,?)",
                (gid, case_id, action, decision, reason, actor, created),
            )
        self.audit(
            "guardian_agent",
            f"guardian.{decision}",
            f"{actor} action '{action}': {reason}",
            case_id=case_id,
        )
        return {
            "id": gid,
            "action": action,
            "decision": decision,
            "reason": reason,
            "actor": actor,
            "created_at": created,
        }

    def list_guardian(self, case_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, action, decision, reason, actor, created_at "
                "FROM guardian_decisions WHERE case_id=? "
                "ORDER BY created_at, rowid",
                (case_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def guardian_counts(self) -> dict[str, int]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT decision, COUNT(*) AS n FROM guardian_decisions "
                "GROUP BY decision"
            ).fetchall()
        counts = {"allow": 0, "block": 0}
        for row in rows:
            counts[str(row["decision"])] = int(row["n"])
        return counts

    # cases --------------------------------------------------------------
    def create_case(self, company_name: str, contact_email: str) -> dict[str, Any]:
        case_id = new_id("case_")
        created = now_iso()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO cases(id, company_name, contact_email, status, "
                "created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (case_id, company_name, contact_email, "submitted", created, created),
            )
        return self.get_case_row(case_id) or {}

    def get_case_row(self, case_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
        return dict(row) if row else None

    def list_cases(self, status: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if status is None:
                rows = conn.execute(
                    "SELECT * FROM cases ORDER BY created_at DESC, rowid DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM cases WHERE status=? "
                    "ORDER BY created_at DESC, rowid DESC",
                    (status,),
                ).fetchall()
        return [dict(r) for r in rows]

    def update_case(self, case_id: str, **fields: Any) -> None:
        allowed = {
            "status",
            "risk_score",
            "risk_band",
            "verification_json",
            "policy_citations_json",
            "policy_note",
            "risk_json",
            "decision_json",
            "company_name",
            "contact_email",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return
        updates["updated_at"] = now_iso()
        clause = ", ".join(f"{key}=?" for key in updates)
        with self.connect() as conn:
            conn.execute(
                f"UPDATE cases SET {clause} WHERE id=?",
                (*updates.values(), case_id),
            )

    @staticmethod
    def case_summary(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "company_name": row["company_name"],
            "contact_email": row["contact_email"],
            "status": row["status"],
            "risk_band": row.get("risk_band"),
            "risk_score": row.get("risk_score"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def case_detail(self, case_id: str) -> dict[str, Any] | None:
        row = self.get_case_row(case_id)
        if row is None:
            return None
        detail = self.case_summary(row)
        detail["documents"] = self.list_documents(case_id)
        detail["extracted_fields"] = self.list_extracted_fields(case_id)
        detail["verification"] = (
            json.loads(row["verification_json"])
            if row.get("verification_json")
            else None
        )
        detail["policy_citations"] = (
            json.loads(row["policy_citations_json"])
            if row.get("policy_citations_json")
            else []
        )
        detail["policy_escalation_note"] = row.get("policy_note")
        detail["risk"] = json.loads(row["risk_json"]) if row.get("risk_json") else None
        detail["guardian_decisions"] = self.list_guardian(case_id)
        detail["decision"] = (
            json.loads(row["decision_json"]) if row.get("decision_json") else None
        )
        return detail

    # documents / extracted fields ---------------------------------------
    def add_document(
        self,
        case_id: str,
        filename: str,
        doc_type: str,
        size_bytes: int,
        content_text: str,
        injection_detected: bool,
    ) -> dict[str, Any]:
        doc_id = new_id("doc_")
        uploaded = now_iso()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO documents VALUES (?,?,?,?,?,?,?,?)",
                (
                    doc_id,
                    case_id,
                    filename,
                    doc_type,
                    size_bytes,
                    content_text,
                    int(injection_detected),
                    uploaded,
                ),
            )
        return {
            "id": doc_id,
            "filename": filename,
            "doc_type": doc_type,
            "size_bytes": size_bytes,
            "uploaded_at": uploaded,
            "injection_detected": injection_detected,
        }

    def list_documents(self, case_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, filename, doc_type, size_bytes, uploaded_at, "
                "injection_detected FROM documents WHERE case_id=? "
                "ORDER BY uploaded_at, rowid",
                (case_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["injection_detected"] = bool(item["injection_detected"])
            result.append(item)
        return result

    def documents_with_text(self, case_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM documents WHERE case_id=? ORDER BY uploaded_at, rowid",
                (case_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["injection_detected"] = bool(item["injection_detected"])
            result.append(item)
        return result

    def replace_extracted_fields(
        self, case_id: str, fields: list[dict[str, Any]]
    ) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM extracted_fields WHERE case_id=?", (case_id,))
            for item in fields:
                conn.execute(
                    "INSERT INTO extracted_fields VALUES (?,?,?,?,?,?,?)",
                    (
                        new_id("fld_"),
                        case_id,
                        item["field"],
                        item["value"],
                        float(item["confidence"]),
                        item["source_document"],
                        item["source_ref"],
                    ),
                )

    def list_extracted_fields(self, case_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT field, value, confidence, source_document, source_ref "
                "FROM extracted_fields WHERE case_id=? ORDER BY rowid",
                (case_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    # approvals (human decision records gating the MCP write) -------------
    def create_approval(
        self, case_id: str, decision: str, reviewer: str, rationale: str
    ) -> dict[str, Any]:
        approval_id = new_id("appr_")
        created = now_iso()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO approvals(id, case_id, decision, reviewer, "
                "rationale, status, created_at) VALUES (?,?,?,?,?,?,?)",
                (
                    approval_id,
                    case_id,
                    decision,
                    reviewer,
                    rationale,
                    "approved",
                    created,
                ),
            )
        return {
            "id": approval_id,
            "case_id": case_id,
            "decision": decision,
            "reviewer": reviewer,
            "rationale": rationale,
            "status": "approved",
            "executed": 0,
            "created_at": created,
        }

    def get_approval(self, approval_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM approvals WHERE id=?", (approval_id,)
            ).fetchone()
        return dict(row) if row else None

    def mark_approval_executed(self, approval_id: str, result: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE approvals SET executed=1, result_json=? WHERE id=?",
                (json.dumps(result), approval_id),
            )

    def mark_approval_failed(self, approval_id: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE approvals SET status='failed' WHERE id=?", (approval_id,)
            )

    # fictional registry / sanctions (used by the MCP server) -------------
    def lookup_company(
        self, organisation_number: str = "", company_name: str = ""
    ) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = None
            if organisation_number:
                row = conn.execute(
                    "SELECT * FROM registry_companies WHERE organisation_number=?",
                    (organisation_number,),
                ).fetchone()
            if row is None and company_name:
                row = conn.execute(
                    "SELECT * FROM registry_companies "
                    "WHERE lower(company_name)=lower(?)",
                    (company_name.strip(),),
                ).fetchone()
            if row is None:
                return None
            company = dict(row)
            company["directors"] = json.loads(company.pop("directors_json") or "[]")
            company["owners"] = self._registry_owners(
                conn, company["organisation_number"]
            )
            return company

    @staticmethod
    def _registry_owners(
        conn: sqlite3.Connection, organisation_number: str
    ) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT name, percent FROM registry_owners "
            "WHERE organisation_number=? ORDER BY percent DESC",
            (organisation_number,),
        ).fetchall()
        return [dict(r) for r in rows]

    def registry_owners(self, organisation_number: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return self._registry_owners(conn, organisation_number)

    def check_sanctions(self, names: list[str]) -> list[dict[str, Any]]:
        hits: list[dict[str, Any]] = []
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM sanctions").fetchall()
        entries = [dict(r) for r in rows]
        for name in names:
            normalised = " ".join(name.lower().split())
            for entry in entries:
                entry_name = " ".join(str(entry["name"]).lower().split())
                if normalised == entry_name or entry_name in normalised:
                    hits.append(
                        {
                            "name": name,
                            "matched_name": entry["name"],
                            "list": entry["list_name"],
                            "reason": entry["reason"],
                        }
                    )
        return hits

    def case_history(
        self,
        company_name: str = "",
        organisation_number: str = "",
        exclude_case_id: str = "",
    ) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, company_name, status, risk_band, risk_score, "
                "decision_json, created_at FROM cases "
                "WHERE lower(company_name)=lower(?) AND id<>? "
                "ORDER BY created_at DESC",
                (company_name.strip(), exclude_case_id),
            ).fetchall()
        history = []
        for row in rows:
            item = dict(row)
            decision = (
                json.loads(item.pop("decision_json"))
                if item.get("decision_json")
                else None
            )
            item["decision"] = decision.get("decision") if decision else None
            item["organisation_number"] = organisation_number or None
            history.append(item)
        return history

    # evaluations / request log -------------------------------------------
    def save_evaluation(
        self, name: str, metrics: dict[str, Any], details: Any
    ) -> dict[str, Any]:
        evaluation_id = new_id("eval_")
        created = now_iso()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO evaluations VALUES (?,?,?,?,?)",
                (
                    evaluation_id,
                    name,
                    json.dumps(metrics),
                    json.dumps(details),
                    created,
                ),
            )
        return {
            "id": evaluation_id,
            "name": name,
            "created_at": created,
            "metrics": metrics,
        }

    def list_evaluations(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, name, metrics_json, created_at FROM evaluations "
                "ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "created_at": row["created_at"],
                "metrics": json.loads(row["metrics_json"]),
            }
            for row in rows
        ]

    def get_evaluation(self, evaluation_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM evaluations WHERE id=?", (evaluation_id,)
            ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "created_at": row["created_at"],
            "metrics": json.loads(row["metrics_json"]),
            "details": json.loads(row["details_json"]),
        }

    def log_request(
        self,
        topic: str,
        input_length: int,
        retrieval_score: float | None,
        latency_ms: float,
        success: bool,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO request_log VALUES (?,?,?,?,?,?,?)",
                (
                    new_id("req_"),
                    topic,
                    input_length,
                    retrieval_score,
                    latency_ms,
                    int(success),
                    now_iso(),
                ),
            )

    def request_stats(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM request_log ORDER BY created_at, rowid"
            ).fetchall()
        return [dict(r) for r in rows]
