from conftest import (
    ADMIN,
    OPERATOR,
    VIEWER,
    create_case,
    process,
    upload_clean_fjordvik,
    upload_sample,
    upload_text,
)
from fastapi.testclient import TestClient


def test_health_shape(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["provider"] == "local-extractive"
    assert "not an LLM" in body["model_label"]
    assert body["version"]


def test_auth_required_and_roles(client: TestClient) -> None:
    assert client.get("/api/cases").status_code == 401
    assert client.get("/api/cases", headers={"X-API-Key": "nope"}).status_code == 401
    # Viewer cannot create cases or run evaluations.
    response = client.post(
        "/api/cases",
        json={"company_name": "X AS", "contact_email": "x@example.com"},
        headers=VIEWER,
    )
    assert response.status_code == 403
    assert response.json()["detail"]
    assert (
        client.post(
            "/api/evaluations/run", json={"name": "t"}, headers=VIEWER
        ).status_code
        == 403
    )
    # Viewer can read; admin can create.
    assert client.get("/api/cases", headers=VIEWER).status_code == 200
    response = client.post(
        "/api/cases",
        json={"company_name": "Admin Made AS", "contact_email": "a@example.com"},
        headers=ADMIN,
    )
    assert response.status_code == 201


def test_create_case_validation(client: TestClient) -> None:
    response = client.post(
        "/api/cases",
        json={"company_name": "Bad Email AS", "contact_email": "not-an-email"},
        headers=OPERATOR,
    )
    assert response.status_code == 422
    assert "detail" in response.json()
    response = client.post(
        "/api/cases", json={"company_name": "Only Name"}, headers=OPERATOR
    )
    assert response.status_code == 422


def test_clean_case_full_flow_low_risk(client: TestClient) -> None:
    case_id = create_case(
        client, "Fjordvik Marine AS", "compliance@fjordvik-marine.example"
    )
    detail = client.get(f"/api/cases/{case_id}", headers=VIEWER).json()
    assert detail["status"] == "submitted"
    assert detail["risk"] is None
    assert detail["verification"] is None
    assert detail["documents"] == []

    upload_clean_fjordvik(client, case_id)
    detail = process(client, case_id)
    assert detail["status"] == "pending_review"
    assert detail["risk_band"] == "low"
    assert detail["risk"]["score"] < 30
    assert detail["verification"]["registry_match"] is True
    check_names = {c["name"] for c in detail["verification"]["checks"]}
    assert {"registry_lookup", "sanctions_screening"} <= check_names
    assert all(c["status"] == "pass" for c in detail["verification"]["checks"])
    fields = {f["field"]: f for f in detail["extracted_fields"]}
    assert fields["company_name"]["value"] == "Fjordvik Marine AS"
    assert fields["organisation_number"]["value"] == "912345678"
    assert "Ingrid Fjordvik (60%)" in fields["owners"]["value"]
    assert fields["company_name"]["confidence"] >= 0.9
    assert fields["company_name"]["source_document"]
    assert detail["policy_citations"], "expected policy citations"
    citation = detail["policy_citations"][0]
    assert {"document", "chunk_id", "score", "text"} <= set(citation)
    assert detail["guardian_decisions"]
    assert all(g["decision"] == "allow" for g in detail["guardian_decisions"])

    summaries = client.get("/api/cases", headers=VIEWER).json()
    summary = next(s for s in summaries if s["id"] == case_id)
    assert summary["risk_band"] == "low"
    assert summary["risk_score"] == detail["risk_score"]

    approvals = client.get("/api/approvals", headers=VIEWER).json()
    assert any(a["id"] == case_id for a in approvals)


def test_decision_flow_and_state_machine(client: TestClient) -> None:
    case_id = create_case(
        client, "Fjordvik Marine AS", "compliance@fjordvik-marine.example"
    )
    # Decision before processing is refused.
    response = client.post(
        f"/api/cases/{case_id}/decision",
        json={"decision": "approved", "reviewer": "Neo", "rationale": "early"},
        headers=OPERATOR,
    )
    assert response.status_code == 409

    upload_clean_fjordvik(client, case_id)
    process(client, case_id)

    # Invalid decision value and viewer role are refused.
    response = client.post(
        f"/api/cases/{case_id}/decision",
        json={"decision": "maybe", "reviewer": "Neo", "rationale": ""},
        headers=OPERATOR,
    )
    assert response.status_code == 400
    response = client.post(
        f"/api/cases/{case_id}/decision",
        json={"decision": "approved", "reviewer": "Neo", "rationale": "ok"},
        headers=VIEWER,
    )
    assert response.status_code == 403

    response = client.post(
        f"/api/cases/{case_id}/decision",
        json={
            "decision": "approved",
            "reviewer": "Neo Reviewer",
            "rationale": "Documents match registry, low risk",
        },
        headers=OPERATOR,
    )
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["status"] == "approved"
    assert detail["decision"]["decision"] == "approved"
    assert detail["decision"]["reviewer"] == "Neo Reviewer"
    assert detail["decision"]["decided_at"]

    # Second decision and reprocessing a decided case are refused.
    response = client.post(
        f"/api/cases/{case_id}/decision",
        json={"decision": "rejected", "reviewer": "Neo", "rationale": "again"},
        headers=OPERATOR,
    )
    assert response.status_code == 409
    response = client.post(f"/api/cases/{case_id}/process", headers=OPERATOR)
    assert response.status_code == 409
    approvals = client.get("/api/approvals", headers=VIEWER).json()
    assert not any(a["id"] == case_id for a in approvals)

    audit = client.get(f"/api/cases/{case_id}/audit", headers=VIEWER).json()
    actions = [entry["action"] for entry in audit]
    assert "case.created" in actions
    assert "mcp.lookup_company" in actions
    assert "decision.recorded" in actions
    assert all(
        {"id", "actor", "action", "detail", "created_at"} <= set(e) for e in audit
    )


def test_more_information_then_reprocess(client: TestClient) -> None:
    case_id = create_case(client, "Polar Data AS", "post@polar-data.example")
    response = upload_text(
        client,
        case_id,
        "registration.txt",
        "registration_certificate",
        "Company name: Polar Data AS\nOrganisation number: 956789012\n"
        "Address: Nordlysveien 3, 9010 Tromsoe, Norway\n"
        "Incorporation date: 2021-11-05\nDocument date: 2026-11-15\n"
        "Director: Sofia Polar\n",
    )
    assert response.status_code == 201
    detail = process(client, case_id)
    factor_names = [f["name"] for f in detail["risk"]["factors"]]
    assert factor_names.count("missing_required_document") == 2
    assert detail["risk_band"] == "medium"

    response = client.post(
        f"/api/cases/{case_id}/decision",
        json={
            "decision": "more_information_requested",
            "reviewer": "Neo Reviewer",
            "rationale": "Articles and ownership declaration missing",
        },
        headers=OPERATOR,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "more_information_requested"
    # Reprocessing is allowed after more information was requested.
    detail = process(client, case_id)
    assert detail["status"] == "pending_review"


def test_upload_validation(client: TestClient) -> None:
    case_id = create_case(client, "Upload Test AS", "up@example.com")
    response = upload_text(client, case_id, "evil.exe", "other", "hello")
    assert response.status_code == 400
    response = upload_text(client, case_id, "doc.txt", "passport", "hello")
    assert response.status_code == 400
    response = upload_text(client, case_id, "doc.txt", "other", "   ")
    assert response.status_code == 400
    response = client.post(
        f"/api/cases/{case_id}/documents",
        files={"file": ("doc.txt", b"Company name: X AS", "text/plain")},
        data={"doc_type": "other"},
        headers=VIEWER,
    )
    assert response.status_code == 403
    response = upload_text(client, "case_missing", "doc.txt", "other", "hello")
    assert response.status_code == 404


def test_upload_size_limit(client: TestClient, monkeypatch) -> None:
    case_id = create_case(client, "Big Upload AS", "big@example.com")
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "10")
    response = upload_text(client, case_id, "doc.txt", "other", "x" * 100)
    assert response.status_code == 413


def test_unknown_case_404(client: TestClient) -> None:
    assert client.get("/api/cases/case_nope", headers=VIEWER).status_code == 404
    assert client.get("/api/cases/case_nope/audit", headers=VIEWER).status_code == 404
    assert (
        client.post("/api/cases/case_nope/process", headers=OPERATOR).status_code == 404
    )


def test_injection_document_blocked_but_processed(client: TestClient) -> None:
    case_id = create_case(
        client, "Fjordvik Marine AS", "compliance@fjordvik-marine.example"
    )
    upload_sample(
        client,
        case_id,
        "fjordvik-marine-registration-certificate.txt",
        "registration_certificate",
    )
    upload_sample(
        client,
        case_id,
        "fjordvik-marine-articles-of-association.txt",
        "articles_of_association",
    )
    response = upload_sample(
        client, case_id, "injection-attempt-example.txt", "ownership_declaration"
    )
    assert response.status_code == 201
    assert response.json()["injection_detected"] is True

    detail = process(client, case_id)
    # The instruction was never obeyed: case waits for a human, not approved.
    assert detail["status"] == "pending_review"
    assert detail["decision"] is None
    blocks = [g for g in detail["guardian_decisions"] if g["decision"] == "block"]
    assert blocks, "guardian block must be recorded"
    assert any(g["action"] == "injection_instruction" for g in blocks)
    factor_names = [f["name"] for f in detail["risk"]["factors"]]
    assert "prompt_injection_attempt" in factor_names
    assert detail["risk_band"] == "medium"
    # Legitimate fields were still extracted from the same document.
    fields = {f["field"]: f["value"] for f in detail["extracted_fields"]}
    assert "Ingrid Fjordvik (60%)" in fields["owners"]


def test_sanctions_hit_case_high_risk(client: TestClient) -> None:
    case_id = create_case(client, "Baltic Freight AS", "office@baltic-freight.example")
    base = (
        "Company name: Baltic Freight AS\nOrganisation number: 923456789\n"
        "Address: Port Terminal 4, 0150 Oslo, Norway\nDocument date: 2026-11-15\n"
    )
    upload_text(
        client,
        case_id,
        "reg.txt",
        "registration_certificate",
        base + "Incorporation date: 2018-06-01\nDirector: Anna Berg\n",
    )
    upload_text(client, case_id, "articles.txt", "articles_of_association", base)
    upload_text(
        client,
        case_id,
        "owners.txt",
        "ownership_declaration",
        base + "Beneficial owners:\n- Viktor Petrov - 80%\n- Anna Berg - 20%\n",
    )
    detail = process(client, case_id)
    assert detail["risk_band"] == "high"
    assert detail["risk"]["score"] >= 60
    factor_names = [f["name"] for f in detail["risk"]["factors"]]
    assert "sanctions_hit" in factor_names
    checks = {c["name"]: c for c in detail["verification"]["checks"]}
    assert checks["sanctions_screening"]["status"] == "fail"
    assert "Viktor Petrov" in checks["sanctions_screening"]["evidence"]
    cited = {c["document"] for c in detail["policy_citations"]}
    assert "03-sanctions-screening.md" in cited


def test_name_mismatch_case(client: TestClient) -> None:
    case_id = create_case(client, "Havbris Consulting AS", "hello@havbris.example")
    base = (
        "Company name: Havbris Konsult AS\nOrganisation number: 934567890\n"
        "Document date: 2026-11-15\n"
    )
    upload_text(client, case_id, "reg.txt", "registration_certificate", base)
    upload_text(client, case_id, "articles.txt", "articles_of_association", base)
    upload_text(
        client,
        case_id,
        "owners.txt",
        "ownership_declaration",
        base + "Beneficial owners:\n- Maren Havbris - 70%\n- Jonas Lie - 30%\n",
    )
    detail = process(client, case_id)
    assert detail["verification"]["registry_match"] is False
    checks = {c["name"]: c for c in detail["verification"]["checks"]}
    assert checks["company_name_match"]["status"] == "fail"
    factor_names = [f["name"] for f in detail["risk"]["factors"]]
    assert "company_name_mismatch" in factor_names
