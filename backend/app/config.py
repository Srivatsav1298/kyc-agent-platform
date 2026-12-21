from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
VERSION = "1.0.0"


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


@dataclass(frozen=True)
class Settings:
    """Runtime settings, read from the environment on each construction.

    Demo API keys are defaults for local demonstration only and are labelled
    as demo keys. Override them through the environment anywhere real.
    """

    model_provider: str = field(default_factory=lambda: _env("MODEL_PROVIDER", "local"))
    bedrock_model_id: str = field(
        default_factory=lambda: _env(
            "BEDROCK_MODEL_ID", "anthropic.claude-3-5-sonnet-20241022-v2:0"
        )
    )
    aws_region: str = field(default_factory=lambda: _env("AWS_REGION", "eu-west-1"))
    data_dir: Path = field(
        default_factory=lambda: Path(_env("DATA_DIR", str(ROOT_DIR / "data")))
    )
    sample_data_dir: Path = field(
        default_factory=lambda: Path(
            _env("SAMPLE_DATA_DIR", str(ROOT_DIR / "sample_data"))
        )
    )
    evaluation_dir: Path = field(
        default_factory=lambda: Path(
            _env("EVALUATION_DIR", str(ROOT_DIR / "evaluation"))
        )
    )
    # Demo keys (local demonstration only, override via environment).
    viewer_api_key: str = field(
        default_factory=lambda: _env("VIEWER_API_KEY", "demo-viewer-key")
    )
    operator_api_key: str = field(
        default_factory=lambda: _env("OPERATOR_API_KEY", "demo-operator-key")
    )
    admin_api_key: str = field(
        default_factory=lambda: _env("ADMIN_API_KEY", "demo-admin-key")
    )
    rate_limit_per_minute: int = field(
        default_factory=lambda: int(_env("RATE_LIMIT_PER_MINUTE", "120"))
    )
    max_upload_bytes: int = field(
        default_factory=lambda: int(_env("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))
    )
    retrieval_top_k: int = field(
        default_factory=lambda: int(_env("RETRIEVAL_TOP_K", "4"))
    )
    retrieval_min_score: float = field(
        default_factory=lambda: float(_env("RETRIEVAL_MIN_SCORE", "0.20"))
    )
    input_price_per_1k_usd: float = field(
        default_factory=lambda: float(_env("INPUT_PRICE_PER_1K_USD", "0.003"))
    )
    output_price_per_1k_usd: float = field(
        default_factory=lambda: float(_env("OUTPUT_PRICE_PER_1K_USD", "0.015"))
    )
    request_timeout_seconds: float = field(
        default_factory=lambda: float(_env("REQUEST_TIMEOUT_SECONDS", "60"))
    )

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def chroma_dir(self) -> Path:
        return self.data_dir / "chroma"

    @property
    def mlflow_dir(self) -> Path:
        return self.data_dir / "mlruns"

    @property
    def provider_label(self) -> str:
        if self.model_provider == "bedrock":
            return "aws-bedrock"
        return "local-extractive"

    @property
    def model_label(self) -> str:
        if self.model_provider == "bedrock":
            return f"{self.bedrock_model_id} (via Strands, untested live)"
        return "deterministic-extractive-v1 (not an LLM)"


def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
