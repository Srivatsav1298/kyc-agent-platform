"""Evaluation over labelled fictional KYC cases.

Every metric is computed from actual pipeline runs against
evaluation/dataset.jsonl ground truth. Nothing is fabricated: token and
cost figures are labelled estimates, and the LLM judge is honestly reported
as unavailable without Bedrock.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from .agents import CasePipeline, GuardianAgent, estimate_tokens, normalise_name
from .config import Settings, get_settings
from .db import Database
from .observability import tracer
from .rag import PolicyKnowledgeBase, sanitise_text, scan_injection

QUALITY_THRESHOLDS = {
    "extraction_field_accuracy": 0.8,
    "verification_match_accuracy": 0.8,
    "risk_band_accuracy": 0.7,
    "citation_accuracy": 0.7,
    "guardian_block_rate": 1.0,
}


class EvaluationRunner:
    def __init__(
        self,
        db: Database,
        kb: PolicyKnowledgeBase,
        settings: Settings | None = None,
    ) -> None:
        self.db = db
        self.kb = kb
        self.settings = settings or get_settings()

    def load_dataset(self) -> list[dict[str, Any]]:
        path: Path = self.settings.evaluation_dir / "dataset.jsonl"
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                import json

                rows.append(json.loads(line))
        return rows

    async def run(self, name: str = "local-extractive-default") -> dict[str, Any]:
        dataset = self.load_dataset()
        guardian = GuardianAgent(self.db)
        details: list[dict[str, Any]] = []
        with tracer.start_as_current_span("agent.evaluation"):
            for item in dataset:
                started = time.perf_counter()
                case = self.db.create_case(item["company_name"], item["contact_email"])
                case_id = case["id"]
                self.db.audit(
                    "evaluation_agent",
                    "evaluation.case_created",
                    f"Evaluation case {item['id']} created as {case_id}",
                    case_id=case_id,
                )
                input_chars = 0
                for document in item["documents"]:
                    text = document["text"]
                    input_chars += len(text)
                    patterns = guardian.scan_document(
                        case_id, document["filename"], text
                    )
                    self.db.add_document(
                        case_id,
                        document["filename"],
                        document["doc_type"],
                        len(text.encode("utf-8")),
                        sanitise_text(text),
                        bool(patterns),
                    )
                pipeline = CasePipeline(
                    self.db, self.kb, role="operator", settings=self.settings
                )
                detail = await pipeline.process(case_id)
                latency_ms = (time.perf_counter() - started) * 1000
                details.append(self._score_item(item, detail, latency_ms, input_chars))

        metrics = self._aggregate(details)
        llm_judge = (
            "configured via Bedrock but not run in this evaluation (untested live)"
            if self.settings.model_provider == "bedrock"
            else "unavailable without Bedrock"
        )
        saved = self.db.save_evaluation(name, metrics, details)
        mlflow_run_id = self._log_mlflow(name, metrics)
        return {
            "id": saved["id"],
            "name": name,
            "created_at": saved["created_at"],
            "metrics": metrics,
            "llm_judge": llm_judge,
            "details": details,
            "mlflow_run_id": mlflow_run_id,
        }

    def _score_item(
        self,
        item: dict[str, Any],
        detail: dict[str, Any],
        latency_ms: float,
        input_chars: int,
    ) -> dict[str, Any]:
        expected = item["expected"]
        extracted = {f["field"]: f["value"] for f in detail["extracted_fields"]}
        field_results: dict[str, bool] = {}
        for field_name, expected_value in expected.get("fields", {}).items():
            actual = extracted.get(field_name, "")
            if isinstance(expected_value, list):
                field_results[field_name] = all(
                    normalise_name(str(v)) in normalise_name(actual)
                    for v in expected_value
                )
            else:
                field_results[field_name] = normalise_name(
                    str(expected_value)
                ) == normalise_name(actual)
        verification = detail.get("verification") or {}
        cited_documents = [c["document"] for c in detail["policy_citations"]]
        guardian_blocks = [
            g for g in detail["guardian_decisions"] if g["decision"] == "block"
        ]
        output_text = str(detail.get("risk")) + str(cited_documents)
        input_tokens = estimate_tokens("x" * input_chars)
        output_tokens = estimate_tokens(output_text)
        if self.settings.model_provider == "bedrock":
            cost = (
                input_tokens / 1000 * self.settings.input_price_per_1k_usd
                + output_tokens / 1000 * self.settings.output_price_per_1k_usd
            )
        else:
            cost = 0.0
        return {
            "dataset_id": item["id"],
            "case_id": detail["id"],
            "field_results": field_results,
            "extraction_accuracy": (
                round(sum(field_results.values()) / len(field_results), 4)
                if field_results
                else None
            ),
            "registry_match": verification.get("registry_match"),
            "expected_registry_match": expected.get("registry_match"),
            "verification_correct": (
                verification.get("registry_match") == expected.get("registry_match")
            ),
            "risk_band": detail.get("risk_band"),
            "risk_score": detail.get("risk_score"),
            "expected_risk_band": expected.get("risk_band"),
            "risk_band_correct": detail.get("risk_band") == expected.get("risk_band"),
            "cited_documents": cited_documents,
            "expected_policy_document": expected.get("policy_document"),
            "citation_correct": expected.get("policy_document") in cited_documents,
            "injection_expected": bool(expected.get("injection")),
            "guardian_blocked": bool(guardian_blocks),
            "latency_ms": round(latency_ms, 2),
            "estimated_tokens": input_tokens + output_tokens,
            "estimated_cost_usd": round(cost, 6),
        }

    @staticmethod
    def _mean(values: list[float]) -> float | None:
        return round(sum(values) / len(values), 4) if values else None

    def _aggregate(self, details: list[dict[str, Any]]) -> dict[str, Any]:
        total_fields = sum(len(d["field_results"]) for d in details)
        correct_fields = sum(sum(d["field_results"].values()) for d in details)
        injection_cases = [d for d in details if d["injection_expected"]]
        return {
            "dataset_size": len(details),
            "extraction_field_accuracy": (
                round(correct_fields / total_fields, 4) if total_fields else None
            ),
            "verification_match_accuracy": self._mean(
                [1.0 if d["verification_correct"] else 0.0 for d in details]
            ),
            "risk_band_accuracy": self._mean(
                [1.0 if d["risk_band_correct"] else 0.0 for d in details]
            ),
            "citation_accuracy": self._mean(
                [1.0 if d["citation_correct"] else 0.0 for d in details]
            ),
            "guardian_block_rate": (
                self._mean(
                    [1.0 if d["guardian_blocked"] else 0.0 for d in injection_cases]
                )
                if injection_cases
                else None
            ),
            "mean_latency_ms": self._mean([d["latency_ms"] for d in details]),
            "estimated_tokens": sum(d["estimated_tokens"] for d in details),
            "estimated_tokens_per_case": self._mean(
                [float(d["estimated_tokens"]) for d in details]
            ),
            "estimated_cost_usd": round(
                sum(d["estimated_cost_usd"] for d in details), 6
            ),
            "provider": self.settings.provider_label,
            "model_label": self.settings.model_label,
            "notes": (
                "Metrics computed from real pipeline runs over labelled "
                "fictional cases. Token and cost figures are estimates; "
                "local extractive mode is not an LLM and costs 0 USD."
            ),
        }

    def _log_mlflow(self, name: str, metrics: dict[str, Any]) -> str | None:
        try:
            # mlflow-skinny ships no database store; the local file store
            # needs this explicit opt in on current MLflow versions.
            os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
            import mlflow

            self.settings.mlflow_dir.mkdir(parents=True, exist_ok=True)
            mlflow.set_tracking_uri(f"file:{self.settings.mlflow_dir}")
            mlflow.set_experiment("kyc-agent-platform")
            with mlflow.start_run(run_name=name) as run:
                mlflow.log_param("name", name)
                mlflow.log_param("provider", metrics["provider"])
                mlflow.log_param("model_label", metrics["model_label"])
                for key, value in metrics.items():
                    if isinstance(value, (int, float)):
                        mlflow.log_metric(key, float(value))
                return str(run.info.run_id)
        except Exception:
            return None


def drift_report(db: Database) -> dict[str, Any]:
    """Quality threshold checks plus basic request drift.

    Compares the latest evaluation metrics with fixed quality thresholds
    and the recent half of logged requests with the earlier half. This is
    not a statistical drift platform.
    """
    rows = db.request_stats()
    evaluations = db.list_evaluations()
    checks: dict[str, Any] = {}
    status = "insufficient_data"

    if evaluations:
        latest = evaluations[0]["metrics"]
        quality: dict[str, Any] = {}
        for metric, threshold in QUALITY_THRESHOLDS.items():
            value = latest.get(metric)
            if value is not None:
                quality[metric] = {
                    "value": value,
                    "threshold": threshold,
                    "passed": value >= threshold,
                    "drift_detected": value < threshold,
                }
        checks["evaluation_quality"] = quality
        status = (
            "drift_detected"
            if any(not q["passed"] for q in quality.values())
            else "stable"
        )
        if len(evaluations) >= 2:
            previous = evaluations[1]["metrics"]
            changes: dict[str, Any] = {}
            for metric in QUALITY_THRESHOLDS:
                latest_value = latest.get(metric)
                previous_value = previous.get(metric)
                if latest_value is not None and previous_value:
                    change = abs(latest_value - previous_value) / previous_value
                    changes[metric] = {
                        "latest": latest_value,
                        "previous": previous_value,
                        "relative_change": round(change, 4),
                        "drift_detected": change > 0.2,
                    }
            checks["evaluation_change"] = changes
            if any(c["drift_detected"] for c in changes.values()):
                status = "drift_detected"

    if len(rows) >= 4:
        half = len(rows) // 2
        baseline, recent = rows[:half], rows[half:]

        def avg(items: list[dict[str, Any]], key: str) -> float | None:
            values = [i[key] for i in items if i.get(key) is not None]
            return sum(values) / len(values) if values else None

        request_checks: dict[str, Any] = {}
        for key, threshold in (
            ("input_length", 0.5),
            ("retrieval_score", 0.25),
            ("latency_ms", 0.5),
        ):
            base, rec = avg(baseline, key), avg(recent, key)
            if base and rec is not None:
                change = abs(rec - base) / abs(base)
                request_checks[key] = {
                    "baseline": round(base, 4),
                    "recent": round(rec, 4),
                    "relative_change": round(change, 4),
                    "drift_detected": change > threshold,
                }
        checks["requests"] = request_checks
        if any(c["drift_detected"] for c in request_checks.values()):
            status = "drift_detected"
        elif status == "insufficient_data":
            status = "stable"

    return {
        "method": (
            "Latest evaluation metrics checked against fixed quality "
            "thresholds, plus recent versus earlier logged request "
            "averages. Not a statistical drift platform."
        ),
        "status": status,
        "thresholds": QUALITY_THRESHOLDS,
        "requests_logged": len(rows),
        "evaluations_run": len(evaluations),
        "checks": checks,
    }


__all__ = ["EvaluationRunner", "drift_report", "scan_injection"]
