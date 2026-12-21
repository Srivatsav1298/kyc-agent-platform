# KYC Agent Platform

I built this project to show how I would design an agent system for a regulated bank workflow. A business customer uploads onboarding documents. A team of specialised agents extracts the facts, checks them against a company registry, reads the relevant policy, scores the risk and prepares a case file. A person then makes the decision. The agents never approve a customer on their own.

That boundary is the point of the project. Banks do not need a chatbot that sounds confident. They need software that does the slow preparation work, shows its evidence, refuses unsafe instructions and leaves a record that an auditor can follow.

## What happens to a case

1. A case is created and documents are uploaded in PDF, text or Markdown form.
2. The document agent extracts the company name, organisation number, address, incorporation date, owners with ownership percentages, directors and contact details. Every field carries a confidence score and a reference to the source document.
3. The verification agent checks the extracted facts against a fictional company registry and a fictional sanctions list. It reaches those records through a real MCP server over stdio, using the official MCP Python SDK and a real client session.
4. The policy agent retrieves the governing KYC policy passages and cites the document, chunk and score behind each one. When retrieval confidence is too low it escalates instead of inventing a citation.
5. The risk agent scores the case with plain deterministic rules. Missing documents, name mismatches, undeclared owners at or above the 25 percent threshold, sanctions hits, concentrated ownership, old documents and injection attempts each add points with written evidence.
6. The guardian agent checks every action against an allow list for each agent. It scans uploaded documents for prompt injection, blocks instructions hidden inside them and records every allow and block decision.
7. The case waits in a review queue. A reviewer approves, rejects or requests more information with their name and rationale. The decision is recorded through an MCP write tool that refuses to run without a matching human approval record.
8. Every agent step, tool call, guardian decision and human decision lands in a persisted audit log with timestamps and actors.

## Honest labels

I care about systems that say what they are, so the boundaries are stated plainly.

1. All companies, people, documents, registry records, sanctions entries and policies in this repository are fictional demonstration data.
2. The default local mode is deterministic extraction with patterns and heuristics. It is not a language model, and the interface says so wherever the provider is shown.
3. An optional Amazon Bedrock path through the Strands Agents SDK is wired behind configuration. It needs AWS credentials from the standard credential chain and model access in the chosen region. I have not tested it against a live AWS account, so I do not claim that it has run in production.
4. This is not a production KYC system. A human decision is always required, and real deployment would need real identity, real registry integrations, legal review and model risk governance.
5. Token and cost figures in evaluation are labelled estimates. Local mode costs nothing and reports zero.

## Measured results

I ran the labelled evaluation set of 10 fictional cases through the full pipeline on 21 December 2026. The set covers a clean case, a sanctions hit, a name mismatch, an ownership gap, missing documents, a prompt injection attempt, an unknown company, old documents, concentrated ownership and four equal owners.

| Metric | Result |
| --- | --- |
| Extraction field accuracy | 1.00 |
| Verification match accuracy | 1.00 |
| Risk band accuracy | 1.00 |
| Citation accuracy | 1.00 |
| Guardian block rate on injection cases | 1.00 |
| Mean latency per case | 1140 ms |
| Estimated tokens for the run | 2532 |
| Estimated cost in local mode | 0 USD |

Read those perfect scores with care. I authored the dataset alongside the system and the documents follow a clear template, so the numbers prove internal consistency and working plumbing. They do not prove generalisation to messy real documents. The evaluation runner computes every metric from real pipeline runs and logs the run to a local MLflow store. The language model judge reports itself as unavailable without Bedrock rather than inventing a score.

## Architecture at a glance

The backend is Python 3.12 with FastAPI and Pydantic. Case data, audit records, guardian decisions and the fictional registry live in SQLite. Policy retrieval uses ChromaDB with a local hashed ngram embedding that I document as a lexical fallback rather than semantic search. OpenTelemetry traces cover the API, each agent, retrieval and every MCP tool call, with summary, trace and quality threshold endpoints. Role based API keys separate viewer, operator and admin access, with rate limiting and structured JSON logging.

The frontend is React with TypeScript and Vite. It shows the case list, a case workspace with extracted fields and confidence bars, verification checks, policy citations, the risk breakdown, guardian decisions, the audit timeline, the approval queue, the evaluation dashboard and the observability views.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the full design and diagram.

## Run it locally

Backend:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --port 8000
```

Frontend, in a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 and use the demo operator key shown in the interface. Create a case for Fjordvik Marine AS, upload the four sample documents from `sample_data/documents`, run processing, then decide the case from the review queue. Upload `injection-attempt-example.txt` to a second case to watch the guardian block the hidden instruction and raise the risk score.

With Docker:

```bash
docker compose up --build
```

## Tests and checks

```bash
cd backend
ruff check app tests
ruff format --check app tests
mypy app
python -m pytest -q
```

The suite currently holds 32 tests covering extraction accuracy on the samples, real MCP tool invocation, refusal of the decision write tool without an approval record, guardian blocking of injection, the decision state machine, role based access, risk factors, policy citation and low confidence escalation, sanctions handling, evaluation metrics and observability. GitHub Actions runs lint, format, type checks, tests, the frontend build, both Docker image builds and compose validation.

## Why I built it this way

My view is simple. In regulated industries the winning agent systems will be the ones that combine capable automation with visible evidence, strict permissions and a human who remains accountable. This project is my working proof of that view, built with the same stack I use professionally: Python, FastAPI, MCP, retrieval with citations, evaluation with MLflow, OpenTelemetry and React.
