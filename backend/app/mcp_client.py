from __future__ import annotations

import asyncio
import json
import os
import sys
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .config import BACKEND_DIR, get_settings
from .observability import tracer

READ_TOOLS = {
    "lookup_company",
    "get_registry_owners",
    "check_sanctions_list",
    "get_case_history",
}


def _server_parameters(role: str) -> StdioServerParameters:
    settings = get_settings()
    env = {
        **os.environ,
        "PYTHONPATH": str(BACKEND_DIR),
        "MCP_CALLER_ROLE": role,
        "DATA_DIR": str(settings.data_dir),
        "SAMPLE_DATA_DIR": str(settings.sample_data_dir),
        "EVALUATION_DIR": str(settings.evaluation_dir),
        "MODEL_PROVIDER": settings.model_provider,
        "ANONYMIZED_TELEMETRY": "False",
    }
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp_server"],
        env=env,
        cwd=str(BACKEND_DIR),
    )


def _result_text(result: Any) -> str:
    parts = []
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if text:
            parts.append(text)
    return "\n".join(parts)


def _parse_result(name: str, result: Any) -> dict[str, Any]:
    if getattr(result, "is_error", False):
        raise RuntimeError(_result_text(result) or f"MCP tool {name} failed")
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        if set(structured.keys()) == {"result"} and isinstance(
            structured["result"], dict
        ):
            return structured["result"]
        return structured
    text = _result_text(result)
    if text:
        try:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else {"result": parsed}
        except json.JSONDecodeError:
            return {"result": text}
    return {}


async def call_mcp_tools(
    calls: list[tuple[str, dict[str, Any]]],
    role: str = "viewer",
    timeout_seconds: float = 30.0,
) -> dict[str, dict[str, Any]]:
    """Invoke several tools in one real MCP client session over stdio."""

    async def _run() -> dict[str, dict[str, Any]]:
        raw: list[tuple[str, Any]] = []
        async with stdio_client(_server_parameters(role)) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                for name, arguments in calls:
                    with tracer.start_as_current_span(f"mcp.tool.{name}") as span:
                        span.set_attribute("mcp.tool", name)
                        span.set_attribute("mcp.role", role)
                        raw.append((name, await session.call_tool(name, arguments)))
        # Parse after leaving the session contexts so tool refusals raise a
        # clean RuntimeError instead of an anyio ExceptionGroup.
        return {name: _parse_result(name, result) for name, result in raw}

    return await asyncio.wait_for(_run(), timeout=timeout_seconds)


async def call_mcp_tool(
    name: str,
    arguments: dict[str, Any],
    role: str = "viewer",
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Invoke one tool through a real MCP client session over stdio.

    Read tools are retried once on transport failure; writes never are.
    """
    attempts = 2 if name in READ_TOOLS else 1
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            results = await call_mcp_tools(
                [(name, arguments)], role=role, timeout_seconds=timeout_seconds
            )
            return results[name]
        except Exception as exc:
            last_error = exc
            # Tool-level refusals (approval gate, validation) are not retried.
            message = str(exc).lower()
            if any(
                marker in message
                for marker in ("approval", "permission", "required", "must", "unknown")
            ):
                raise
            if attempt + 1 >= attempts:
                raise
            await asyncio.sleep(0.3)
    raise RuntimeError(str(last_error))


async def list_mcp_tools(role: str = "viewer") -> list[str]:
    async with stdio_client(_server_parameters(role)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.list_tools()
    return [tool.name for tool in result.tools]
