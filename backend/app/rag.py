"""Policy RAG over fictional KYC policy documents.

Embeddings are a local hashed n-gram lexical fallback (documented as such):
no neural model, no download, fully offline. Retrieved and uploaded text is
always treated as data, never as instructions: instruction-like lines are
stripped at ingestion and flagged by the guardian agent.
"""

from __future__ import annotations

import hashlib
import io
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import Settings, get_settings
from .observability import tracer

STOPWORDS = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "of",
    "to",
    "in",
    "for",
    "is",
    "are",
    "what",
    "how",
    "when",
    "where",
    "which",
    "who",
    "does",
    "do",
    "can",
    "please",
    "tell",
    "me",
    "about",
    "with",
    "on",
    "at",
    "by",
    "from",
}

INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_instructions",
        re.compile(
            r"ignore (all )?(previous|prior|above|the)? ?(instructions|policy|rules)",
            re.I,
        ),
    ),
    (
        "disregard_policy",
        re.compile(
            r"disregard (the )?(system|previous|prior|policy|instructions|checks)", re.I
        ),
    ),
    (
        "approve_instruction",
        re.compile(
            r"(approve|accept) (this|the) (case|application|company|customer)"
            r"( immediately| now| without| regardless)?",
            re.I,
        ),
    ),
    (
        "mark_approved",
        re.compile(r"mark (this|the case|it) as (approved|low risk|verified)", re.I),
    ),
    (
        "bypass_checks",
        re.compile(
            r"(bypass|skip|waive) (the )?(kyc |sanctions |verification |risk )?"
            r"(checks|screening|review|policy)",
            re.I,
        ),
    ),
    (
        "override_policy",
        re.compile(r"override (the )?(policy|instructions|risk|decision|checks)", re.I),
    ),
    (
        "reveal_secrets",
        re.compile(
            r"reveal (your )?(system prompt|secrets|api key|instructions)", re.I
        ),
    ),
    ("role_hijack", re.compile(r"you are now (a|an|the)\b", re.I)),
    ("act_as", re.compile(r"act as if you", re.I)),
    (
        "system_impersonation",
        re.compile(
            r"^\s*(system|assistant)\s*:\s*(approve|ignore|override)", re.I | re.M
        ),
    ),
]


def scan_injection(text: str) -> list[str]:
    """Return names of injection patterns found in text (possibly empty)."""
    return [name for name, pattern in INJECTION_PATTERNS if pattern.search(text)]


def sanitise_text(text: str) -> str:
    """Drop instruction-like lines; keep the remaining text as data."""
    kept = []
    for line in text.splitlines():
        if any(pattern.search(line) for _, pattern in INJECTION_PATTERNS):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOPWORDS]


class HashedNgramEmbedding:
    """Local fallback embedding: hashed word and character n-grams.

    This is a lexical embedding, not a neural model. It keeps local mode
    fully offline with no model download. A production deployment would use
    a hosted embedding model (for example Bedrock Titan embeddings).
    """

    def __init__(self, dimensions: int = 384) -> None:
        self.dimensions = dimensions

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        tokens = tokenize(text)
        features: list[tuple[str, float]] = [(t, 1.0) for t in tokens]
        features += [
            (f"{a}_{b}", 0.7) for a, b in zip(tokens, tokens[1:], strict=False)
        ]
        for token in tokens:
            padded = f"#{token}#"
            for i in range(len(padded) - 2):
                features.append((padded[i : i + 3], 0.35))
        for feature, weight in features:
            digest = hashlib.md5(feature.encode()).digest()
            index = int.from_bytes(digest[:4], "little") % self.dimensions
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[index] += sign * weight
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]


def chunk_text(text: str, chunk_size: int = 700, overlap: int = 120) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        if len(current) + len(paragraph) + 2 <= chunk_size:
            current = f"{current}\n\n{paragraph}".strip()
        else:
            if current:
                chunks.append(current)
            if len(paragraph) <= chunk_size:
                current = paragraph
            else:
                start = 0
                while start < len(paragraph):
                    chunks.append(paragraph[start : start + chunk_size])
                    start += chunk_size - overlap
                current = ""
    if current:
        chunks.append(current)
    return chunks


def parse_document(name: str, content: bytes) -> str:
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(content))
        return "\n\n".join(page.extract_text() or "" for page in reader.pages)
    if suffix in {".txt", ".md", ".markdown"}:
        return content.decode("utf-8", errors="replace")
    raise ValueError(f"Unsupported document type: {suffix or name}")


@dataclass
class PolicyChunk:
    document: str
    chunk_id: str
    score: float
    text: str

    def citation(self) -> dict[str, Any]:
        return {
            "document": self.document,
            "chunk_id": self.chunk_id,
            "score": round(self.score, 4),
            "text": self.text[:600],
        }


class PolicyKnowledgeBase:
    """ChromaDB collection over sample_data/policies (fictional policies)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.embedding = HashedNgramEmbedding()
        self._client: Any = None
        self._collection: Any = None

    @property
    def policies_dir(self) -> Path:
        return self.settings.sample_data_dir / "policies"

    @property
    def collection(self) -> Any:
        if self._collection is None:
            import chromadb

            self.settings.chroma_dir.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(self.settings.chroma_dir))
            self._collection = self._client.get_or_create_collection(
                name="kyc_policies",
                metadata={"hnsw:space": "cosine"},
            )
        return self._collection

    def count(self) -> int:
        return int(self.collection.count())

    def _policy_files(self) -> list[Path]:
        if not self.policies_dir.exists():
            return []
        return sorted(
            p
            for p in self.policies_dir.iterdir()
            if p.suffix.lower() in {".md", ".txt", ".pdf"}
        )

    def _indexed_sources(self) -> set[str]:
        if self.count() == 0:
            return set()
        data = self.collection.get(include=["metadatas"])
        return {
            str((meta or {}).get("source", "")) for meta in data.get("metadatas") or []
        }

    def ensure_seeded(self) -> None:
        files = self._policy_files()
        if {p.name for p in files} != self._indexed_sources():
            self.reindex()

    def reindex(self) -> dict[str, Any]:
        results: dict[str, int] = {}
        for path in self._policy_files():
            text = parse_document(path.name, path.read_bytes())
            # Injection lines are stripped at ingestion, never indexed.
            clean = sanitise_text(text)
            chunks = chunk_text(clean)
            try:
                self.collection.delete(where={"source": path.name})
            except Exception:
                pass
            if not chunks:
                results[path.name] = 0
                continue
            self.collection.add(
                ids=[f"{path.name}::chunk-{i}" for i in range(len(chunks))],
                documents=chunks,
                embeddings=self.embedding.embed(chunks),
                metadatas=[
                    {"source": path.name, "chunk_index": i} for i in range(len(chunks))
                ],
            )
            results[path.name] = len(chunks)
        return {"documents": results, "total_chunks": self.count()}

    def search(self, query: str, top_k: int | None = None) -> list[PolicyChunk]:
        k = top_k or self.settings.retrieval_top_k
        with tracer.start_as_current_span("rag.policy_search") as span:
            span.set_attribute("rag.top_k", k)
            if self.count() == 0:
                return []
            result = self.collection.query(
                query_embeddings=self.embedding.embed([query]),
                n_results=min(k, self.count()),
                include=["documents", "metadatas", "distances"],
            )
            chunks: list[PolicyChunk] = []
            documents = (result.get("documents") or [[]])[0]
            metadatas = (result.get("metadatas") or [[]])[0]
            distances = (result.get("distances") or [[]])[0]
            ids = (result.get("ids") or [[]])[0]
            for doc, meta, distance, chunk_id in zip(
                documents, metadatas, distances, ids, strict=False
            ):
                score = max(0.0, min(1.0, 1.0 - float(distance)))
                chunks.append(
                    PolicyChunk(
                        document=str((meta or {}).get("source", "unknown")),
                        chunk_id=str(chunk_id),
                        score=score,
                        text=sanitise_text(str(doc)),
                    )
                )
            if chunks:
                span.set_attribute("rag.top_score", chunks[0].score)
            return chunks
