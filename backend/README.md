# KYC Agent Platform backend

FastAPI backend for the fictional corporate KYC demonstration. Registry,
sanctions list, policies and sample documents are invented demonstration
data (see `../sample_data/`). Local mode is deterministic and extractive;
it is not an LLM. Bedrock via Strands is optional
(`MODEL_PROVIDER=bedrock`) and untested live.

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.main:app --reload --port 8000
```

Demo API keys (local demonstration only, override via environment):
`demo-viewer-key`, `demo-operator-key`, `demo-admin-key`, sent as the
`X-API-Key` header. Roles are viewer < operator < admin.

## Verify

```bash
.venv/bin/python -m pytest
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy app
```

The MCP server runs over stdio (`python -m app.mcp_server`) and is spawned
by the backend's real MCP client session during verification and decision
recording. Data (SQLite, Chroma, MLflow file store) lives under `DATA_DIR`
(default `../data`).
