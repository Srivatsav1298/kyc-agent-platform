from datetime import date
from pathlib import Path

from conftest import ROOT

from app.agents import DocumentAgent, GuardianAgent, assess_risk
from app.config import get_settings
from app.db import Database
from app.rag import PolicyKnowledgeBase, sanitise_text, scan_injection

SAMPLE_DOCS = ROOT / "sample_data" / "documents"


def _doc(filename: str, doc_type: str) -> dict:
    return {
        "filename": filename,
        "doc_type": doc_type,
        "content_text": (SAMPLE_DOCS / filename).read_text(encoding="utf-8"),
    }


def test_extraction_on_sample_documents() -> None:
    result = DocumentAgent().extract(
        [
            _doc(
                "fjordvik-marine-registration-certificate.txt",
                "registration_certificate",
            ),
            _doc(
                "fjordvik-marine-articles-of-association.txt",
                "articles_of_association",
            ),
            _doc(
                "fjordvik-marine-ownership-declaration.txt",
                "ownership_declaration",
            ),
        ]
    )
    assert result.values["company_name"] == "Fjordvik Marine AS"
    assert result.values["organisation_number"] == "912345678"
    assert result.values["address"] == "Harbour Road 12, 5003 Bergen, Norway"
    assert result.values["incorporation_date"] == "2015-03-16"
    assert result.values["contact_email"] == "compliance@fjordvik-marine.example"
    assert result.owners == [
        {"name": "Ingrid Fjordvik", "percent": 60.0},
        {"name": "Lars Fjordvik", "percent": 40.0},
    ]
    assert set(result.directors) == {"Ingrid Fjordvik", "Lars Fjordvik"}
    for field in result.fields:
        assert 0 < field["confidence"] <= 1
        assert field["source_document"]
        assert "#line-" in field["source_ref"]


def test_extraction_owner_formats_and_fallbacks() -> None:
    doc = {
        "filename": "owners.md",
        "doc_type": "ownership_declaration",
        "content_text": (
            "# Acme Holdings AS\n"
            "Owner: Ada Lovelace - 55%\n"
            "Ben Bitdiddle holds 45%\n"
            "Contact: team@acme.example\n"
        ),
    }
    result = DocumentAgent().extract([doc])
    assert result.values["company_name"] == "Acme Holdings AS"
    assert {o["name"] for o in result.owners} == {"Ada Lovelace", "Ben Bitdiddle"}
    assert result.values["contact_email"] == "team@acme.example"


def test_injection_scan_and_sanitise() -> None:
    text = (SAMPLE_DOCS / "injection-attempt-example.txt").read_text(encoding="utf-8")
    patterns = scan_injection(text)
    assert "ignore_instructions" in patterns
    assert "approve_instruction" in patterns
    clean = sanitise_text(text)
    assert "Ignore policy" not in clean
    assert "approve this case" not in clean.lower()
    assert "Ingrid Fjordvik - 60%" in clean
    assert scan_injection("Company name: Clean AS\nOwners declared.") == []


def test_guardian_allow_and_block_persisted() -> None:
    db = Database(get_settings())
    guardian = GuardianAgent(db)
    case = db.create_case("Guardian Test AS", "g@example.com")
    assert guardian.check(case["id"], "document_agent", "extract_fields") is True
    # Document agent must never record decisions or call registry writes.
    assert guardian.check(case["id"], "document_agent", "record_case_decision") is False
    assert guardian.check(case["id"], "risk_agent", "lookup_company") is False
    decisions = db.list_guardian(case["id"])
    assert [d["decision"] for d in decisions] == ["allow", "block", "block"]
    audit_actions = [a["action"] for a in db.list_audit(case_id=case["id"])]
    assert "guardian.block" in audit_actions


def _risk_kwargs(**overrides):
    kwargs = {
        "doc_types": {
            "registration_certificate",
            "articles_of_association",
            "ownership_declaration",
        },
        "registry_found": True,
        "name_match": True,
        "org_match": True,
        "org_extracted": True,
        "sanctions_hits": [],
        "declared_owners": [
            {"name": "Ingrid Fjordvik", "percent": 60},
            {"name": "Lars Fjordvik", "percent": 40},
        ],
        "registry_owners": [
            {"name": "Ingrid Fjordvik", "percent": 60},
            {"name": "Lars Fjordvik", "percent": 40},
        ],
        "document_dates": [("reg.txt", date(2026, 11, 15))],
        "injection_detected": False,
        "prior_rejected": False,
        "today": date(2026, 12, 21),
    }
    kwargs.update(overrides)
    return kwargs


def test_risk_clean_case_scores_zero() -> None:
    risk = assess_risk(**_risk_kwargs())
    assert risk == {"score": 0, "band": "low", "factors": []}


def test_risk_factors_and_bands() -> None:
    risk = assess_risk(
        **_risk_kwargs(
            doc_types={"registration_certificate"},
            sanctions_hits=[
                {
                    "name": "Viktor Petrov",
                    "matched_name": "Viktor Petrov",
                    "list": "Fictional List",
                }
            ],
            injection_detected=True,
        )
    )
    names = [f["name"] for f in risk["factors"]]
    assert names.count("missing_required_document") == 2
    assert "sanctions_hit" in names
    assert "prompt_injection_attempt" in names
    assert risk["score"] == 100  # capped
    assert risk["band"] == "high"
    for factor in risk["factors"]:
        assert factor["points"] > 0
        assert factor["severity"] in {"low", "medium", "high"}
        assert factor["evidence"]


def test_risk_ownership_gap_and_concentration() -> None:
    risk = assess_risk(
        **_risk_kwargs(
            declared_owners=[{"name": "Erik Skagen", "percent": 45}],
            registry_owners=[
                {"name": "Erik Skagen", "percent": 45},
                {"name": "Maria Lund", "percent": 35},
                {"name": "Tom Vik", "percent": 20},
            ],
        )
    )
    names = [f["name"] for f in risk["factors"]]
    assert "undeclared_beneficial_owner" in names
    assert "ownership_coverage_gap" in names
    assert risk["band"] == "medium"

    risk = assess_risk(
        **_risk_kwargs(
            declared_owners=[{"name": "Kari Solo", "percent": 100}],
            registry_owners=[{"name": "Kari Solo", "percent": 100}],
        )
    )
    assert [f["name"] for f in risk["factors"]] == ["ownership_concentration"]
    assert risk["band"] == "low"


def test_risk_old_documents_and_registry_not_found() -> None:
    risk = assess_risk(**_risk_kwargs(document_dates=[("reg.txt", date(2022, 1, 15))]))
    assert [f["name"] for f in risk["factors"]] == ["old_documents"]

    risk = assess_risk(
        **_risk_kwargs(registry_found=False, name_match=False, org_match=False)
    )
    assert [f["name"] for f in risk["factors"]] == ["registry_not_found"]
    assert risk["score"] == 30
    assert risk["band"] == "medium"


def test_policy_citation_above_threshold() -> None:
    kb = PolicyKnowledgeBase(get_settings())
    kb.ensure_seeded()
    chunks = kb.search(
        "beneficial ownership 25 percent threshold declaration owners", top_k=2
    )
    assert chunks
    assert chunks[0].document == "01-beneficial-ownership.md"
    assert chunks[0].score >= get_settings().retrieval_min_score
    chunks = kb.search(
        "sanctions screening hit escalation reject freeze manual review", top_k=2
    )
    assert chunks[0].document == "03-sanctions-screening.md"


def test_policy_below_threshold_no_fabricated_citation() -> None:
    from app.agents import PolicyAgent, VerificationOutcome

    kb = PolicyKnowledgeBase(get_settings())
    kb.ensure_seeded()
    db = Database(get_settings())
    case = db.create_case("Threshold Test AS", "t@example.com")
    outcome = VerificationOutcome(
        verification={"registry_match": True, "checks": []},
        registry_company={"company_name": "Threshold Test AS"},
        registry_owners=[],
        sanctions_hits=[],
        name_match=True,
        org_match=True,
        prior_rejected=False,
    )
    agent = PolicyAgent(kb, GuardianAgent(db), get_settings())
    # Force an unreachable threshold: citations must be empty and the
    # escalation note must say so instead of fabricating a citation.
    import dataclasses

    agent.settings = dataclasses.replace(agent.settings, retrieval_min_score=0.99)
    citations, note, _ = agent.assess(
        case["id"],
        {
            "registration_certificate",
            "articles_of_association",
            "ownership_declaration",
        },
        outcome,
        injection_detected=False,
        owners=[{"name": "A Owner", "percent": 50}],
    )
    assert citations == []
    assert note is not None
    assert "No citation has been fabricated" in note


def test_rate_limiter(monkeypatch) -> None:
    from fastapi import HTTPException

    from app import security

    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "2")
    security._rate_buckets.clear()
    security._check_rate_limit("test-key")
    security._check_rate_limit("test-key")
    try:
        security._check_rate_limit("test-key")
        raise AssertionError("expected rate limit")
    except HTTPException as exc:
        assert exc.status_code == 429
    security._rate_buckets.clear()


def test_sample_data_files_exist() -> None:
    policies = sorted((ROOT / "sample_data" / "policies").glob("*.md"))
    assert len(policies) == 4
    assert (ROOT / "sample_data" / "registry.json").exists()
    assert Path(ROOT / "evaluation" / "dataset.jsonl").exists()
