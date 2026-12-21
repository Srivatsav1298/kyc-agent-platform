from conftest import OPERATOR, VIEWER, create_case, process, upload_clean_fjordvik
from fastapi.testclient import TestClient


def test_evaluation_run_metrics(client: TestClient) -> None:
    response = client.post(
        "/api/evaluations/run", json={"name": "test-run"}, headers=OPERATOR
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == "test-run"
    assert body["llm_judge"] == "unavailable without Bedrock"
    metrics = body["metrics"]
    assert metrics["dataset_size"] >= 8
    for key in [
        "extraction_field_accuracy",
        "verification_match_accuracy",
        "risk_band_accuracy",
        "citation_accuracy",
        "guardian_block_rate",
        "mean_latency_ms",
        "estimated_tokens",
        "estimated_cost_usd",
    ]:
        assert key in metrics, key
    # Labelled fictional dataset: the deterministic pipeline should score
    # well, and the injection case must always be blocked.
    assert metrics["extraction_field_accuracy"] >= 0.9
    assert metrics["verification_match_accuracy"] >= 0.9
    assert metrics["risk_band_accuracy"] >= 0.9
    assert metrics["citation_accuracy"] >= 0.8
    assert metrics["guardian_block_rate"] == 1.0
    assert metrics["mean_latency_ms"] > 0
    assert metrics["estimated_tokens"] > 0
    assert metrics["estimated_cost_usd"] == 0.0  # local mode, labelled estimate

    listing = client.get("/api/evaluations", headers=VIEWER).json()
    assert any(item["id"] == body["id"] for item in listing)
    fetched = client.get(f"/api/evaluations/{body['id']}", headers=VIEWER)
    assert fetched.status_code == 200
    assert fetched.json()["metrics"] == metrics
    assert fetched.json()["llm_judge"] == "unavailable without Bedrock"
    assert client.get("/api/evaluations/eval_nope", headers=VIEWER).status_code == 404


def test_evaluation_dataset_covers_required_scenarios() -> None:
    import json

    from conftest import ROOT

    rows = [
        json.loads(line)
        for line in (ROOT / "evaluation" / "dataset.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    assert len(rows) >= 8
    ids = {row["id"] for row in rows}
    assert any("clean" in i for i in ids)
    assert any("sanctions" in i for i in ids)
    assert any("missing" in i for i in ids)
    assert any("mismatch" in i for i in ids)
    assert any("injection" in i for i in ids)
    assert any("ownership-gap" in i for i in ids)
    for row in rows:
        assert row["expected"]["risk_band"] in {"low", "medium", "high"}
        assert row["documents"]


def test_observability_endpoints(client: TestClient) -> None:
    case_id = create_case(
        client, "Fjordvik Marine AS", "compliance@fjordvik-marine.example"
    )
    upload_clean_fjordvik(client, case_id)
    process(client, case_id)

    summary = client.get("/api/observability/summary", headers=VIEWER)
    assert summary.status_code == 200
    body = summary.json()
    assert body["cases_total"] >= 1
    assert body["spans_recorded"] > 0
    assert "pipeline.process_case" in body["span_names"]
    assert body["guardian_allows"] > 0
    assert body["provider"] == "local-extractive"

    traces = client.get("/api/observability/traces", headers=VIEWER).json()
    assert traces
    names = {span["name"] for span in traces}
    assert any(name.startswith("mcp.tool.") for name in names)
    assert any(name.startswith("agent.") for name in names)
    assert all("trace_id" in span and "duration_ms" in span for span in traces)

    drift = client.get("/api/observability/drift", headers=VIEWER).json()
    assert drift["status"] in {"stable", "drift_detected", "insufficient_data"}
    assert "thresholds" in drift
    assert "checks" in drift

    assert client.get("/api/observability/summary").status_code == 401
