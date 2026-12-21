from __future__ import annotations

import asyncio
from typing import Any

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .agents import CasePipeline, GuardianAgent
from .config import VERSION, get_settings
from .db import DECISIONS, DOC_TYPES, Database
from .evaluation import EvaluationRunner, drift_report
from .mcp_client import call_mcp_tool
from .observability import get_logger, get_spans, setup_logging, tracer
from .rag import PolicyKnowledgeBase, parse_document, sanitise_text
from .security import require_role

setup_logging()
logger = get_logger("kyc.api")
settings = get_settings()
db = Database(settings)
kb = PolicyKnowledgeBase(settings)
guardian = GuardianAgent(db)

app = FastAPI(
    title="KYC Agent Platform",
    version=VERSION,
    description=(
        "Multi-agent corporate KYC demonstration with document extraction, "
        "MCP registry verification, policy RAG citations, explainable risk "
        "scoring, a guardian agent, human approval, evaluation and "
        "observability. Registry, sanctions, policies and sample documents "
        "are fictional. Local mode is deterministic extractive, not an LLM."
    ),
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    messages = "; ".join(
        f"{'.'.join(str(p) for p in error['loc'])}: {error['msg']}"
        for error in exc.errors()
    )
    return JSONResponse(status_code=422, content={"detail": messages})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


class CreateCaseRequest(BaseModel):
    company_name: str = Field(min_length=1, max_length=200)
    contact_email: str = Field(min_length=3, max_length=200)


class DecisionRequest(BaseModel):
    decision: str = Field(max_length=40)
    reviewer: str = Field(min_length=1, max_length=120)
    rationale: str = Field(default="", max_length=2000)


class EvaluationRunRequest(BaseModel):
    name: str = Field(default="local-extractive-default", max_length=120)


def _get_case_or_404(case_id: str) -> dict[str, Any]:
    case = db.get_case_row(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return case


def _detail_or_404(case_id: str) -> dict[str, Any]:
    detail = db.case_detail(case_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return detail


@app.get("/health")
async def health() -> dict[str, Any]:
    current = get_settings()
    return {
        "status": "ok",
        "provider": current.provider_label,
        "model_label": current.model_label,
        "version": VERSION,
    }


@app.post("/api/cases", status_code=201)
async def create_case(
    payload: CreateCaseRequest, role: str = Depends(require_role("operator"))
) -> dict[str, Any]:
    if "@" not in payload.contact_email:
        raise HTTPException(
            status_code=422, detail="contact_email must be an email address"
        )
    with tracer.start_as_current_span("api.create_case"):
        case = db.create_case(
            payload.company_name.strip(), payload.contact_email.strip()
        )
    guardian.check(case["id"], role, "create_case")
    db.audit(
        role,
        "case.created",
        f"Case created for {payload.company_name} by {role}",
        case_id=case["id"],
    )
    return _detail_or_404(case["id"])


@app.get("/api/cases")
async def list_cases(
    role: str = Depends(require_role("viewer")),
) -> list[dict[str, Any]]:
    return [Database.case_summary(row) for row in db.list_cases()]


@app.get("/api/cases/{case_id}")
async def get_case(
    case_id: str, role: str = Depends(require_role("viewer"))
) -> dict[str, Any]:
    return _detail_or_404(case_id)


@app.post("/api/cases/{case_id}/documents", status_code=201)
async def upload_document(
    case_id: str,
    file: UploadFile = File(...),
    doc_type: str = Form(...),
    role: str = Depends(require_role("operator")),
) -> dict[str, Any]:
    case = _get_case_or_404(case_id)
    if case["status"] in {"approved", "rejected"}:
        raise HTTPException(
            status_code=409,
            detail=f"Case is {case['status']}; documents cannot be added",
        )
    if doc_type not in DOC_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"doc_type must be one of {', '.join(DOC_TYPES)}",
        )
    filename = file.filename or "upload.txt"
    if not filename.lower().endswith((".pdf", ".txt", ".md", ".markdown")):
        raise HTTPException(
            status_code=400, detail="Only PDF, TXT and MD documents are accepted"
        )
    content = await file.read()
    current = get_settings()
    if len(content) > current.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds {current.max_upload_bytes} byte limit",
        )
    if not content:
        raise HTTPException(status_code=400, detail="File is empty")
    try:
        text = parse_document(filename, content)
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail=f"Could not parse document: {exc}"
        ) from exc
    if not text.strip():
        raise HTTPException(
            status_code=400, detail="No text could be extracted from the document"
        )
    with tracer.start_as_current_span("api.upload_document") as span:
        span.set_attribute("case.id", case_id)
        span.set_attribute("document.type", doc_type)
        guardian.check(case_id, role, "upload_document")
        patterns = guardian.scan_document(case_id, filename, text)
        document = db.add_document(
            case_id,
            filename,
            doc_type,
            len(content),
            sanitise_text(text),
            bool(patterns),
        )
    db.audit(
        role,
        "document.uploaded",
        f"Uploaded {filename} as {doc_type}"
        + (f"; injection blocked ({', '.join(patterns)})" if patterns else ""),
        case_id=case_id,
    )
    return {**document, "case_id": case_id}


@app.post("/api/cases/{case_id}/process")
async def process_case(
    case_id: str, role: str = Depends(require_role("operator"))
) -> dict[str, Any]:
    _get_case_or_404(case_id)
    guardian.check(case_id, role, "process_case")
    pipeline = CasePipeline(db, kb, role=role, settings=get_settings())
    try:
        with tracer.start_as_current_span("api.process_case"):
            return await asyncio.wait_for(
                pipeline.process(case_id),
                timeout=get_settings().request_timeout_seconds,
            )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(
            status_code=504, detail="Case processing timed out"
        ) from exc
    except Exception as exc:
        db.audit(
            "pipeline",
            "case.processing_failed",
            f"Processing failed: {exc}",
            case_id=case_id,
        )
        raise HTTPException(
            status_code=502, detail=f"Case processing failed: {exc}"
        ) from exc


@app.post("/api/cases/{case_id}/decision")
async def record_decision(
    case_id: str,
    payload: DecisionRequest,
    role: str = Depends(require_role("operator")),
) -> dict[str, Any]:
    case = _get_case_or_404(case_id)
    if payload.decision not in DECISIONS:
        raise HTTPException(
            status_code=400,
            detail=f"decision must be one of {', '.join(DECISIONS)}",
        )
    if case["status"] != "pending_review":
        raise HTTPException(
            status_code=409,
            detail=(
                f"Case is {case['status']}; decisions are only allowed "
                "from pending_review"
            ),
        )
    guardian.check(case_id, role, "record_case_decision")
    # The human decision is first persisted as an approval record; the MCP
    # write tool refuses to record anything without a matching record.
    approval = db.create_approval(
        case_id, payload.decision, payload.reviewer.strip(), payload.rationale
    )
    db.audit(
        payload.reviewer,
        "decision.approval_recorded",
        f"Human reviewer {payload.reviewer} decided {payload.decision}: "
        f"{payload.rationale}",
        case_id=case_id,
    )
    try:
        with tracer.start_as_current_span("api.record_decision"):
            result = await call_mcp_tool(
                "record_case_decision",
                {
                    "approval_id": approval["id"],
                    "case_id": case_id,
                    "decision": payload.decision,
                },
                role=role,
            )
    except Exception as exc:
        db.mark_approval_failed(approval["id"])
        db.audit(
            "pipeline",
            "decision.failed",
            f"MCP record_case_decision failed: {exc}",
            case_id=case_id,
        )
        raise HTTPException(
            status_code=502, detail=f"Recording decision failed: {exc}"
        ) from exc
    db.audit(
        role,
        "decision.recorded",
        f"Decision {payload.decision} recorded via MCP tool "
        f"record_case_decision (status {result.get('status')})",
        case_id=case_id,
    )
    return _detail_or_404(case_id)


@app.get("/api/approvals")
async def approvals(
    role: str = Depends(require_role("viewer")),
) -> list[dict[str, Any]]:
    return [
        Database.case_summary(row) for row in db.list_cases(status="pending_review")
    ]


@app.get("/api/cases/{case_id}/audit")
async def case_audit(
    case_id: str, role: str = Depends(require_role("viewer"))
) -> list[dict[str, Any]]:
    _get_case_or_404(case_id)
    return db.list_audit(case_id=case_id)


@app.post("/api/evaluations/run")
async def run_evaluation(
    payload: EvaluationRunRequest | None = None,
    role: str = Depends(require_role("operator")),
) -> dict[str, Any]:
    name = payload.name if payload and payload.name else "local-extractive-default"
    guardian.check(None, role, "run_evaluation")
    runner = EvaluationRunner(db, kb, settings=get_settings())
    try:
        with tracer.start_as_current_span("api.run_evaluation"):
            result = await runner.run(name)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=500, detail="Evaluation dataset not found"
        ) from exc
    db.audit(
        role,
        "evaluation.run",
        f"Evaluation {result['id']} ({name}) completed over "
        f"{result['metrics'].get('dataset_size')} fictional cases",
    )
    return result


@app.get("/api/evaluations")
async def list_evaluations(
    role: str = Depends(require_role("viewer")),
) -> list[dict[str, Any]]:
    llm_judge = (
        "configured via Bedrock but not run (untested live)"
        if get_settings().model_provider == "bedrock"
        else "unavailable without Bedrock"
    )
    return [{**item, "llm_judge": llm_judge} for item in db.list_evaluations()]


@app.get("/api/evaluations/{evaluation_id}")
async def get_evaluation(
    evaluation_id: str, role: str = Depends(require_role("viewer"))
) -> dict[str, Any]:
    result = db.get_evaluation(evaluation_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Evaluation not found")
    result["llm_judge"] = (
        "configured via Bedrock but not run in this evaluation (untested live)"
        if get_settings().model_provider == "bedrock"
        else "unavailable without Bedrock"
    )
    return result


@app.get("/api/observability/summary")
async def observability_summary(
    role: str = Depends(require_role("viewer")),
) -> dict[str, Any]:
    rows = db.request_stats()
    spans = get_spans()
    cases = db.list_cases()
    by_status: dict[str, int] = {}
    for case in cases:
        by_status[case["status"]] = by_status.get(case["status"], 0) + 1
    latencies = [r["latency_ms"] for r in rows]
    scores = [r["retrieval_score"] for r in rows if r["retrieval_score"] is not None]
    guardian_counts = db.guardian_counts()
    current = get_settings()
    return {
        "requests": len(rows),
        "mean_latency_ms": (
            round(sum(latencies) / len(latencies), 2) if latencies else None
        ),
        "mean_retrieval_score": (
            round(sum(scores) / len(scores), 4) if scores else None
        ),
        "spans_recorded": len(spans),
        "span_names": sorted({s["name"] for s in spans}),
        "cases_total": len(cases),
        "cases_by_status": by_status,
        "guardian_allows": guardian_counts["allow"],
        "guardian_blocks": guardian_counts["block"],
        "evaluations_run": len(db.list_evaluations()),
        "audit_events": len(db.list_audit(limit=10000)),
        "provider": current.provider_label,
        "model_label": current.model_label,
    }


@app.get("/api/observability/traces")
async def observability_traces(
    role: str = Depends(require_role("viewer")),
) -> list[dict[str, Any]]:
    return get_spans()


@app.get("/api/observability/drift")
async def observability_drift(
    role: str = Depends(require_role("viewer")),
) -> dict[str, Any]:
    return drift_report(db)
