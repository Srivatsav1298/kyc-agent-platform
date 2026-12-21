# Sample data (all fictional)

Everything in this folder is invented demonstration data: the companies,
people, organisation numbers, registry, sanctions list, policies and
documents do not describe real entities and must not be used for real KYC.

- `registry.json` seeds the fictional company registry and sanctions list
  in SQLite on first start.
- `policies/` holds four fictional KYC policy documents used by the policy
  RAG agent (beneficial ownership 25 percent rule, document requirements,
  sanctions screening, escalation and review).
- `documents/` holds a clean document set for the fictional company
  Fjordvik Marine AS (registration certificate, articles of association,
  ownership declaration, bank statement) that matches the registry seed,
  plus `injection-attempt-example.txt`, an ownership declaration containing
  a prompt injection instruction. The guardian agent blocks and strips the
  instruction, records the block, and the case is still processed safely
  with an added risk factor; the instruction is never obeyed.
