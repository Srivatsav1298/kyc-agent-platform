import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_tmp = tempfile.mkdtemp(prefix="kyc-tests-")
os.environ["DATA_DIR"] = _tmp
os.environ["SAMPLE_DATA_DIR"] = str(ROOT / "sample_data")
os.environ["EVALUATION_DIR"] = str(ROOT / "evaluation")
os.environ["MODEL_PROVIDER"] = "local"
os.environ["ANONYMIZED_TELEMETRY"] = "False"
os.environ["RATE_LIMIT_PER_MINUTE"] = "10000"

import pytest
from fastapi.testclient import TestClient

from app.main import app

VIEWER = {"X-API-Key": "demo-viewer-key"}
OPERATOR = {"X-API-Key": "demo-operator-key"}
ADMIN = {"X-API-Key": "demo-admin-key"}
SAMPLE_DOCS = ROOT / "sample_data" / "documents"


@pytest.fixture(scope="session")
def client() -> TestClient:
    return TestClient(app)


def create_case(client: TestClient, name: str, email: str) -> str:
    response = client.post(
        "/api/cases",
        json={"company_name": name, "contact_email": email},
        headers=OPERATOR,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def upload_text(
    client: TestClient, case_id: str, filename: str, doc_type: str, text: str
):
    return client.post(
        f"/api/cases/{case_id}/documents",
        files={"file": (filename, text.encode("utf-8"), "text/plain")},
        data={"doc_type": doc_type},
        headers=OPERATOR,
    )


def upload_sample(client: TestClient, case_id: str, filename: str, doc_type: str):
    path = SAMPLE_DOCS / filename
    return client.post(
        f"/api/cases/{case_id}/documents",
        files={"file": (filename, path.read_bytes(), "text/plain")},
        data={"doc_type": doc_type},
        headers=OPERATOR,
    )


def upload_clean_fjordvik(client: TestClient, case_id: str) -> None:
    for filename, doc_type in [
        ("fjordvik-marine-registration-certificate.txt", "registration_certificate"),
        ("fjordvik-marine-articles-of-association.txt", "articles_of_association"),
        ("fjordvik-marine-ownership-declaration.txt", "ownership_declaration"),
    ]:
        response = upload_sample(client, case_id, filename, doc_type)
        assert response.status_code == 201, response.text


def process(client: TestClient, case_id: str) -> dict:
    response = client.post(f"/api/cases/{case_id}/process", headers=OPERATOR)
    assert response.status_code == 200, response.text
    return response.json()
