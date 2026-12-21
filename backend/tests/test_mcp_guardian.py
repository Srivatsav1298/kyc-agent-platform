import asyncio

import pytest
from conftest import OPERATOR, create_case, process, upload_clean_fjordvik
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import Database
from app.mcp_client import call_mcp_tool, call_mcp_tools, list_mcp_tools


def run(coro):
    return asyncio.run(coro)


def test_mcp_tools_listed() -> None:
    tools = run(list_mcp_tools(role="viewer"))
    assert set(tools) == {
        "lookup_company",
        "get_registry_owners",
        "check_sanctions_list",
        "get_case_history",
        "record_case_decision",
    }


def test_mcp_lookup_company_real_session() -> None:
    result = run(
        call_mcp_tool(
            "lookup_company",
            {"organisation_number": "912345678", "company_name": ""},
            role="viewer",
        )
    )
    assert result["found"] is True
    assert result["company"]["company_name"] == "Fjordvik Marine AS"
    assert result["demonstration_data"] is True

    result = run(
        call_mcp_tool(
            "lookup_company",
            {"organisation_number": "978901234", "company_name": "Ghost Trading AS"},
            role="viewer",
        )
    )
    assert result["found"] is False
    assert result["company"] is None


def test_mcp_registry_owners_and_sanctions() -> None:
    results = run(
        call_mcp_tools(
            [
                ("get_registry_owners", {"organisation_number": "912345678"}),
                (
                    "check_sanctions_list",
                    {"names": ["Ingrid Fjordvik", "Viktor Petrov"]},
                ),
                (
                    "get_case_history",
                    {"company_name": "Fjordvik Marine AS"},
                ),
            ],
            role="operator",
        )
    )
    owners = results["get_registry_owners"]["owners"]
    assert {o["name"] for o in owners} == {"Ingrid Fjordvik", "Lars Fjordvik"}
    hits = results["check_sanctions_list"]["hits"]
    assert len(hits) == 1
    assert hits[0]["name"] == "Viktor Petrov"
    assert "cases" in results["get_case_history"]


def test_mcp_validation_errors() -> None:
    with pytest.raises(RuntimeError) as excinfo:
        run(
            call_mcp_tool(
                "lookup_company",
                {"organisation_number": "123", "company_name": ""},
                role="viewer",
            )
        )
    assert "9 digits" in str(excinfo.value)
    with pytest.raises(RuntimeError):
        run(call_mcp_tool("check_sanctions_list", {"names": []}, role="viewer"))


def test_mcp_record_decision_refuses_without_approval(
    client: TestClient,
) -> None:
    case_id = create_case(
        client, "Fjordvik Marine AS", "compliance@fjordvik-marine.example"
    )
    upload_clean_fjordvik(client, case_id)
    process(client, case_id)

    # No approval record at all.
    with pytest.raises(RuntimeError) as excinfo:
        run(
            call_mcp_tool(
                "record_case_decision",
                {
                    "approval_id": "appr_does_not_exist",
                    "case_id": case_id,
                    "decision": "approved",
                },
                role="operator",
            )
        )
    assert "approval" in str(excinfo.value).lower()

    # Empty approval id.
    with pytest.raises(RuntimeError):
        run(
            call_mcp_tool(
                "record_case_decision",
                {"approval_id": "", "case_id": case_id, "decision": "approved"},
                role="operator",
            )
        )

    # Viewer role cannot use the write tool even with a real approval.
    db = Database(get_settings())
    approval = db.create_approval(case_id, "approved", "Neo Reviewer", "ok")
    with pytest.raises(RuntimeError) as excinfo:
        run(
            call_mcp_tool(
                "record_case_decision",
                {
                    "approval_id": approval["id"],
                    "case_id": case_id,
                    "decision": "approved",
                },
                role="viewer",
            )
        )
    assert "operator" in str(excinfo.value).lower()

    # Approval for a different decision does not match.
    with pytest.raises(RuntimeError) as excinfo:
        run(
            call_mcp_tool(
                "record_case_decision",
                {
                    "approval_id": approval["id"],
                    "case_id": case_id,
                    "decision": "rejected",
                },
                role="operator",
            )
        )
    assert "does not match" in str(excinfo.value).lower()

    # Case is still pending review after every refusal.
    detail = client.get(f"/api/cases/{case_id}", headers=OPERATOR).json()
    assert detail["status"] == "pending_review"

    # The matching approval records the decision, idempotently.
    result = run(
        call_mcp_tool(
            "record_case_decision",
            {
                "approval_id": approval["id"],
                "case_id": case_id,
                "decision": "approved",
            },
            role="operator",
        )
    )
    assert result["status"] == "recorded"
    result = run(
        call_mcp_tool(
            "record_case_decision",
            {
                "approval_id": approval["id"],
                "case_id": case_id,
                "decision": "approved",
            },
            role="operator",
        )
    )
    assert result["status"] == "already_executed"
    detail = client.get(f"/api/cases/{case_id}", headers=OPERATOR).json()
    assert detail["status"] == "approved"
