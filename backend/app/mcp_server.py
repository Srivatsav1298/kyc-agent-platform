"""MCP server over stdio using the official MCP Python SDK (v2 MCPServer).

Run with: python -m app.mcp_server
Caller role arrives through MCP_CALLER_ROLE, set by the spawning client.
The registry and sanctions data are fictional demonstration data in SQLite,
seeded from sample_data/registry.json. The only write tool,
record_case_decision, refuses to run without a valid human approval record
matching the case and decision.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .config import get_settings
from .db import DECISIONS, Database, now_iso

ROLE_RANK = {"viewer": 1, "operator": 2, "admin": 3}
CALLER_ROLE = os.getenv("MCP_CALLER_ROLE", "viewer")

settings = get_settings()
db = Database(settings)

server = MCPServer(
    name="kyc-agent-platform-tools",
    description=(
        "Fictional company registry, sanctions screening and case history "
        "tools with role checks, plus an approval gated decision write."
    ),
)


def _require(minimum: str) -> None:
    if ROLE_RANK.get(CALLER_ROLE, 0) < ROLE_RANK[minimum]:
        raise ToolError(
            f"Role {CALLER_ROLE} cannot perform this operation; {minimum} required"
        )


def _validate_org_number(value: str) -> str:
    cleaned = re.sub(r"\s+", "", value or "")
    if cleaned and not re.fullmatch(r"[0-9]{9}", cleaned):
        raise ToolError("organisation_number must be 9 digits")
    return cleaned


@server.tool(
    description=(
        "Look up a company in the fictional demonstration registry by "
        "9 digit organisation number and/or company name."
    )
)
def lookup_company(
    organisation_number: str = "", company_name: str = ""
) -> dict[str, Any]:
    _require("viewer")
    org = _validate_org_number(organisation_number)
    if not org and not company_name.strip():
        raise ToolError("organisation_number or company_name is required")
    company = db.lookup_company(org, company_name.strip())
    return {
        "found": company is not None,
        "company": company,
        "demonstration_data": True,
    }


@server.tool(description="Get registered owners for a fictional registry company.")
def get_registry_owners(organisation_number: str) -> dict[str, Any]:
    _require("viewer")
    org = _validate_org_number(organisation_number)
    if not org:
        raise ToolError("organisation_number is required")
    owners = db.registry_owners(org)
    return {
        "organisation_number": org,
        "owners": owners,
        "demonstration_data": True,
    }


@server.tool(
    description=(
        "Screen names against the fictional demonstration sanctions list. "
        "Returns any hits with list name and reason."
    )
)
def check_sanctions_list(names: list[str]) -> dict[str, Any]:
    _require("viewer")
    cleaned = [n.strip() for n in names if n and n.strip()]
    if not cleaned:
        raise ToolError("names must contain at least one non empty name")
    if len(cleaned) > 50:
        raise ToolError("names is limited to 50 entries per call")
    hits = db.check_sanctions(cleaned)
    return {"checked": cleaned, "hits": hits, "demonstration_data": True}


@server.tool(description="Get prior KYC case history for a company name.")
def get_case_history(
    company_name: str,
    organisation_number: str = "",
    exclude_case_id: str = "",
) -> dict[str, Any]:
    _require("viewer")
    if not company_name.strip():
        raise ToolError("company_name is required")
    org = _validate_org_number(organisation_number)
    history = db.case_history(company_name.strip(), org, exclude_case_id)
    return {"cases": history, "demonstration_data": True}


@server.tool(
    description=(
        "Record a human KYC case decision. Requires operator role and a "
        "valid approval record matching the case and decision; refuses "
        "without one. Idempotent per approval record."
    )
)
def record_case_decision(
    approval_id: str,
    case_id: str,
    decision: str,
) -> dict[str, Any]:
    _require("operator")
    if decision not in DECISIONS:
        raise ToolError(f"decision must be one of {', '.join(DECISIONS)}")
    if not approval_id.strip():
        raise ToolError("Unknown approval; a human approval record is required")
    approval = db.get_approval(approval_id.strip())
    if approval is None:
        raise ToolError("Unknown approval; a human approval record is required")
    if approval["status"] != "approved":
        raise ToolError(f"Approval {approval_id} is {approval['status']}, not approved")
    if approval["case_id"] != case_id:
        raise ToolError("Approval does not match this case")
    if approval["decision"] != decision:
        raise ToolError("Approval does not match this decision")
    if approval.get("executed"):
        result = approval.get("result_json")
        return {
            "status": "already_executed",
            "result": json.loads(result) if result else None,
            "demonstration_data": True,
        }
    case = db.get_case_row(case_id)
    if case is None:
        raise ToolError(f"Unknown case: {case_id}")
    if case["status"] != "pending_review":
        raise ToolError(
            f"Case is {case['status']}, not pending_review; decision cannot be recorded"
        )
    decision_record = {
        "decision": decision,
        "reviewer": approval["reviewer"],
        "rationale": approval["rationale"],
        "decided_at": now_iso(),
    }
    db.update_case(case_id, status=decision, decision_json=json.dumps(decision_record))
    result = {
        "status": "recorded",
        "case_id": case_id,
        "decision": decision_record,
        "demonstration_data": True,
    }
    db.mark_approval_executed(approval_id, result)
    db.audit(
        CALLER_ROLE,
        "mcp.record_case_decision",
        f"Decision {decision} recorded for case {case_id} "
        f"by reviewer {approval['reviewer']} (approval {approval_id})",
        case_id=case_id,
    )
    return result


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
