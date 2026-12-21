# Architecture

This document explains how the KYC Agent Platform is put together and why each boundary exists. The design goal is a case file that a reviewer can trust: every fact has a source, every policy claim has a citation, every action has a permission check and every decision has a named human behind it.

## System diagram

```mermaid
flowchart TD
    UI[React case workspace] --> API[FastAPI service]
    API --> GUARD[Guardian agent]
    API --> DOC[Document agent]
    API --> VER[Verification agent]
    API --> POL[Policy agent]
    API --> RISK[Risk agent]
    VER --> MCP[MCP server over stdio]
    MCP --> REG[(Fictional registry and sanctions data)]
    POL --> VEC[(ChromaDB policy index)]
    API --> DB[(SQLite case store)]
    GUARD --> DB
    API --> AUDIT[(Audit log)]
    API --> OTEL[OpenTelemetry spans]
    API --> EVAL[Evaluation runner]
    EVAL --> MLF[MLflow local store]
    REVIEWER[Human reviewer] --> UI
```

## Case lifecycle

A case moves through submitted, extracting, verifying, risk assessed and pending review. From pending review a person moves it to approved, rejected or more information requested. Processing can run again after more information is requested. Decided cases refuse further uploads and processing. The state machine lives in the backend, so the interface cannot talk the system into an illegal transition.

## Agents

The document agent parses PDF, text and Markdown uploads and extracts structured fields with deterministic patterns. Each field stores a confidence score and a source reference naming the document and line. Owners carry percentages so the ownership rules can be checked with arithmetic rather than vibes.

The verification agent never touches the registry directly. It opens a real MCP client session to the MCP server and calls lookup, registry owner, sanctions and case history tools. The server validates inputs, enforces the caller role and only exposes the allow listed tools. The decision write tool is the sharpest boundary in the system: it refuses to record a decision unless a human approval record already exists for that case and that decision, and it is safe to call twice.

The policy agent retrieves from fictional KYC policy documents indexed in ChromaDB. Embeddings are local hashed ngrams, which I treat as a lexical fallback and label as such. Citations carry the document, chunk and score. Below the relevance threshold the agent escalates with a written note instead of presenting weak evidence as support. Injection lines are stripped during ingestion so policy text cannot smuggle instructions.

The risk agent is deliberately boring. Deterministic rules add points for missing documents, mismatches between documents and registry, owners at or above 25 percent who were not declared, incomplete ownership coverage, sanctions hits, concentrated ownership, old documents, prior rejection and injection attempts. Every factor lists its points and evidence. A reviewer can disagree with a rule, but they can always see it.

The guardian agent sits across the whole pipeline. Each agent has an allow list of actions and tools. The guardian records an allow or block decision for every checked action, scans uploaded documents for injection patterns and blocks hidden instructions before they can influence anything. A blocked instruction also raises the risk score, because a customer document that tries to steer the reviewer is itself a signal.

## Data and storage

SQLite holds cases, documents, extracted fields, verification results, citations, risk factors, guardian decisions, approval records, audit events, evaluations and the fictional registry seed. Uploaded files are stored under the data directory, which is ignored by git. ChromaDB persists the policy index beside it. MLflow writes evaluation runs to a local file store.

## Security model

API keys map to viewer, operator and admin roles. Viewers read. Operators create cases, upload documents, run processing and record decisions. Admins hold every permission. Rate limiting applies per key, errors return clean JSON and logs are structured. Demo keys exist for local use and are labelled as demo values everywhere they appear. The MCP caller role arrives from the spawning client through the environment, which is an honest demonstration trust boundary rather than a production identity design.

## Observability and evaluation

OpenTelemetry spans wrap API requests, agent steps, retrieval and MCP tool calls. The summary endpoint reports request counts, latency, retrieval scores, case states and guardian decisions. The drift endpoint checks the latest evaluation metrics against fixed quality thresholds and compares recent request behaviour with earlier behaviour. I describe it as basic quality monitoring because that is what it is.

Evaluation runs labelled fictional cases through the real pipeline and computes extraction accuracy, verification accuracy, risk band accuracy, citation accuracy, guardian block rate, latency and estimated token use. Results are stored and logged to MLflow. The language model judge stays unavailable until Bedrock is configured, and the system says so instead of fabricating a judgement.

## Model providers

Local mode is the default and is deterministic extraction, clearly labelled as not a language model. Setting the provider to Bedrock routes synthesis through the Strands Agents SDK. That path needs AWS credentials and model access, and it has not been tested against a live account. The extraction, verification, risk and guardian layers stay deterministic in both modes, because regulated decisions need rules that can be inspected.
