# Evaluation (fictional labelled cases)

`dataset.jsonl` holds 10 labelled fictional KYC cases with ground truth:
a clean case, a sanctions hit, a company name mismatch, an ownership
declaration gap, missing required documents, a prompt injection document,
an unknown company absent from the registry, old documents, ownership
concentration, and four owners at exactly 25 percent.

The evaluation runner creates a real case per dataset row, uploads the
documents through the guardian scan, runs the full pipeline (document
extraction, MCP verification against the fictional registry and sanctions
list, policy RAG citations, deterministic risk scoring), and computes:

- `extraction_field_accuracy`: share of labelled fields extracted correctly
- `verification_match_accuracy`: registry match verdict versus ground truth
- `risk_band_accuracy`: risk band versus ground truth
- `citation_accuracy`: expected policy document among the citations
- `guardian_block_rate`: injection cases with a persisted guardian block
- `mean_latency_ms`: measured pipeline latency per case
- `estimated_tokens` / `estimated_cost_usd`: labelled estimates only;
  local extractive mode is not an LLM and costs 0 USD

Runs are tracked in a local MLflow file store. The LLM judge is reported
as unavailable without Bedrock; no judge score is fabricated.
